# Production on one VPS: self-hosted PostgreSQL and Redis

The operator runbook for running Packly on a single Docker host with
PostgreSQL 16 + pgvector and Redis 7.4 on the same host
(`deploy/selfhosted/`). It complements, and does not replace:

- `backup-restore.md`: what a backup contains and how restore verifies it;
- `email-delivery.md`: Resend, the signed webhook, suppression;
- `staging-checklist.md`: the smoke and drill checklist;
- `file-scanning.md`, `observability.md`, `worker.md`.

**Never use `deploy/demo/demo.sh` in production.** It is a demo procedure:
different roles, plaintext datastores, generated throwaway secrets.

Every command block is labelled:

- **READ-ONLY**: changes nothing, safe to repeat;
- **CHANGES STATE**: run only when the expected result of the previous step
  was seen, and with the founder's approval for that step.

Commands run as root on the host (`sudo -i`): the Docker CLI is
root-equivalent anyway. Never paste a secret into a chat, a ticket or a
shell history; the commands below generate secrets into files without
printing them.

## 0. Layout, trust and conventions

| Path | Owner | Mode | Holds |
|---|---|---|---|
| `/home/packlyadmin/packly` | packlyadmin | | the operator's checkout: **untrusted input**, never run or read by root jobs |
| `/opt/packly/` | root | 0755 | everything below; nobody else can write here |
| `/opt/packly/src/` | root | 0755 | root's own clone, detached at the reviewed commit: image builds |
| `/opt/packly/releases/<commit>/deploy/` | root | dirs 0755, files 0644, scripts 0755 | the installed release: compose files, init, `pg_hba.conf`, role files, ops scripts, unit templates |
| `/opt/packly/current` | root | link | → `releases/<commit>`: what the stack, the jobs and `pc` use |
| `/opt/packly/docker-cli/` | root | 0700, empty | `DOCKER_CONFIG` for the systemd jobs |
| `/opt/packly/env/` | root | 0700 | env files |
| `/opt/packly/env/prod.env` | root | 0600 | `--env-file` for compose (from `deploy/.env.prod.example`) |
| `/opt/packly/env/backup.env` | root | 0600 | `RESTIC_REPOSITORY` and the storage provider's credential for the nightly job (what it can delete: section 6.1) |
| `/opt/packly/env/ops.env` | root | 0600 | settings for the systemd units (section 6) |
| `/opt/packly/tls/postgres/`, `/opt/packly/tls/redis/` | root (dir) | 0755 | server certificate (999, 0644), key (999, **0600**), `ca.pem` (999, 0644) |
| `/opt/packly/ca/` | root | **0555** | `db-ca.pem` (root, **0444**): the private CA certificate clients verify against |
| `/opt/packly/backup-secrets/` | 10001 | 0700 | `pgpass`, `restic-password` (10001, **0400**) |
| `/opt/packly/backup-work/` | 10001 | 0700 | backup staging, restic cache, `tmp/` (10001, 0700) |
| `/opt/packly/scans/` | root | 0700 | nobody else can enter |
| `/opt/packly/scans/<commit>/` | root | **0755** | SBOMs, scan reports, recorded image IDs: the scanners run as a non-root user and must read it |

UID 999 is the `postgres` and `redis` user inside their images; UID 10001
is the backup and application user. The **CA private key is never stored
on the server**: keep it offline, and bring it back only to sign a renewal.

### 0.1 Trust model

Root (the systemd jobs, and `docker compose`, which is root-equivalent) must
never run or read code or configuration that another account can change.
Otherwise that account gains root. Therefore:

- root never runs anything from `/home/packlyadmin/packly`. It **clones**
  it over the git transport, with `git upload-pack` running as
  `packlyadmin` and root's `index-pack` **verifying every object's hash**.
  The clone is checked out at the reviewed commit, and only that commit's
  `deploy/` tree is installed as a root-owned release. A tampered object in
  the checkout makes the clone fail (`did not receive expected object`);
- images are built from root's clone `/opt/packly/src`, not from the checkout;
- `backup-run.sh` refuses to run unless it, the release's whole `deploy/`
  tree, every directory above them, the directory holding the `current`
  link, `prod.env` and the backup env file are owned by root and not
  writable by group or others (the env files: no group or other access at
  all), with no symbolic link inside `deploy/`. `host-check.sh` checks
  itself and its directories the same way. A refusal prints `UNTRUSTED:`
  and the path, and nothing runs;
- **`packlyadmin` must not be in the `docker` group** (that group is root);
  the operator uses `sudo`. Check: `id -nG packlyadmin` does not list
  `docker`.

What remains outside this boundary: a sudoer is root by definition, so the
operator's account and its credentials (SSH key, sudo password) must be
protected like root's.

### 0.2 Installing a release (CHANGES STATE)

As root, for the reviewed commit. It must be present in
`/home/packlyadmin/packly` (`git -C /home/packlyadmin/packly cat-file -t
<commit>` prints `commit`), brought there by the operator with `git fetch` or
from a `git bundle`. No branch or checkout is needed: exactly that commit is
transferred. The block stops at the first error and changes nothing that is
in use:

```bash
sha=<the reviewed commit, full 40 hex>
(
  set -euo pipefail
  umask 022                                # image builds and containers read these files
  UP='runuser -u packlyadmin -- git upload-pack'
  install -d -m 0755 -o root -g root /opt/packly /opt/packly/releases
  install -d -m 0700 -o root -g root /opt/packly/docker-cli
  [ -d /opt/packly/src/.git ] || git init -q /opt/packly/src
  # Every object received is verified against its hash.
  git -C /opt/packly/src fetch -q --upload-pack="$UP" file:///home/packlyadmin/packly "$sha"
  git -C /opt/packly/src -c advice.detachedHead=false checkout -q --detach "$sha"
  test "$(git -C /opt/packly/src rev-parse HEAD)" = "$sha" && echo "HEAD is the reviewed commit"
  git -C /opt/packly/src fsck --full --no-progress && echo "fsck ok"
  test ! -e /opt/packly/releases/$sha      # a release is never overwritten
  tmp=$(mktemp -d /opt/packly/releases/.incoming.XXXXXX)
  git -C /opt/packly/src archive "$sha" deploy | tar -x -C "$tmp" --no-same-owner
  chown -R root:root "$tmp"
  chmod -R u=rwX,go=rX "$tmp"              # dirs 0755, files 0644, scripts 0755
  mv "$tmp" /opt/packly/releases/$sha && echo "installed"
)
```

