#!/usr/bin/env bash
# Packly competition demo: one Ubuntu 24.04 x86 VM. Run as root, from the
# unpacked source tree (/opt/packly/src), one step at a time:
#
#   bash deploy/demo/demo.sh bootstrap          # Docker, firewall, demo CA + TLS certs
#   bash deploy/demo/demo.sh secrets            # fresh demo secrets -> /opt/packly/secrets/packly.env
#   (edit packly.env: PACKLY_SITE_ADDRESS, PACKLY_ACME_EMAIL, RESEND_*, EMAIL_FROM)
#   bash deploy/demo/demo.sh build              # build api/web/clamav on the VM, pin image IDs
#   bash deploy/demo/demo.sh up                 # datastores, preflight, migrate, start everything
#   bash deploy/demo/demo.sh check              # local health + edge checks
#
# Nothing here weakens production settings: APP_ENV=production, TLS to
# Postgres and Redis (verified against the demo CA), secure cookies, real
# ACME certificate, Resend email, ClamAV fail-closed scanning.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/../.." && pwd)"
ENVF=/opt/packly/secrets/packly.env
OPT=${PACKLY_DEMO_OPT:-/opt/packly}
TLS=$OPT/tls
DC=(docker compose -f "$SRC/deploy/compose.prod.yml" -f "$SRC/deploy/demo/compose.demo.yml" --env-file "$ENVF")

need_root() { [ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }; }

bootstrap() {
  need_root
  if ! command -v docker >/dev/null; then
    apt-get update && apt-get install -y ca-certificates curl openssl ufw
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    # /etc/os-release is provided by Ubuntu (VERSION_CODENAME, e.g. noble).
    # shellcheck source=/dev/null
    echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release; echo "$VERSION_CODENAME") stable" \
      > /etc/apt/sources.list.d/docker.list
    apt-get update && apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  fi
  ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
  certs
  echo "bootstrap OK"
}

certs() {
  # Demo CA (private; only the API/worker trust it) + server certs for the
  # in-network host names "postgres" and "redis".
  install -d -m 0755 "$TLS" "$TLS/ca" "$TLS/postgres" "$TLS/redis"
  if [ ! -f "$TLS/ca/ca.pem" ]; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 365 -subj "/CN=packly-demo-ca" \
      -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
      -addext "subjectKeyIdentifier=hash" -keyout "$TLS/ca/ca.key" -out "$TLS/ca/ca.pem"
    chmod 0400 "$TLS/ca/ca.key"
    for h in postgres redis; do
      openssl req -newkey rsa:2048 -nodes -subj "/CN=$h" -keyout "$TLS/$h/$h.key" -out "$TLS/$h/$h.csr"
      printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature,keyEncipherment\nbasicConstraints=CA:FALSE\n' "$h" > "$TLS/$h/ext.cnf"
      openssl x509 -req -in "$TLS/$h/$h.csr" -CA "$TLS/ca/ca.pem" -CAkey "$TLS/ca/ca.key" \
        -CAcreateserial -days 365 -extfile "$TLS/$h/ext.cnf" -out "$TLS/$h/$h.crt"
      cp "$TLS/ca/ca.pem" "$TLS/$h/ca.pem"
      rm -f "$TLS/$h/$h.csr" "$TLS/$h/ext.cnf"
      chown -R 999:999 "$TLS/$h"; chmod 0600 "$TLS/$h/$h.key"; chmod 0644 "$TLS/$h/$h.crt" "$TLS/$h/ca.pem"
    done
    # CA for the app containers: root-owned 0444 in a 0555 dir (staging-checklist step 2).
    install -d -m 0555 "$OPT/ca"
    install -m 0444 -o root -g root "$TLS/ca/ca.pem" "$OPT/ca/db-ca.pem"
  fi
  echo "certs OK"
}

