#!/bin/sh
# Runs once, on an empty data volume, as the postgres superuser over the
# container-local socket. Creates the extensions (superuser-only for vector)
# and a NON-superuser application role that owns the database, so the app and
# `alembic upgrade head` never run as superuser.
set -eu
: "${PACKLY_DB_APP_PASSWORD:?}"
psql -v ON_ERROR_STOP=1 --username postgres --dbname packly \
  -v app_pw="$PACKLY_DB_APP_PASSWORD" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE ROLE packly_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';
ALTER DATABASE packly OWNER TO packly_app;
ALTER SCHEMA public OWNER TO packly_app;
REVOKE ALL ON DATABASE packly FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE packly TO packly_app;
SQL