**Make it current.** For the first deployment, now. For a later release,
**not yet**: section 8 does it at the right moment.

```bash
ln -sfn releases/$sha /opt/packly/current.new && mv -T /opt/packly/current.new /opt/packly/current
```

The containers' users (999, 10001) must read the bind-mounted files
(`pg_hba.conf`, the init script, the role files), hence 0644 and 0755,
never 0600. Keep older releases: running containers may still use them,
and they are the rollback. Remove one only when nothing refers to it.

**Verify (READ-ONLY), after every install:**

```bash
readlink /opt/packly/current                 # releases/<the reviewed commit>
find /opt/packly/releases/$sha \( ! -user root -o -perm /022 -o -type l \) -print
# no output: root-owned, nothing group/other-writable, no links
stat -c '%U %a %n' /opt/packly /opt/packly/releases /opt/packly/current/deploy/selfhosted/ops/*.sh
# root 755 for each
runuser -u packlyadmin -- sh -c 'echo x >> /opt/packly/current/deploy/selfhosted/ops/backup-run.sh'
# Permission denied
runuser -u packlyadmin -- ln -sfn /tmp /opt/packly/current
# Permission denied
id -nG packlyadmin                          # no "docker"
```

A shell helper used below (define it in the root shell, nothing secret in it):

```bash
pc() {
  docker compose -p packly \
    -f /opt/packly/current/deploy/compose.prod.yml \
    -f /opt/packly/current/deploy/selfhosted/compose.datastores.yml \
    --env-file /opt/packly/env/prod.env "$@"
}
```

**Never run `pc config` without `--quiet`**: it prints the rendered
configuration, secrets included.

## 1. Pre-flight (READ-ONLY)

```bash
git -C /opt/packly/src rev-parse HEAD                 # = the reviewed commit
git -C /opt/packly/src status --porcelain             # empty
readlink /opt/packly/current                          # releases/<the reviewed commit>
id -nG packlyadmin                                    # no "docker"
docker version --format '{{.Server.Version}}'         # 28 or later
DOCKER_CONFIG=/opt/packly/docker-cli docker compose version
ls /usr/libexec/docker/cli-plugins/docker-compose /usr/lib/docker/cli-plugins/docker-compose 2>/dev/null
python3 --version                                     # 3.11+ (the scan gate)
df -h / /var/lib/docker
free -m
command -v bash runuser                               # /usr/bin/bash (the systemd units)
```

Expected: the reviewed commit, a clean tree, enough free disk for two
copies of the database and the files plus the images. **Docker Engine 28 or
later**: the backup job's isolation from the host needs the bridge gateway
mode `isolated` (section 6.2). Engine 27 refuses the option; **26 ignores it
silently**, so the version check is not optional. **Compose 2.31 or later**:
older versions do not apply a changed network option to an existing network. **`docker compose`
must work with `DOCKER_CONFIG=/opt/packly/docker-cli`**: the systemd jobs
run with that setting and `ProtectHome=yes`, so a Compose plugin installed
only under `/root/.docker` would not be found. Install Docker's
`docker-compose-plugin` package, which places it under
`/usr/libexec/docker/cli-plugins`.

## 2. Directories and secrets (CHANGES STATE, once)

Run once only: a second run would replace the secrets.

```bash
(
umask 077
install -d -m 0755 -o root -g root /opt/packly /opt/packly/tls
install -d -m 0700 -o root -g root /opt/packly/env /opt/packly/scans
install -d -m 0755 -o root -g root /opt/packly/tls/postgres /opt/packly/tls/redis
install -d -m 0700 -o 10001 -g 10001 /opt/packly/backup-secrets \
  /opt/packly/backup-work /opt/packly/backup-work/tmp
[ -e /opt/packly/env/prod.env ] ||
  install -m 0600 -o root -g root /opt/packly/current/deploy/.env.prod.example /opt/packly/env/prod.env
)
```

Generate the datastore secrets straight into `prod.env` (hex only: they are
embedded in URLs and in a Redis config file):

```bash
(
umask 077
cd /opt/packly/env
for name in PACKLY_PG_SUPERUSER_PASSWORD PACKLY_PG_APP_PASSWORD PACKLY_REDIS_PASSWORD \
            JWT_SECRET_KEY OTP_SECRET_KEY; do
  sed -i "s|^${name}=\$|${name}=$(openssl rand -hex 32)|" prod.env
done
app=$(sed -n 's/^PACKLY_PG_APP_PASSWORD=//p' prod.env)
redis=$(sed -n 's/^PACKLY_REDIS_PASSWORD=//p' prod.env)
sed -i "s|^DATABASE_URL=\$|DATABASE_URL=postgresql+asyncpg://packly:${app}@postgres:5432/packly|" prod.env
sed -i "s|^REDIS_URL=\$|REDIS_URL=rediss://:${redis}@redis:6379/0|" prod.env
printf 'postgres:5432:packly:packly:%s\n' "$app" > /opt/packly/backup-secrets/pgpass
unset app redis
openssl rand -base64 48 > /opt/packly/backup-secrets/restic-password
chown 10001:10001 /opt/packly/backup-secrets/*
chmod 0400 /opt/packly/backup-secrets/*
)
```

(The generated values pass through `sed`'s command line for an instant:
acceptable on a host where only the operator has a shell.)

**Create the Resend webhook now** (founder). Compose refuses every command,
from the first `pc config` on, while any required value is empty, and the API
and the worker refuse to start without this one. In Resend, add a webhook for
`https://<PACKLY_SITE_ADDRESS>/v1/webhooks/resend` with the events listed in
`email-delivery.md`. The site need not be up yet. Its signing secret
(`whsec_...`) is `RESEND_WEBHOOK_SECRET`. Never invent a value.

Then edit `prod.env` (`nano /opt/packly/env/prod.env`) for the values only a
person can supply: `PACKLY_SITE_ADDRESS`, `PACKLY_ACME_EMAIL`,
`RESEND_API_KEY` (sending-only key), `EMAIL_FROM` (an address on the
verified sending domain), `RESEND_WEBHOOK_SECRET` (above), and the
paths:

```
PACKLY_DB_CA_FILE=/opt/packly/ca/db-ca.pem
PACKLY_TLS_DIR=/opt/packly/tls
PACKLY_BACKUP_ENV_FILE=/opt/packly/env/backup.env
PACKLY_BACKUP_SECRETS_DIR=/opt/packly/backup-secrets
PACKLY_BACKUP_WORK_DIR=/opt/packly/backup-work
PACKLY_BACKUP_EGRESS_ALLOW=<repository host>:443
```

Every name must now have a value, except the six image IDs (section 4)
(READ-ONLY; prints names only):

```bash
sed -n 's/^\([A-Z_]*\)=$/\1/p' /opt/packly/env/prod.env     # only the six PACKLY_..._IMAGE names
```

**Escrow the restic password now**, before the first backup: display it once
on the console (`cat /opt/packly/backup-secrets/restic-password`), store it
in the founder's offline password manager, and clear the screen. Without it
every backup is unreadable.

Create `/opt/packly/env/backup.env` (root, 0600) with `RESTIC_REPOSITORY`
(an **off-server** repository) and the provider's credential variables, for
a key limited to that repository. It should not be able to delete backups;
a Cloudflare R2 "Object Read & Write" token **can**, as long as no lock rule
prevents it (section 6.1: undecided). The repository must be reached over HTTPS with a
public address: `rest:https://...` or `s3:https://<endpoint>/<bucket>`.
`sftp:`, `rclone:` and plain HTTP cannot pass the egress proxy (section
6.2). Nor can native `b2:`, whose upload hosts are assigned at run time: use
B2's S3-compatible endpoint. `PACKLY_BACKUP_EGRESS_ALLOW` is the exact
`host:port` restic connects to. For most providers that is the endpoint;
Amazon S3 may put the bucket name in front of it. Section 6.1 shows how to
see a refused name. If the provider offers a separate key that can delete,
needed only for approved retention (`backup_prune`), it stays offline.

## 3. Private CA and server certificates (CHANGES STATE)

On the founder's admin machine (never on the server for the CA key):

```bash
openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=packly-datastore-ca" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -addext "subjectKeyIdentifier=hash" -keyout ca.key -out ca.pem
for h in postgres redis; do
  openssl req -newkey rsa:2048 -nodes -subj "/CN=$h" -keyout $h.key -out $h.csr
  printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature,keyEncipherment\nbasicConstraints=CA:FALSE\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' $h > $h.ext
  openssl x509 -req -in $h.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 365 -extfile $h.ext -out $h.crt
done
openssl verify -CAfile ca.pem postgres.crt redis.crt      # both OK
```

The host names are the compose service names (`postgres`, `redis`): clients
verify the certificate's name. Copy `ca.pem`, the two `.crt` and the two
`.key` files to the server (not `ca.key`), then:

```bash
cd <the directory holding the uploaded files>
for h in postgres redis; do
  install -m 0644 -o 999 -g 999 $h.crt /opt/packly/tls/$h/$h.crt
  install -m 0644 -o 999 -g 999 ca.pem /opt/packly/tls/$h/ca.pem
  install -m 0600 -o 999 -g 999 $h.key /opt/packly/tls/$h/$h.key
done
install -d -m 0755 -o root -g root /opt/packly/ca
install -m 0444 -o root -g root ca.pem /opt/packly/ca/db-ca.pem
chmod 0555 /opt/packly/ca
shred -u postgres.key redis.key      # the copies outside /opt/packly/tls
```

**Renewal** (the host check warns 30 days ahead): sign new server
certificates with the same CA, install them as above, then restart the two
datastores in a quiet window (`pc restart postgres redis`; the API answers
503 for a few seconds). **CA rotation**: first put the old and the new CA
certificate together in `db-ca.pem` and restart api, worker and backup
users; then switch the server certificates; then remove the old CA.

## 4. Images: build, scan, record (CHANGES STATE: builds images)

Images are built on the host from root's verified clone at the reviewed
commit (section 0.2), never from the operator's checkout, and never pulled
for the stack (`pull_policy: never`). Nothing is pushed or published.

```bash
cd /opt/packly/src
umask 022
sha=$(git rev-parse HEAD)                    # = the reviewed commit
install -d -m 0755 /opt/packly/scans/$sha    # the scanners are not root
test -z "$(git status --porcelain)"          # clean
docker build --tag packly-api:$sha packly
docker build --file frontend/Dockerfile --tag packly-web:$sha .
docker build --target backup --tag packly-backup:$sha packly
docker build --tag packly-clamav:$sha deploy/clamav
docker build --tag packly-postgres:$sha deploy/demo/postgres
docker build --tag packly-redis:$sha deploy/demo/redis
PACKLY_RELEASE_GATE=1 packly/scripts/scan_images.sh /opt/packly/scans/$sha \
  api=packly-api:$sha web=packly-web:$sha backup=packly-backup:$sha \
  clamav=packly-clamav:$sha postgres=packly-postgres:$sha redis=packly-redis:$sha
echo "scan gate exit=$?"                                       # must be 0
for n in api web backup clamav postgres redis; do
  printf '%s=%s\n' "$n" "$(docker image inspect -f '{{.Id}}' packly-$n:$sha)"
done | tee /opt/packly/scans/$sha/image-ids.txt
```

The scanner downloads its vulnerability database (outbound HTTPS). Exit 1
with a list of findings is a policy failure: **do not deploy**. The lines
marked `FAIL` are a High or Critical finding that has a fix (rebuild with it),
one nobody has looked at (`untriaged`), or one that waits for your decision
(`pending`, see `security/image-triage.toml`); the last two are settled in a
reviewed pull request, never on the server. 2 is a scanner error: fix and
rescan. The result is kept in `/opt/packly/scans/$sha/gate.txt`. Set the six image variables in `prod.env` to
the recorded **image IDs** (`PACKLY_API_IMAGE=sha256:...`, and so on for
`WEB`, `BACKUP`, `CLAMAV`, `POSTGRES`, `REDIS`). An image ID names exactly
the scanned bytes; a tag can be moved. Keep the previous release's IDs (and
images) for rollback.

Render the configuration (READ-ONLY): `pc config --quiet && echo OK`.

## 5. First deployment (CHANGES STATE, in this order)

To show the site to invited people before launch, follow
[review-deployment.md](review-deployment.md) instead from here on.

### 5.1 Datastores

```bash
pc up -d postgres redis
pc ps                                        # both "healthy"
pc logs postgres | grep -E '10-packly|FATAL|ERROR'
```

