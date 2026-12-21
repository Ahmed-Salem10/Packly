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
| `/opt/packly/env/backup.env` | root | 0600 | `RESTIC_REPOSITORY` and the storage provider's **append-only** credential |
| `/opt/packly/env/ops.env` | root | 0600 | settings for the systemd units (section 6) |
| `/opt/packly/tls/postgres/`, `/opt/packly/tls/redis/` | root (dir) | 0755 | server certificate (999, 0644), key (999, **0600**), `ca.pem` (999, 0644) |
| `/opt/packly/ca/` | root | **0555** | `db-ca.pem` (root, **0444**): the private CA certificate clients verify against |
| `/opt/packly/backup-secrets/` | 10001 | 0700 | `pgpass`, `restic-password` (10001, **0400**) |
| `/opt/packly/backup-work/` | 10001 | 0700 | backup staging, restic cache, `tmp/` (10001, 0700) |
| `/opt/packly/scans/<commit>/` | root | 0700 | SBOMs, scan reports, recorded image IDs |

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

As root, for the reviewed commit `$sha`:

```bash
sha=<the reviewed commit, full 40 hex>
UP='runuser -u packlyadmin -- git upload-pack'
install -d -m 0755 -o root -g root /opt/packly /opt/packly/releases
install -d -m 0700 -o root -g root /opt/packly/docker-cli
# First time: clone. Later: fetch. Both verify every object received.
[ -d /opt/packly/src/.git ] \
  || git clone -q --no-checkout --upload-pack="$UP" file:///home/packlyadmin/packly /opt/packly/src
git -C /opt/packly/src fetch -q --upload-pack="$UP" file:///home/packlyadmin/packly \
  "+refs/heads/*:refs/remotes/checkout/*"
git -C /opt/packly/src -c advice.detachedHead=false checkout -q --detach "$sha"
test "$(git -C /opt/packly/src rev-parse HEAD)" = "$sha" && echo "HEAD is the reviewed commit"
git -C /opt/packly/src fsck --full --no-progress && echo "fsck ok"
test ! -e /opt/packly/releases/$sha        # a release is never overwritten
tmp=$(mktemp -d /opt/packly/releases/.incoming.XXXXXX)
git -C /opt/packly/src archive "$sha" deploy | tar -x -C "$tmp" --no-same-owner
chown -R root:root "$tmp"
chmod -R u=rwX,go=rX "$tmp"                # dirs 0755, files 0644, scripts 0755
mv "$tmp" /opt/packly/releases/$sha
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
docker version --format '{{.Server.Version}}'
DOCKER_CONFIG=/opt/packly/docker-cli docker compose version
ls /usr/libexec/docker/cli-plugins/docker-compose /usr/lib/docker/cli-plugins/docker-compose 2>/dev/null
python3 --version                                     # 3.11+ (the scan gate)
df -h / /var/lib/docker
free -m
command -v bash runuser                               # /usr/bin/bash (the systemd units)
```

Expected: the reviewed commit, a clean tree, enough free disk for two
copies of the database and the files plus the images. **`docker compose`
must work with `DOCKER_CONFIG=/opt/packly/docker-cli`**: the systemd jobs
run with that setting and `ProtectHome=yes`, so a Compose plugin installed
only under `/root/.docker` would not be found. Install Docker's
`docker-compose-plugin` package, which places it under
`/usr/libexec/docker/cli-plugins`.

## 2. Directories and secrets (CHANGES STATE, once)

```bash
umask 077
install -d -m 0755 -o root -g root /opt/packly /opt/packly/tls
install -d -m 0700 -o root -g root /opt/packly/env /opt/packly/scans
install -d -m 0755 -o root -g root /opt/packly/tls/postgres /opt/packly/tls/redis
install -d -m 0700 -o 10001 -g 10001 /opt/packly/backup-secrets \
  /opt/packly/backup-work /opt/packly/backup-work/tmp
install -m 0600 -o root -g root /opt/packly/current/deploy/.env.prod.example /opt/packly/env/prod.env
```

Generate the datastore secrets straight into `prod.env` (hex only: they are
embedded in URLs and in a Redis config file):

```bash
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
```

(The generated values pass through `sed`'s command line for an instant:
acceptable on a host where only the operator has a shell.)

Then edit `prod.env` (`nano /opt/packly/env/prod.env`) for the values only a
person can supply: `PACKLY_SITE_ADDRESS`, `PACKLY_ACME_EMAIL`,
`RESEND_API_KEY` (sending-only key), `EMAIL_FROM` (an address on the
verified sending domain), `RESEND_WEBHOOK_SECRET` (section 5.3), and the
paths:

