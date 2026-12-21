#!/bin/sh
# Production PostgreSQL: one-time initialisation (deploy/selfhosted/).
#
# The image entrypoint runs this ONCE, on an empty data volume, as
# POSTGRES_USER (the bootstrap superuser) over the container-local socket.
# It never runs again, so a change here does not alter an existing cluster.
#
# Role model. It must match deploy/backup/roles.toml, and
# packly/tests/test_backup_production_roles.py proves the whole cycle:
# init, migrate, backup, restore, verify, migrate again.
#
# * `packly` (LOGIN, no superuser, CREATEDB, CREATEROLE or REPLICATION):
#   the API, the worker, `alembic upgrade head` and the backup connect as it.
#   It OWNS the database. Migrations never SET ROLE, so it owns every table,
#   sequence, type and function Alembic creates. roles.toml maps it to the
#   logical role "owner".
# * The public schema is NOT altered. It stays owned by pg_database_owner
#   (PostgreSQL 15 and later), which gives CREATE to the database owner.
#   A restore creates exactly this (CREATE DATABASE ... OWNER packly_owner),
#   so the schema fingerprint matches. `ALTER SCHEMA public OWNER TO ...`
#   would make every restore fail verification.
# * After a restore, objects are owned by `packly_owner` (NOLOGIN,
#   bootstrap_roles.sql) and `packly` is a member of it (INHERIT). Both
#   names map to "owner", so the application, later migrations and later
#   backups keep working without SET ROLE.
# * vector and pgcrypto are created here: CREATE EXTENSION vector needs a
#   superuser. The migrations' `CREATE EXTENSION IF NOT EXISTS` then finds
#   them and changes nothing.
#
# Passwords are read with psql's \getenv, never placed on a command line.
set -eu
: "${POSTGRES_USER:?}" "${POSTGRES_DB:?}" "${PACKLY_DB_APP_PASSWORD:?}"
psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv app_pw PACKLY_DB_APP_PASSWORD
\getenv db POSTGRES_DB
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE ROLE packly LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'app_pw';
ALTER DATABASE :"db" OWNER TO packly;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO packly;
SQL