Expected: `running /docker-entrypoint-initdb.d/10-packly.sh` once, no
error. The init runs only on an empty data volume. It creates the LOGIN role
`packly` (no superuser), makes it the database owner and leaves `public`
owned by `pg_database_owner`. That is the ownership model backup and restore
verify (`deploy/backup/roles.toml`). Check it (READ-ONLY):

```bash
pc exec postgres psql -U postgres -d packly -tAc \
  "select pg_get_userbyid(datdba) from pg_database where datname='packly';
   select nspowner::regrole from pg_namespace where nspname='public';
   select rolsuper from pg_roles where rolname='packly'"
# packly / pg_database_owner / f
```

### 5.2 Pre-flight and migrations (one-off containers)

```bash
pc run --rm --no-deps api python -c "from packly.core.config import get_settings; get_settings()"
pc run --rm --no-deps api alembic upgrade head     # exit 0
```

Migrations never run at start-up. They connect as `packly` over verified TLS,
so every object they create is owned by `packly`. Later releases: take a
backup first (section 6), and see `backup-restore.md` ("Migrations and
lock B") for migrations that touch file rows.

### 5.3 The application

```bash
pc up -d clamav api worker
pc ps                                        # api, worker, clamav "healthy"
pc exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=5).read())"
# {"status":"ready","checks":{"database":"ok","redis":"ok"}}
```

The worker's health check is its own server on `127.0.0.1:9101`;
`stop_grace_period` (45 s) covers its 30 s job drain.

### 5.4 Firewall, DNS, HTTPS

Docker's published ports bypass UFW, so the **Contabo firewall** (Customer
Panel → Network Services → Firewall) is the external filter. Add rules in
this order, so SSH is never cut off:

1. allow TCP 22 from the founder's address(es);
2. allow TCP 80 and 443 from anywhere;
3. default: drop everything else.

Only `web` publishes ports (80 and 443). PostgreSQL and Redis are on
internal networks and publish nothing. Then create the DNS `A` record
for `PACKLY_SITE_ADDRESS` (and `AAAA` only if IPv6 is configured), check it
resolves (`dig +short <site>`), and start the edge:

```bash
pc up -d web
pc logs web | grep -iE 'certificate obtained|error'
curl -sI https://<site> | grep -iE '^HTTP|strict-transport'
```

Keep `PACKLY_HSTS_MAX_AGE=300` until the launch has been stable, then raise
it (31536000). No preload.

### 5.5 Smoke tests

In this order: each step needs the ones before it. Use three mailboxes the
founder controls (staff owner, buyer, factory); each must sign up and receive
a **real** code by email. Test accounts, organizations and published RFQs
cannot be deleted in the application, so name them clearly.

1. The staff owner signs up on the site, then becomes staff, once:

   ```bash
   pc exec api python -m packly.cli.bootstrap_staff --email <staff owner address>
   # exit 0; 2 = no verified user with that address; 3 = staff org exists
   ```

2. The factory signs up, creates its organization, fills in its profile and a
   product, and uploads the three verification documents. Upload the EICAR
   test string **inside a PDF** first: it must be refused as malware. (A
   `.txt` or `.com` file is refused for its type, before any scan.)
3. Staff approve the verification. The factory is emailed: this proves the
   worker and the queue.
4. The factory lists itself in the directory. Only a verified and listed
   factory can be invited.
5. The buyer signs up, creates its organization, then an RFQ, publishes it
   and invites **only** the test factory, which accepts.
6. Withdraw the test factory's listing before real users arrive.

## 6. Scheduled backups and alerting

### 6.1 Initialize the restic repository (CHANGES STATE, once)

```bash
pc up -d backup-proxy && pc ps backup-proxy      # "healthy"
pc --profile backup run --rm --no-deps --entrypoint restic backup init
pc --profile backup run --rm --no-deps --entrypoint restic backup cat config >/dev/null && echo OK
```

If `init` cannot connect, `pc logs backup-proxy` names the `host:port` that
was refused; compare it with `PACKLY_BACKUP_EGRESS_ALLOW`. Add only a host
the storage provider documents.

**Cloudflare R2.** restic wants one URL with the S3 endpoint first and the
bucket as its first path element (path style; restic uses it by itself for
anything but Amazon and Google). The endpoint alone goes into the allowlist.
`backup.env`, without quotes:

```
RESTIC_REPOSITORY=s3:https://<ENDPOINT>/<BUCKET>
AWS_ACCESS_KEY_ID=<from the bucket's token>
AWS_SECRET_ACCESS_KEY=<from the bucket's token>
AWS_DEFAULT_REGION=auto
```

`prod.env`: `PACKLY_BACKUP_EGRESS_ALLOW=<ENDPOINT>:443`. The token is "Object
Read & Write" for this bucket only.

`<ENDPOINT>` is `<ACCOUNT_ID>.r2.cloudflarestorage.com`, unless the bucket was
created with a **jurisdiction** (`eu`, `us`, `fedramp`): then it is
`<ACCOUNT_ID>.<jurisdiction>.r2.cloudflarestorage.com`, and only that one. A
**location** such as "Western Europe (WEUR)" is a placement hint, not a
jurisdiction, and changes nothing. Cloudflare documents no way to look the
jurisdiction up, so `init` proves it: with the wrong endpoint the bucket is
not found.

**Lock rules: not decided, set none yet.** The token above can delete, so
without further protection an intruder on this server could delete the
backups. Bucket lock rules could prevent that, but they also constrain restic:

| Prefix | restic writes | restic deletes or replaces |
|---|---|---|
| `config`, `keys/` | at `init`; `keys/` on a password change | on a password change or a format upgrade |
| `data/`, `index/` | every backup, new names only | `prune`, `repair index` |
| `snapshots/` | every backup, new names only | `forget`, `tag`, `rewrite` |
| `locks/` | every command | every command: it must **always** be deletable |

So a rule on `locks/`, or one without a prefix, breaks every command. Rules on
the others stop all maintenance while they stand. A rule that expires by age
is no substitute: new snapshots reuse old `data/` objects, which would lose
their protection while still needed.

Try it on a **separate, empty bucket** with "test" in its name and a token of
its own, never on the real one. From a machine with Docker and the backup image:

```bash
T=deploy/selfhosted/ops/s3-repository-test.sh
bash $T plain test-bucket.env          # no rules
# empty the test bucket, set the candidate rules on it, then:
bash $T locked test-bucket.env
bash deploy/selfhosted/ops/repository-lock-check.sh test-bucket.env
# remove the rules, then:
bash $T maintenance test-bucket.env
```

Only if all four pass may the founder decide to set the same rules on the
real bucket. Record the decision here. Then, on the server, after the first
backup by hand (section 6.2):

```bash
bash /opt/packly/current/deploy/selfhosted/ops/repository-lock-check.sh      # "append-only holds"
```

It tries to overwrite and delete one real object under each rule, and
restores anything a missing rule let it delete. **Without** lock rules it
must report problems: that is the accepted risk, to be recorded as such.

Either way the backups are not operational before one real backup has passed

```bash
pc --profile backup run --rm --no-deps --entrypoint restic backup check --read-data   # "no errors were found"
```

and has been restored (section 7.1).

With a provider that has an append-only mode: run `init` with the credential
it requires to create the repository, then switch `backup.env` to the
append-only one.

### 6.2 The jobs

`deploy/selfhosted/ops/backup-run.sh` runs one backup in a new work
directory under an outer timeout. After a **restorable** result it removes
only that run's plaintext staging directory, confirms it is gone, and pings
the dead-man's switch. `deploy/selfhosted/ops/host-check.sh` checks disk,
memory, every service's state and health (and OOM kills), and the server
certificates' expiry. Both are started by systemd timers.

`/opt/packly/env/ops.env` (root, 0600):

```
PACKLY_ENV_FILE=/opt/packly/env/prod.env
PACKLY_BACKUP_WORK_DIR=/opt/packly/backup-work
PACKLY_COMPOSE_PROJECT=packly
PACKLY_TLS_DIR=/opt/packly/tls
PACKLY_BACKUP_PING_URL=
PACKLY_HOSTCHECK_PING_URL=
```

`PACKLY_BACKUP_WORK_DIR` must be the same value as in `prod.env`: the
wrapper removes staging on the host path that compose mounts at `/backup`.
The ping URLs come from an external dead-man's-switch service (founder's
account): the backup check expects one ping a day, at 02:30 UTC
(grace 5 h 30 min: a run may last until its 5 h limit), the host check one
every 15 minutes (grace 10 min). A missing ping alerts, so a job
that never starts alerts too; a `/fail` ping alerts at once.

Install (CHANGES STATE):

```bash
install -m 0644 -o root -g root /opt/packly/current/deploy/selfhosted/systemd/packly-*.service \
  /opt/packly/current/deploy/selfhosted/systemd/packly-*.timer /etc/systemd/system/
systemd-analyze verify /etc/systemd/system/packly-*.service /etc/systemd/system/packly-*.timer
systemctl daemon-reload
systemctl start packly-backup.service          # first run by hand
journalctl -u packly-backup -n 30 --no-pager   # "restorable; ... removed (confirmed)"
systemctl start packly-hostcheck.service
journalctl -u packly-hostcheck -n 30 --no-pager
```

Only when the backup above was restorable, its data was checked and it was
restored (sections 6.1 and 7.1):

```bash
systemctl enable --now packly-backup.timer packly-hostcheck.timer
systemctl list-timers 'packly-*'               # READ-ONLY
```

The units run the scripts from `/opt/packly/current` (root-owned, section
0) and read `/opt/packly/env/ops.env`; adjust both if the layout differs,
never to a user's checkout. They run as root with `UMask=0077`,
`NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=full` and `ProtectHome=yes`,
with `DOCKER_CONFIG=/opt/packly/docker-cli` (section 1: the Compose plugin
must be the system package). The backup unit's `TimeoutStartSec` (5 h) is
above the wrapper's own bound (4 h 30 min + 2 min), so the wrapper's timeout
handling runs first.

Root is needed for one thing: the Docker socket (the `docker` group would be
root-equivalent too). What the backup itself can touch is limited by its
container: UID 10001, read-only root file system, no capabilities,
`no-new-privileges`; the files volume and its secrets mounted read-only. The
host-side wrapper writes only below `PACKLY_BACKUP_WORK_DIR`.

**What the backup container can reach.** Two networks, both `internal` (no
route out) and in gateway mode `isolated` (no address on the host; `internal`
alone would still let it reach every service the host listens on, SSH
included):

| From the backup container | Allowed | Enforced by |
|---|---|---|
| PostgreSQL, port 5432 | yes | `backup_db` holds only PostgreSQL |
| the off-server repository | yes, through `backup-proxy` | exact `host:port` in `PACKLY_BACKUP_EGRESS_ALLOW` |
| any other internet host, external DNS | no | no route; Docker's resolver answers only container names there |
| the host, its published ports, SSH | no | no bridge address on the host, no route |
| Redis, API, worker, web, ClamAV | no | not on its networks; Docker isolates bridges |

`backup-proxy` (`deploy/selfhosted/backup-proxy/proxy.py`) tunnels HTTPS
without decrypting it, resolves the name itself and refuses private
addresses. It runs from the backup image under its own UID, holds no secret
and stays up with the stack; the host check watches it.

Limits, stated plainly:

- This is Docker networking plus an application-level allowlist, not a host
  firewall. Root on the host, or a flaw in Docker or the kernel, bypasses it.
  An egress rule on the host firewall would be a second layer; it is not part
  of this setup.
- The proxy could open other connections if its own code were subverted.
- It cannot tell two customers of the same storage host apart: a compromised
  backup container could write to someone else's bucket there, with that
  bucket's credential.
- Only private and internal addresses are refused. If the allowed name were
  made to resolve to this server's own public address, the tunnel would reach
  the port allowed (443, Caddy) and no other.
- The backup container holds the `packly` database password, which can read
  and change all application data. During a restore (section 7) it also holds
  the superuser's, with which it could run commands inside the PostgreSQL
  container and so reach Redis and the API. Restore only a snapshot you trust.

**Prove it on the host (READ-ONLY)** after the first start and after every
Docker or Compose upgrade. An internal network has no route out either way,
so what shows the isolation is that its bridge has **no address on the
host**:

```bash
for net in data backup_db backup_link; do
  bridge=br-$(docker network inspect packly_$net -f '{{.Id}}' | cut -c1-12)
  ip link show dev "$bridge" >/dev/null &&
    echo "$net $bridge host address: [$(ip -4 -o addr show dev "$bridge" | awk '{print $4}')]"
done
# three lines, each ending in "host address: []"
```