```
PACKLY_DB_CA_FILE=/opt/packly/ca/db-ca.pem
PACKLY_TLS_DIR=/opt/packly/tls
PACKLY_BACKUP_ENV_FILE=/opt/packly/env/backup.env
PACKLY_BACKUP_SECRETS_DIR=/opt/packly/backup-secrets
PACKLY_BACKUP_WORK_DIR=/opt/packly/backup-work
```

**Escrow the restic password now**, before the first backup: display it once
on the console (`cat /opt/packly/backup-secrets/restic-password`), store it
in the founder's offline password manager, and clear the screen. Without it
every backup is unreadable.

Create `/opt/packly/env/backup.env` (root, 0600) with `RESTIC_REPOSITORY`
(an **off-server** repository) and the provider's credential variables, for
an **append-only** key. The delete key, needed only for approved retention
(`backup_prune`), stays offline.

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
sha=$(git rev-parse HEAD)                    # = the reviewed commit
test -z "$(git status --porcelain)"          # clean
docker build --tag packly-api:$sha packly
docker build --file frontend/Dockerfile --tag packly-web:$sha .
docker build --target backup --tag packly-backup:$sha packly
docker build --tag packly-clamav:$sha deploy/clamav
docker build --tag packly-postgres:$sha deploy/demo/postgres
docker build --tag packly-redis:$sha deploy/demo/redis
packly/scripts/scan_images.sh /opt/packly/scans/$sha \
  api=packly-api:$sha web=packly-web:$sha backup=packly-backup:$sha \
  clamav=packly-clamav:$sha postgres=packly-postgres:$sha redis=packly-redis:$sha
echo "scan gate exit=$?"                                       # must be 0
for n in api web backup clamav postgres redis; do
  printf '%s=%s\n' "$n" "$(docker image inspect -f '{{.Id}}' packly-$n:$sha)"
done | tee /opt/packly/scans/$sha/image-ids.txt
```

The scanner downloads its vulnerability database (outbound HTTPS). Exit 1
is a policy failure (High or Critical finding): **do not deploy**; 2 is a
scanner error: fix and rescan. Set the six image variables in `prod.env` to
the recorded **image IDs** (`PACKLY_API_IMAGE=sha256:...`, and so on for
`WEB`, `BACKUP`, `CLAMAV`, `POSTGRES`, `REDIS`). An image ID names exactly
the scanned bytes; a tag can be moved. Keep the previous release's IDs (and
images) for rollback.

Render the configuration (READ-ONLY): `pc config --quiet && echo OK`.

## 5. First deployment (CHANGES STATE, in this order)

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

### 5.3 Email webhook, then the application

The API and the worker refuse to start without `RESEND_WEBHOOK_SECRET`. In
Resend (founder): create the webhook for
`https://<PACKLY_SITE_ADDRESS>/v1/webhooks/resend` with the events listed in
`email-delivery.md`; put its signing secret in `prod.env`. Do not invent a
value.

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

Only `web` publishes ports (80 and 443). PostgreSQL and Redis are on the
internal `data` network and publish nothing. Then create the DNS `A` record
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

Follow `staging-checklist.md` section 4.7, with a mailbox the founder
controls: real sign-in code email, create an organization, create an RFQ,
send and accept an invitation, upload an image (and confirm that the EICAR
test file is rejected). Then create the staff organization once:

```bash
pc exec api python -m packly.cli.bootstrap_staff --email <founder address>
# exit 0; 2 = no verified user with that address; 3 = staff org exists
```

## 6. Scheduled backups and alerting

### 6.1 Initialize the restic repository (CHANGES STATE, once)

```bash
pc --profile backup run --rm --no-deps --entrypoint restic backup init
pc --profile backup run --rm --no-deps --entrypoint restic backup cat config >/dev/null && echo OK
```

Run `init` with the credential the provider requires to create the
repository. Then switch `backup.env` to the append-only credential.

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
account): the backup check expects one ping a day (grace 2 h), the host
check one every 15 minutes (grace 10 min). A missing ping alerts, so a job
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
`no-new-privileges`; the files volume and its secrets mounted read-only; the
network `backup_db`, which holds PostgreSQL and nothing else (not Redis, the
API or ClamAV), plus its own egress network `backup_egress` for the
off-server repository. The host-side wrapper writes only below
`PACKLY_BACKUP_WORK_DIR`.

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
the `packly_owner` role). For the duration of a restore only, add the
superuser line to the backup `pgpass`, and remove it afterwards:

```bash
su=$(sed -n 's/^PACKLY_PG_SUPERUSER_PASSWORD=//p' /opt/packly/env/prod.env)
chmod 0600 /opt/packly/backup-secrets/pgpass
printf 'postgres:5432:*:postgres:%s\n' "$su" >> /opt/packly/backup-secrets/pgpass
chmod 0400 /opt/packly/backup-secrets/pgpass; unset su
# ... restore ...
sed -i '/^postgres:5432:\*:postgres:/d' /opt/packly/backup-secrets/pgpass
```

