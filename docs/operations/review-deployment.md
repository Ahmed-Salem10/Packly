# Review deployment (invited people only)

The production stack on the production host name, closed to everyone without a
reviewer password. For showing the site before launch. It uses the same
images, checks and secrets as [production-selfhosted.md](production-selfhosted.md);
this page only says what differs. Use test data only.

**How it is closed.** A visitor gets a browser password prompt. A correct name
and password are exchanged for a cookie (14 days) that opens the site.
Without it every path answers 401: pages, files, the API and `/healthz`. The
only exception is Resend's signed delivery webhook. Reviewers then sign in to
Packly itself as usual, with a code sent by email. Rules:
`deploy/caddy/access/review.caddy`; tests: `test_edge_review_gate.py`.

**What it skips.** Sections 6 to 8 of the runbook (backups, monitoring,
rollback) are not done, so review data has no backup and must be expendable:
invented companies, prices and documents, never a real customer's.
All of them are required before real customers.

## Steps

As root on the server, in one shell. Do sections 0 to 4 of the runbook first,
with these differences:

- In section 2, no backup repository is needed yet. Set
  `PACKLY_BACKUP_EGRESS_ALLOW=backup.invalid:443` and create an empty
  `/opt/packly/env/backup.env` (root, 0600). Do not run `restic init`.
- In section 4, write `PACKLY_RELEASE_GATE=review` instead of `=1`. The gate
  must still exit 0. It passes a finding that a named person accepted for the
  review site only; the production gate (`=1`) never does.

### 1. The gate's secrets (CHANGES STATE, once)

```bash
(
umask 077
install -d -m 0700 -o root -g root /opt/packly/review
grep -q '^PACKLY_REVIEW_COOKIE=' /opt/packly/env/prod.env ||
  printf 'PACKLY_REVIEW_COOKIE=%s\nPACKLY_REVIEW_ACCOUNTS_FILE=/opt/packly/review/accounts\n' \
    "$(openssl rand -hex 32)" >> /opt/packly/env/prod.env
[ -e /opt/packly/review/accounts ] ||
  install -m 0440 -o root -g 10002 /dev/null /opt/packly/review/accounts
)
```

### 2. One password per reviewer (CHANGES STATE)

Let your password manager generate a password of at least 20 characters, and
save it there. Repeat with another `name` for each person.

```bash
name=manager
image=$(sed -n 's/^PACKLY_WEB_IMAGE=//p' /opt/packly/env/prod.env)
read -rsp "Password for $name (not shown): " password; echo
if [ "${#password}" -ge 20 ] &&
  hash=$(printf '%s\n' "$password" | docker run --rm -i --network none --entrypoint caddy "$image" hash-password)
then printf '%s %s\n' "$name" "$hash" >> /opt/packly/review/accounts && echo "added $name"
else echo "STOP: nothing added (at least 20 characters are needed)" >&2; fi
unset password hash
```

Paste the password at the prompt. It is never printed, never part of a
command and never in the shell history; the server keeps only a bcrypt hash.
Send each reviewer the link and the name in one message and the password
through another channel (a password manager's share link or a call). Never put
the password in the URL.

### 3. The helper with the gate (define it again in every new shell)

**Always use this `pc`, not the runbook's.** The runbook's version leaves the
gate out, and its next `pc up` would open the site to everyone.

```bash
pc() {
  docker compose -p packly \
    -f /opt/packly/current/deploy/compose.prod.yml \
    -f /opt/packly/current/deploy/selfhosted/compose.datastores.yml \
    -f /opt/packly/current/deploy/review/compose.review.yml \
    --env-file /opt/packly/env/prod.env "$@"
}
pc config --quiet && echo OK
```

### 4. Start

Sections 5.1 to 5.4 of the runbook, with this `pc`. `web` comes last, so
nothing is reachable before the gate exists.

Before the very first `pc up`, this must print nothing. Any line is a volume
with older data: stop and find out what it is, delete nothing.

```bash
docker volume ls -q --filter label=com.docker.compose.project=packly
```

### 5. Check that it is closed

On the server, then once more from another network:

```bash
site=$(sed -n 's/^PACKLY_SITE_ADDRESS=//p' /opt/packly/env/prod.env)
for path in / /healthz /v1/me /index.html; do
  curl -s -o /dev/null -w "%{http_code} $path\n" "https://$site$path"     # 401 for each
done
```

Any other answer: `pc stop web` and find out why. Then open the site in a
browser, enter a reviewer's name and password, and do section 5.5.

### 6. Check that only the web server is reachable

On the server (READ-ONLY). First command: only `web` shows `0.0.0.0` or `[::]`,
with ports 80 and 443. Second: `published` is empty for both. Third: prints
nothing.

```bash
docker ps --format '{{.Names}}: {{.Ports}}'
for s in postgres redis; do echo "$s published: [$(docker port "$(pc ps -q $s)")]"; done
ss -ltnH | grep -E ':(5432|6379|8000|9101|3310|2019) '
```

From a computer outside the server's network (PowerShell). 80 and 443 answer
`True`, every other port `False`:

```powershell
foreach ($port in 80,443,5432,6379,8000,9101,3310,2019) {
  "$port " + (Test-NetConnection <server address> -Port $port -InformationLevel Quiet -WarningAction SilentlyContinue)
}
```

Repeat it with the IPv6 address if the server has one.

### 7. Check the data

No program can prove that data is invented; a person reads this list (READ-ONLY)
after setting up the demonstration and before inviting anybody, and again before
each new group. Every organization and factory must be one you made up; the only
real addresses are the reviewers' own.

```bash
pc exec -T postgres psql -U postgres -d packly -P pager=off \
  -c "select email, created_at from users order by 2" \
  -c "select name, type, created_at from organizations order by 3" \
  -c "select (select count(*) from factories) factories, (select count(*) from files) files"
```

## Changing reviewers

To remove somebody, delete their line from the accounts file **and** replace
the cookie value, which signs every reviewer out. After any change, recreate
the container:

```bash
sed -i "s|^PACKLY_REVIEW_COOKIE=.*|PACKLY_REVIEW_COOKIE=$(openssl rand -hex 32)|" /opt/packly/env/prod.env   # only when removing
pc up -d --force-recreate web
```

## Going public later

Only after sections 5 to 8 of the runbook, and only when the images pass the
production gate (`PACKLY_RELEASE_GATE=1`, section 4), which refuses every
review-only acceptance. Start with an empty database: no review data goes
public. Then define the runbook's own `pc`
again, run `pc up -d web`, and delete `/opt/packly/review`.
