# Recovering a staff owner (Phase 2, Step 2.7, decision O9)

Use this only when the staff organization has **no owner who can sign in**
(for example, the only staff owner lost access to their email address). In
every other case a staff owner promotes someone through the team page
(`/o/{staff organization}/members`); the last-owner rule stops the API from
removing or demoting the last staff owner.

There is no command or HTTP route for this on purpose: it needs database
credentials, which already grant full access, so it adds no new way in. It
must still leave an audit trail, which the SQL below writes in the same
transaction.

## Before you start

- Two people: one runs the SQL, one checks it. Record who and why in your
  incident notes.
- The new owner has registered through the normal sign-in (their email
  address is verified). The procedure refuses anyone else.
- Never paste the user's email address into the audit event or anywhere
  except the `:email` value below.

## Procedure (PostgreSQL, `psql`)

```sql
\set email 'owner.address@example.com'
\set operator 'your-os-user'   -- letters, digits, _ . - only; 64 at most

BEGIN;

-- 1. Lock the staff organization (the application's lock order).
SELECT id AS staff_org FROM organizations WHERE type = 'staff' FOR UPDATE \gset

-- 2. The user must exist and be verified. Stop (ROLLBACK) if this returns no row.
SELECT id AS user_id FROM users
 WHERE lower(email) = lower(:'email') AND email_verified_at IS NOT NULL \gset

-- 3. Make them owner: insert the membership, or raise an existing one.
INSERT INTO memberships (id, user_id, organization_id, role)
VALUES (gen_random_uuid(), :'user_id', :'staff_org', 'owner')
ON CONFLICT (user_id, organization_id) DO UPDATE SET role = 'owner';

-- 4. Audit it, in the same transaction (system actor, no email).
INSERT INTO audit_events
  (id, occurred_at, actor_type, actor_user_id, organization_id, action,
   target_type, target_id, target_user_id, metadata)
VALUES
  (gen_random_uuid(), now(), 'system', NULL, :'staff_org', 'staff.bootstrapped',
   'organization', :'staff_org', :'user_id',
   jsonb_build_object('os_user', :'operator'));

-- 5. Check: exactly the expected owners.
SELECT u.email, m.role FROM memberships m JOIN users u ON u.id = m.user_id
 WHERE m.organization_id = :'staff_org' AND m.role = 'owner';

COMMIT;   -- or ROLLBACK if anything above looked wrong
```

If step 1 or 2 returns no row, `\gset` leaves the variable unset and the
later statements fail: run `ROLLBACK`. If there is no staff organization at
all, use the setup command instead:
`uv run python -m packly.cli.bootstrap_staff --email <address>`.

## Afterwards

- The new owner signs in; `/v1/me` shows `staff.role = "owner"` on their next
  request (staff rights are read from the database on every request).
- The event appears in the staff audit trail (`GET /v1/admin/audit-events`)
  as `staff.bootstrapped` with your `os_user`. That action means "an operator
  set a staff owner outside the API", both for the first setup and for this
  recovery.