Then from the backup container itself. The gateway addresses are the ones a
missing isolation would open:

```bash
host_ip=$(hostname -I | awk '{print $1}')
pc --profile backup run --rm --no-deps -T -e HOST_IP=$host_ip --entrypoint python backup - <<'PY'
import os, socket, struct

def tcp(host, port):
    try:
        socket.create_connection((host, port), 3).close()
        return "REACHABLE"
    except OSError as error:
        # A refusal comes from a host that answered: it is reachable.
        return "REACHABLE (refused)" if isinstance(error, ConnectionRefusedError) else "blocked"

def address(name):
    try:
        return socket.gethostbyname(name)
    except OSError:
        return None

checks = [("postgres", "postgres", 5432, True), ("backup-proxy", "backup-proxy", 3128, True),
          ("host ssh", os.environ["HOST_IP"], 22, False), ("host https", os.environ["HOST_IP"], 443, False),
          ("internet by address", "1.1.1.1", 443, False), ("internet by name", "example.com", 443, False)]
checks += [(name, name, port, False) for name, port in
           (("redis", 6379), ("api", 8000), ("worker", 9101), ("web", 8443), ("clamav", 3310))]
for line in open("/proc/net/route").read().splitlines()[1:]:
    fields = line.split()
    network = struct.unpack("<L", bytes.fromhex(fields[1]))[0]
    if fields[7] != "00000000":  # an attached subnet: its first address
        gateway = socket.inet_ntoa(struct.pack(">L", network + 1))
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect((gateway, 9))
        # Isolated: no gateway exists, and a container may own that address.
        peers = {probe.getsockname()[0], *map(address, ("postgres", "backup-proxy"))}
        if gateway not in peers:
            checks += [(f"gateway {gateway}", gateway, port, False) for port in (22, 443)]
bad = 0
for name, host, port, wanted in checks:
    seen = tcp(host, port)
    good = seen.startswith("REACHABLE") == wanted
    bad += not good
    print("ok  " if good else "FAIL", f"{name}:{port}", seen)
print("isolation holds" if not bad else f"{bad} PROBLEM(S)")
PY
```

### 6.3 When a backup job fails

| Exit | Meaning | Action |
|---|---|---|
| 1 | not restorable (`findings`/`failed`) or configuration error | read `journalctl -u packly-backup`; findings: `backup-restore.md` "Missing objects". The staging copy is **kept** for diagnosis |
| 3 | restorable, but the plaintext staging copy remains | below |

For exit 3: confirm that no backup is running
(`docker ps --filter label=com.docker.compose.service=backup`), and that the
run's attestation is restorable
(`pc --profile backup run --rm --no-deps --entrypoint restic backup snapshots --tag status:restorable`).
Then remove **only** the directory named in the log:
`rm -rf --one-file-system /opt/packly/backup-work/run-<timestamp>`.
Never delete anything in the repository. Retention (`restic forget`/`prune`,
`python -m packly.cli.backup_prune`) is a separate operation that needs
approval.

## 7. Restore

A restore never overwrites anything: it creates a new database (it fails if
the name exists) and fills an empty files target, verifies both exactly
against the backup's manifest (`verify_restore`), revokes every session,
cancels queued email, and only then gives the database its final name.

The restore needs an administrative connection (it creates the database and
the `packly_owner` role); the verification connects to the new database. The
standing `pgpass` allows neither, and is **never edited**: the nightly backup
mounts it. Instead, this helper gives one command a temporary `pgpass` of
exactly one line. The file lives in a root-only directory on `/run` (memory,
never on disk) and is removed when the command ends, fails or is
interrupted. Define it in the same root shell as `pc` (section 0.2):

```bash
with_pgpass() (   # PROD_ENV_NAME DATABASE USER, then `run` options and command
  key=$1 database=$2 user=$3; shift 3
  dir=$(mktemp -d /run/packly-cred.XXXXXX) || exit 1
  trap 'rm -rf -- "$dir"' EXIT
  trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
  value=$(sed -n "s/^$key=//p" /opt/packly/env/prod.env)
  [ -n "$value" ] || { echo "$key is not set" >&2; exit 1; }
  (umask 077; printf 'postgres:5432:%s:%s:%s\n' "$database" "$user" "$value" > "$dir/pgpass") || exit 1
  unset value
  chmod 0400 "$dir/pgpass" && chown 10001:10001 "$dir/pgpass" || exit 1
  pc --profile backup run --rm --no-deps -v "$dir/pgpass:/run/pgpass:ro" \
    -e PGPASSFILE=/run/pgpass "$@"
)
table_sums() {   # DATABASE: name|rows|checksum of every table, then END|<number of tables>
  pc exec -T postgres psql -X -q -U postgres -d "$1" -v ON_ERROR_STOP=1 -tA <<'SQL'
SELECT format('SELECT %L, count(*), md5(coalesce(string_agg(md5(t::text), '''' ORDER BY md5(t::text)), '''')) FROM public.%I t', tablename, tablename)
FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'worker_heartbeats' ORDER BY tablename \gexec
SELECT 'END', count(*) FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'worker_heartbeats';
SQL
}
compare_restored() (   # STAMP: every differing table, then "N table(s) differ"
  # Fails, and prints no number, unless both databases were read completely.
  stop() { echo "STOP: $1. Nothing was compared or changed." >&2; exit 1; }
  [[ $1 =~ ^[0-9]{12}$ ]] || stop "ts must be the 12 digits used for this restore"
  dir=$(mktemp -d) || stop "no temporary directory"
  trap 'rm -r "$dir"' EXIT   # names, row counts and checksums only
  for name in packly "packly_restore_$1"; do
    table_sums "$name" > "$dir/$name" || stop "$name could not be read"
    # Only well-formed lines, the end marker last, and as many tables as it says.
    awk -F'|' '
      ended { bad = 1 }
      $1 == "END" { ended = 1; if (NF != 2 || rows == 0 || $2 != rows) bad = 1; next }
      NF != 3 || $1 == "" || $2 !~ /^[0-9]+$/ || $3 !~ /^[0-9a-f]+$/ || length($3) != 32 { bad = 1 }
      { rows++ }
      END { exit !(ended && !bad) }' "$dir/$name" || stop "the result for $name is incomplete"
  done
  awk -F'|' '
    $1 == "END" { next }
    NR == FNR { live[$1] = $0; next }
    { if (live[$1] != $0) print $1; delete live[$1] }
    END { for (name in live) print name }' \
    "$dir/packly" "$dir/packly_restore_$1" > "$dir/differ" || stop "the comparison failed"
  sort "$dir/differ" > "$dir/sorted" || stop "the comparison failed"
  count=$(wc -l < "$dir/sorted") || stop "the comparison failed"
  cat "$dir/sorted" && echo "$((count)) table(s) differ"
)
ADMIN='PACKLY_RESTORE_ADMIN_URL=postgresql://postgres@postgres:5432/postgres?sslmode=verify-full&sslrootcert=/run/packly/db-ca.pem'
```