and use

```
ADMIN='PACKLY_RESTORE_ADMIN_URL=postgresql://postgres@postgres:5432/postgres?sslmode=verify-full&sslrootcert=/run/packly/db-ca.pem'
```

Use a digits-only stamp in names (`ts=$(date -u +%Y%m%d%H%M)`): PostgreSQL
folds unquoted names to lower case.

### 7.1 Restore into a NEW database and files target (drill; app keeps running)

This leaves the live database and files untouched, so api and worker may keep
running: they never connect to the new name.

```bash
ts=$(date -u +%Y%m%d%H%M)
pc --profile backup run --rm --no-deps -e "$ADMIN" backup \
  packly.cli.restore --database packly_drill_$ts --files-target /backup/drill-$ts/files \
  [--run <run id>]
# exit 0, "ok": true, "problems": []
pc --profile backup run --rm --no-deps --entrypoint sh backup -c \
  "restic dump <data snapshot> /backup/<run dir>/manifest.json > /backup/drill-$ts/manifest.json"
pc --profile backup run --rm --no-deps \
  -e "PACKLY_VERIFY_DATABASE_URL=postgresql://packly@postgres:5432/packly_drill_$ts?sslmode=verify-full&sslrootcert=/run/packly/db-ca.pem" \
  backup packly.cli.verify_restore --manifest /backup/drill-$ts/manifest.json --files-root /backup/drill-$ts/files
# "ok": true
```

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
ts=$(date -u +%Y%m%d%H%M)
systemctl stop packly-backup.timer
pc stop web worker api
pc exec postgres psql -U postgres -tAc \
  "select count(*) from pg_stat_activity where datname='packly' and backend_type='client backend'"
# 0 (no connection left)
```

Restore into new targets: a new database and a new, empty files volume.

```bash
docker volume create packly_files_restore_$ts
docker run --rm --network none --user 0 -v packly_files_restore_$ts:/v \
  --entrypoint chown "$(sed -n 's/^PACKLY_POSTGRES_IMAGE=//p' /opt/packly/env/prod.env)" 10001:10001 /v
pc --profile backup run --rm --no-deps -e "$ADMIN" -v packly_files_restore_$ts:/restore backup \
  packly.cli.restore --database packly_restore_$ts --files-target /restore/files [--run <run id>]
# exit 0, "ok": true
```

Keep the current state (both copies are the way back):

```bash
img=$(sed -n 's/^PACKLY_POSTGRES_IMAGE=//p' /opt/packly/env/prod.env)
docker volume create packly_files_pre_restore_$ts
docker run --rm --network none --user 0 -v packly_files:/from:ro -v packly_files_pre_restore_$ts:/to \
  --entrypoint sh "$img" -c 'cp -a /from/. /to/ && diff -r /from /to && echo copied'
```

Switch the database, then the files:

```bash
pc exec postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 \
  -c "ALTER DATABASE packly RENAME TO packly_pre_restore_$ts" \
  -c "ALTER DATABASE packly_restore_$ts RENAME TO packly"
docker run --rm --network none --user 0 -v packly_files:/live -v packly_files_restore_$ts:/restored:ro \
  --entrypoint sh "$img" -c 'find /live -mindepth 1 -delete && cp -a /restored/files/. /live/ && diff -r /restored/files /live && echo switched'
```

The restored database is owned by `packly_owner`; the application's login
`packly` is a member, so it can read, write and migrate (this is the model
the rehearsal tests prove). Start, check, smoke test (everyone signs in
again: every session was revoked):

```bash
pc up -d api worker web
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

A later release, in order: install it as a new release (section 0.2, which
also repoints `current`); verify (section 1); build, scan and record
(section 4); run a backup and require exit 0
(`systemctl start packly-backup.service`); keep a copy of `prod.env`
(`cp -p prod.env prod.env.$(date -u +%Y%m%d%H%M)`); set the new image IDs;
`pc stop worker api`; migrate (section 5.2); `pc up -d api worker web`;
readiness and smoke tests.

Rollback:

- **The release had no migration:** point `current` back at the previous
  release (`ln -sfn releases/<previous> /opt/packly/current.new && mv -T
  /opt/packly/current.new /opt/packly/current`), put the previous image IDs
  back (from the saved `prod.env.*`) and `pc up -d api worker web`.
- **The release migrated the database:** downgrades are not a supported
  operation (`a8c4e6f2b9d3` refuses once used). Restore the backup taken
  just before the migration (section 7.2), with the previous image IDs.

Never, without an explicit decision: `pc down -v`, `docker volume rm`,
`docker system prune --volumes`, `DROP DATABASE`, `restic forget`/`prune`,
or anything from `deploy/demo/`.
