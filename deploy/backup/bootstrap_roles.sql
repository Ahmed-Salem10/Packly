-- Phase 7.1C-2: create the roles a restored database needs, if absent.
--
--   psql "$ADMIN_URL" --set=owner=packly_owner --set=login=packly \
--        --set=ON_ERROR_STOP=1 --file=deploy/backup/bootstrap_roles.sql
--
-- Run by `python -m packly.cli.restore` with the names from roles.toml, or
-- by hand. Never sets a password: login passwords come from the secret store
-- (`ALTER ROLE ... PASSWORD` by the operator, outside any script or log).
-- Idempotent; changes nothing for roles that already exist.

SELECT format('CREATE ROLE %I NOLOGIN NOINHERIT', :'owner')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'owner')
\gexec

SELECT format('CREATE ROLE %I LOGIN', :'login')
WHERE :'login' <> '' AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'login')
\gexec

-- The login role acts as the owner (SET ROLE / inheritance), as the single
-- migrating role does today.
SELECT format('GRANT %I TO %I', :'owner', :'login')
WHERE :'login' <> '' AND NOT pg_has_role(:'login', :'owner', 'MEMBER')
\gexec

-- The restoring administrator must be able to SET ROLE to the owner
-- (pg_restore --role). PostgreSQL 16 does not give a CREATEROLE creator
-- that right by default; superusers have it already.
SELECT format('GRANT %I TO CURRENT_USER WITH SET TRUE, INHERIT FALSE', :'owner')
WHERE NOT pg_has_role(current_user, :'owner', 'SET')
\gexec