Only a killed shell (`kill -9`) or a power loss can skip the removal; a
reboot clears `/run`. `ls -d /run/packly-cred.*` must find nothing when no
restore is running.

Use a digits-only stamp in names (`ts=$(date -u +%Y%m%d%H%M)`): PostgreSQL
folds unquoted names to lower case.

### 7.1 Restore into a NEW database and files target (drill; app keeps running)

This leaves the live database and files untouched, so api and worker may keep
running: they never connect to the new name. Set `run` to the `run_id` of a
`restorable` backup (`journalctl -u packly-backup`), then run the rest as it
stands. Stop at the first result that differs from the comment.

```bash
run=<run id>
ts=$(date -u +%Y%m%d%H%M)
with_pgpass PACKLY_PG_SUPERUSER_PASSWORD '*' postgres -e "$ADMIN" backup \
  packly.cli.restore --database packly_drill_$ts --files-target /backup/drill-$ts/files --run $run
# exit 0, "ok": true, "problems": []
read -r snapshot source < <(pc --profile backup run --rm --no-deps -T --entrypoint restic backup \
  snapshots --json --tag "packly-backup,run:$run" |
  python3 -c 'import json, sys; [s] = json.load(sys.stdin); print(s["id"], s["paths"][0])')
pc --profile backup run --rm --no-deps --entrypoint sh backup -c \
  "restic dump $snapshot $source/manifest.json > /backup/drill-$ts/manifest.json"
with_pgpass PACKLY_PG_APP_PASSWORD packly_drill_$ts packly \
  -e "PACKLY_VERIFY_DATABASE_URL=postgresql://packly@postgres:5432/packly_drill_$ts?sslmode=verify-full&sslrootcert=/run/packly/db-ca.pem" \
  backup packly.cli.verify_restore --manifest /backup/drill-$ts/manifest.json --files-root /backup/drill-$ts/files
# exit 0, "ok": true
ls -d /run/packly-cred.* 2>/dev/null                    # nothing
stat -c '%u %a' /opt/packly/backup-secrets/pgpass       # 10001 400
```

A failed `packly.cli.restore` drops its own database. It can leave a partial
`/opt/packly/backup-work/drill-<ts>`, readable only by UID 10001 and root.

Check ownership (READ-ONLY): the database and every object are owned by
`packly_owner`, `public` by `pg_database_owner`, and `packly` is a member of
`packly_owner`. The Alembic revision equals `alembic heads` of the running
image. A drill from the off-server repository on **another machine** is part
of launch readiness. Removing the drill database and directory needs
approval: they hold a full copy of production data.

### 7.2 Restore over the live database (incident)

Not yet drilled on the production host. **Rehearse it there, with test
data, before launch.**

**Stop the API and the worker first, and keep them stopped until the switch
is complete.** Otherwise they keep writing to the database being replaced.

```bash
run=<run id>
ts=$(date -u +%Y%m%d%H%M)
systemctl stop packly-backup.timer
pc stop web                 # no new requests
pc stop api worker          # the worker finishes its running jobs
pc exec postgres psql -U postgres -tAc \
  "select count(*) from pg_stat_activity where datname='packly' and backend_type='client backend'"
# 0 (no connection left)
```

Restore into new targets: a new database and a new, empty files volume.

```bash
docker volume create packly_files_restore_$ts
docker run --rm --network none --user 0 -v packly_files_restore_$ts:/v \
  --entrypoint chown "$(sed -n 's/^PACKLY_POSTGRES_IMAGE=//p' /opt/packly/env/prod.env)" 10001:10001 /v
with_pgpass PACKLY_PG_SUPERUSER_PASSWORD '*' postgres -e "$ADMIN" \
  -v packly_files_restore_$ts:/restore backup \
  packly.cli.restore --database packly_restore_$ts --files-target /restore/files --run $run
# exit 0, "ok": true
```

Keep the current state (both copies are the way back):

```bash
img=$(sed -n 's/^PACKLY_POSTGRES_IMAGE=//p' /opt/packly/env/prod.env)
docker volume create packly_files_pre_restore_$ts
docker run --rm --network none --user 0 -v packly_files:/from:ro -v packly_files_pre_restore_$ts:/to \
  --entrypoint sh "$img" -c 'cp -a /from/. /to/ && diff -r /from /to && echo copied'
```

**See what this restore discards.** Every table whose content differs from
the backup is listed: rows added, changed or deleted since. The restore itself
always changes `sessions` (all revoked) and may change `email_messages` and
`jobs` (pending email cancelled). Anything else is data written after the
backup:

```bash
compare_restored "$ts"
```

**`STOP` means that there is no result**, not that nothing differs: a database
could not be read completely. Find out why. Do not go on, and never rename the
databases by hand.

If the list holds data someone needs, stop here: nothing has changed yet.
Going on requires typing the number just printed. The discarded state is
kept, in `packly_pre_restore_$ts` and its files volume, but the application
will no longer show it.

Switch the database, then the files. The block compares again itself, so it
never relies on an earlier result. Both renames are one transaction, and the
files follow only if it succeeded: without a complete comparison, without a
restored database, or without the right number, this changes nothing.

```bash
accept=<the number of differing tables>
report=$(compare_restored "$ts") && [ "${report##*$'\n'}" = "$accept table(s) differ" ] ||
  { echo "STOP: no complete comparison, or not that number. Nothing was switched." >&2; false; } &&
pc exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 --single-transaction \
  -c "ALTER DATABASE packly RENAME TO packly_pre_restore_$ts" \
  -c "ALTER DATABASE packly_restore_$ts RENAME TO packly" &&
docker run --rm --network none --user 0 -v packly_files:/live -v packly_files_restore_$ts:/restored:ro \
  --entrypoint sh "$img" -c 'test -d /restored/files && find /live -mindepth 1 -delete && cp -a /restored/files/. /live/ && diff -r /restored/files /live && echo switched'
```

