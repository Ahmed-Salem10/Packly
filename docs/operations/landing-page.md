# Landing page for factories

A static page at the public host name while the application is not open. One
container with the web image; no API, sign-up, form, database, cookie, script
or secret. Factories contact Packly by WhatsApp or email, outside this system.
Files: `deploy/landing/`. Tests: `packly/tests/test_landing_page.py`.

It needs none of the postgres image's pending findings to be accepted: that
image does not run. The web image must pass the **production** scan gate.

It uses ports 80 and 443, so it cannot run beside the application or the
review site (`review-deployment.md`) on the same host. Publishing it opens
nothing else and is not a step towards accepting registrations.

The page uses only the Packly logo from the web image. The product photos in
`frontend/public/images/landing/` are not shown: their rights are unverified
(`frontend/src/pages/landing/categoryImages.ts`).

## Deploy (root on the server, one shell)

`sha` is the approved commit, full 40 characters.

```bash
sha=<the approved commit>
ss -ltnH | grep -E ':(80|443) '; docker ps --format '{{.Names}} {{.Ports}}'      # both print nothing
runuser -u packlyadmin -- git -C /home/packlyadmin/packly fetch origin
```

```bash
(
  set -euo pipefail
  umask 022
  install -d -m 0755 /opt/packly /opt/packly/releases; install -d -m 0700 /opt/packly/env /opt/packly/scans
  [ -d /opt/packly/src/.git ] || git init -q /opt/packly/src
  git -C /opt/packly/src fetch -q --upload-pack='runuser -u packlyadmin -- git upload-pack' file:///home/packlyadmin/packly "$sha"
  git -C /opt/packly/src -c advice.detachedHead=false checkout -q --detach "$sha"
  cd /opt/packly/src; test "$(git rev-parse HEAD)" = "$sha"; test -z "$(git status --porcelain)"
  if [ ! -e /opt/packly/releases/$sha ]; then
    tmp=$(mktemp -d /opt/packly/releases/.incoming.XXXXXX)
    git archive "$sha" deploy | tar -x -C "$tmp" --no-same-owner
    chown -R root:root "$tmp"; chmod -R u=rwX,go=rX "$tmp"; mv "$tmp" /opt/packly/releases/$sha
  fi
  docker build -q --file frontend/Dockerfile --tag packly-web:$sha .
  out=/opt/packly/scans/landing-$sha; install -d -m 0755 "$out"
  PACKLY_RELEASE_GATE=1 packly/scripts/scan_images.sh "$out" web=packly-web:$sha > "$out/scan.log"
  echo "WEB IMAGE PASSED THE PRODUCTION GATE"
)
head -2 /opt/packly/scans/landing-$sha/gate.txt
```

Continue only after `WEB IMAGE PASSED THE PRODUCTION GATE`. Set the contacts;
both are shown to everybody. WhatsApp: digits only, with the country code and
without `+` or a leading zero. Leave one empty if it is not used. Send a test
message to each first: the page is useless if nobody reads them.

```bash
whatsapp=
email=
(
  umask 077
  printf '%s\n' PACKLY_SITE_ADDRESS=packlyglobal.com PACKLY_ACME_EMAIL=${email:?an address for the certificate account} \
    PACKLY_CONTACT_EMAIL=$email PACKLY_CONTACT_WHATSAPP=$whatsapp \
    PACKLY_WEB_IMAGE=$(docker image inspect -f '{{.Id}}' packly-web:$sha) > /opt/packly/env/landing.env
)
landing() {
  docker compose -f /opt/packly/releases/$sha/deploy/landing/compose.landing.yml --env-file /opt/packly/env/landing.env "$@"
}
landing config --quiet && landing up -d && sleep 20
landing logs web | grep -E 'certificate obtained|"level":"error"'
```

If the page should show WhatsApp only, still give `email` for the certificate
account, then empty `PACKLY_CONTACT_EMAIL=` in the file and repeat `landing up -d`.

## Check, from another network

```powershell
curl.exe -sI https://packlyglobal.com/
foreach ($path in "/","/login","/register","/v1/me","/healthz") { "$path " + (curl.exe -s -o NUL -w "%{http_code}" "https://packlyglobal.com$path") }
foreach ($port in 80,443,5432,6379,8000) { "$port " + (Test-NetConnection packlyglobal.com -Port $port -InformationLevel Quiet -WarningAction SilentlyContinue) }
```

`/` answers 200 and every other path 404; only 80 and 443 are `True`. Open the
page on a phone and use both contact buttons.

**Take it down:** `landing down`. Do this before starting the application.
