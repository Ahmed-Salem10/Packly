#!/usr/bin/env bash
# Inside the rehearsal container: start PostgreSQL and Redis on 127.0.0.1,
# prepare packly_test at head, run the backup-marked tests. The repository
# is mounted read-only at /repo and copied, so nothing on the host changes.
set -euo pipefail
export PGDATA=/var/lib/postgresql/rehearsal
mkdir -p "$PGDATA" && chown postgres:postgres "$PGDATA"
su postgres -c "initdb -D $PGDATA --locale=en_US.UTF-8 --encoding=UTF8 -A trust >/dev/null"
su postgres -c "pg_ctl -D $PGDATA -o '-c listen_addresses=127.0.0.1' -w start >/dev/null"
redis-server --bind 127.0.0.1 --port 6379 --daemonize yes >/dev/null
psql -U postgres -h 127.0.0.1 -qc "CREATE ROLE packly_test LOGIN SUPERUSER PASSWORD 'packly_test_only'"
psql -U postgres -h 127.0.0.1 -qc "CREATE DATABASE packly_test OWNER packly_test"

# Only what the tests use: the backend and the deployment files (not the
# frontend and its node_modules).
mkdir -p /work
tar -C /repo --exclude=packly/.venv --exclude='*/__pycache__' --exclude=packly/.pytest_cache \
  -cf - packly deploy docs .github | tar -C /work -xf -
cd /work/packly
uv sync --locked --all-groups --quiet
export APP_ENV=test
export TEST_DATABASE_URL=postgresql+asyncpg://packly_test:packly_test_only@127.0.0.1:5432/packly_test
export TEST_REDIS_URL=redis://127.0.0.1:6379/0
export JWT_SECRET_KEY=ci-jwt-secret OTP_SECRET_KEY=ci-otp-secret
export PACKLY_RUN_BACKUP_TESTS=1
uv run --no-sync python scripts/migrate_test_db.py upgrade head >/dev/null
# Tests run as an unprivileged user, like the backup image (UID 10001).
useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app 2>/dev/null || true
chown -R 10001:10001 /work
exec setpriv --reuid=10001 --regid=10001 --clear-groups env HOME=/tmp \
  /opt/venv/bin/python -m pytest -q -p no:cacheprovider -m backup "$@"