secrets() {
  need_root
  [ -f "$ENVF" ] && { echo "$ENVF exists; refusing to overwrite" >&2; exit 1; }
  install -d -m 0700 /opt/packly/secrets
  r() { openssl rand -base64 48 | tr -d '/+=\n' | head -c 48; }
  local pgs pga rp
  pgs=$(r); pga=$(r); rp=$(r)
  umask 077
  cat > "$ENVF" <<EOF
# Packly DEMO secrets, generated $(date -u +%FT%TZ) on this VM. Never reuse.
PACKLY_SITE_ADDRESS=CHANGE_ME_demo.example.com
PACKLY_ACME_EMAIL=CHANGE_ME_you@example.com
PACKLY_HSTS_MAX_AGE=300
PACKLY_WEB_IMAGE=
PACKLY_API_IMAGE=
PACKLY_CLAMAV_IMAGE=
PACKLY_DEMO_POSTGRES_IMAGE=
PACKLY_DEMO_REDIS_IMAGE=
PACKLY_DB_CA_FILE=/opt/packly/ca/db-ca.pem
PACKLY_DEMO_PG_SUPERUSER_PASSWORD=$pgs
PACKLY_DEMO_PG_APP_PASSWORD=$pga
PACKLY_DEMO_REDIS_PASSWORD=$rp
DATABASE_URL=postgresql+asyncpg://packly_app:$pga@postgres:5432/packly
REDIS_URL=rediss://:$rp@redis:6379/0
JWT_SECRET_KEY=$(r)
OTP_SECRET_KEY=$(r)
RESEND_API_KEY=CHANGE_ME
EMAIL_FROM=CHANGE_ME_Packly <no-reply@mail.demo.example.com>
RESEND_WEBHOOK_SECRET=CHANGE_ME
EOF
  echo "wrote $ENVF (0600). Now replace every CHANGE_ME value."
}

setvar() { sed -i "s#^$1=.*#$1=$2#" "$ENVF"; }

build() {
  need_root
  cd "$SRC"
  docker build --tag packly-api:demo packly
  docker build --file frontend/Dockerfile --tag packly-web:demo .
  docker build --tag packly-clamav:demo deploy/clamav
  docker build --tag packly-demo-postgres:demo deploy/demo/postgres
  docker build --tag packly-demo-redis:demo deploy/demo/redis
  setvar PACKLY_API_IMAGE "$(docker image inspect -f '{{.Id}}' packly-api:demo)"
  setvar PACKLY_WEB_IMAGE "$(docker image inspect -f '{{.Id}}' packly-web:demo)"
  setvar PACKLY_CLAMAV_IMAGE "$(docker image inspect -f '{{.Id}}' packly-clamav:demo)"
  setvar PACKLY_DEMO_POSTGRES_IMAGE "$(docker image inspect -f '{{.Id}}' packly-demo-postgres:demo)"
  setvar PACKLY_DEMO_REDIS_IMAGE "$(docker image inspect -f '{{.Id}}' packly-demo-redis:demo)"
  grep -E '^PACKLY_(API|WEB|CLAMAV|DEMO_POSTGRES|DEMO_REDIS)_IMAGE=' "$ENVF"
}

up() {
  need_root
  if grep -q CHANGE_ME "$ENVF"; then echo "fill every CHANGE_ME in $ENVF first" >&2; exit 1; fi
  "${DC[@]}" config --quiet
  "${DC[@]}" up -d --wait postgres redis
  echo "--- preflight (production settings validation)"
  "${DC[@]}" run --rm --no-deps api python -c "from packly.core.config import get_settings; get_settings(); print('preflight OK')"
  echo "--- migrate"
  "${DC[@]}" run --rm --no-deps api alembic upgrade head
  "${DC[@]}" up -d
  "${DC[@]}" ps
}

check() {
  local site; site=$(grep '^PACKLY_SITE_ADDRESS=' "$ENVF" | cut -d= -f2)
  "${DC[@]}" ps
  "${DC[@]}" exec -T api python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/readyz', timeout=5).read().decode())"
  curl -fsS "https://$site/healthz"; echo
  curl -sSI "https://$site/" | grep -iE '^(HTTP|strict-transport|content-security|x-content-type|referrer|permissions)'
  for p in /readyz /metrics /docs /openapi.json; do
    printf '%s -> ' "$p"; curl -s -o /dev/null -w '%{http_code}\n' "https://$site$p"
  done
}

"${1:?usage: demo.sh bootstrap|certs|secrets|build|up|check}"