The restored database is owned by `packly_owner`; the application's login
`packly` is a member, so it can read, write and migrate (this is the model
the rehearsal tests prove). Start, check, smoke test (everyone signs in
again: every session was revoked):

```bash
pc up -d --wait api worker web
pc ps
pc exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=5).read())"
systemctl start packly-backup.timer
```

Keep `packly_pre_restore_$ts` and the `packly_files_pre_restore_$ts` volume
until the founder approves their removal. Redis needs nothing: sign-in codes
expire, and sessions live in PostgreSQL.

**If the restored state is wrong**, with api and worker stopped again: rename
`packly` to `packly_failed_restore_$ts` and `packly_pre_restore_$ts` back to
`packly`; copy `packly_files_pre_restore_$ts` back into `packly_files`
(the same `find ... -delete && cp -a` step, from the pre-restore volume).

## 8. Releases and rollback

### 8.1 Prepare (the site stays up)

1. Install the new commit (section 0.2) but do **not** make it current.
2. Build, scan and record its images (section 4).
3. Copy `prod.env` to `prod.env.next` (`cp -p`), set the new image IDs there,
   and add any variable the new `.env.prod.example` introduces. Check it with
   the new files: `docker compose -p packly -f
   /opt/packly/releases/$sha/deploy/compose.prod.yml -f
   /opt/packly/releases/$sha/deploy/selfhosted/compose.datastores.yml --env-file
   /opt/packly/env/prod.env.next config --quiet`.

### 8.2 Close, back up, migrate (the site is down)

The final backup is worth something only if nothing is written after it. So
the order is: stop the edge, then the API and the worker (which finishes its
running jobs), prove that nothing is connected, back up **with the old
release**, prove it again, and only then switch and migrate. The API starts
last, and alone: the edge and the worker stay down, so still nobody writes.
The block stops at the first error. The host check will alert meanwhile.

```bash
sha=<the new commit, full 40 hex>
(
  set -euo pipefail
  quiet() {   # no writer runs and nothing is connected to the database
    test -z "$(pc ps -q --status running web api worker)"
    test 0 = "$(pc exec -T postgres psql -U postgres -tAc \
      "select count(*) from pg_stat_activity where datname='packly' and backend_type='client backend'")"
  }
  test -d /opt/packly/releases/$sha/deploy
  test -s /opt/packly/env/prod.env.next
  systemctl stop packly-backup.timer
  pc stop web
  pc stop api worker
  # 0: the worker drained. 137: killed after 45 s with a job still running.
  test 0 = "$(docker inspect -f '{{.State.ExitCode}}' "$(pc ps -aq worker)")"
  quiet
  systemctl start packly-backup.service
  run=$(journalctl _SYSTEMD_INVOCATION_ID="$(systemctl show -p InvocationID --value packly-backup.service)" -o cat --no-pager |
    sed -n '/"status": "restorable"/s/.*"run_id": "\([0-9a-f]*\)".*/\1/p')
  test -n "$run"
  echo "$run" > /opt/packly/releases/$sha.final-backup
  quiet
  cp -p /opt/packly/env/prod.env /opt/packly/env/prod.env.before-$sha
  readlink /opt/packly/current > /opt/packly/releases/$sha.previous
  mv /opt/packly/env/prod.env.next /opt/packly/env/prod.env
  ln -sfn releases/$sha /opt/packly/current.new
  mv -T /opt/packly/current.new /opt/packly/current
  pc run --rm --no-deps -T api alembic upgrade head
  quiet
  pc up -d --wait api
  pc exec -T api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=5).read())"
  echo "MIGRATED, STILL CLOSED: final backup $run"
)
```

If it stopped before `MIGRATED`: before the switch, `pc up -d --wait` and
`systemctl start packly-backup.timer` reopen the old release, and nothing was
lost. After it (`/opt/packly/releases/$sha.previous` exists), use 8.4.

If the release changes a **network** in a compose file, run `pc up -d
--force-recreate --wait postgres redis backup-proxy api` next. Compose (seen
with 5.8.1) otherwise recreates the network but reattaches the running
containers without their service names: it exits 0, yet `postgres` and `redis`
no longer resolve and the API answers 503. Then repeat the isolation check
(section 6.2).

### 8.3 Open

**From this command on, users and the worker write.** Until now a rollback
loses nothing; afterwards it discards what they wrote.

```bash
pc up -d --wait
systemctl start packly-backup.timer
```

Then the smoke tests.

### 8.4 Rollback

**The release had no migration** (`alembic upgrade head` ran nothing): go back
to the previous files and images. The database is not touched and nothing is
lost.

**The release migrated the database:** downgrades are not a supported
operation (`a8c4e6f2b9d3` refuses once used). After 8.3, prefer a corrected
release: going back discards every write since the final backup. If going back
is the decision, do the block below, then restore the final backup with
section 7.2, `run` being the value printed here. 7.2 is the only way to put a
restored database in place: it lists every table that differs, and does not
switch without a complete comparison and their number. If it says `STOP`,
stay closed and find out why. If 8.3 never ran,
only `sessions`, `email_messages`, `jobs`, `alembic_version` and the tables
the migration changed may appear. Any other name means that something was
written: stop and find out what.

Both cases start with:

```bash
sha=<the commit to undo, full 40 hex>
(
  set -euo pipefail
  systemctl stop packly-backup.timer
  pc stop web
  pc stop api worker
  cp -p /opt/packly/env/prod.env.before-$sha /opt/packly/env/prod.env
  ln -sfn "$(cat /opt/packly/releases/$sha.previous)" /opt/packly/current.new
  mv -T /opt/packly/current.new /opt/packly/current
  echo "back on $(readlink /opt/packly/current); final backup: $(cat /opt/packly/releases/$sha.final-backup)"
)
```

Without a migration, `pc up -d --wait` and `systemctl start
packly-backup.timer` finish the rollback. With one, section 7.2 does.

Never, without an explicit decision: `pc down -v`, `docker volume rm`,
`docker system prune --volumes`, `DROP DATABASE`, `restic forget`/`prune`,
or anything from `deploy/demo/`.
