# Phase 2, Step 2.7: platform staff (design)

| | |
|---|---|
| Status | Implemented under the 2026-12-06 autonomy authorization (Track A); decisions derived from the approved plan are recorded in section 12 |
| Based on | `main` after Step 2.6 |
| Plan references | `docs/phase-2/phase-2-plan.md` Part B 1.1, 1.3, 1.7, 1.8, 1.9, 2.3, 4.1 (platform staff), 4.3 item 6, 4.4 E8, 5 row 2.7; Part C O6, O9; later-decisions table row U8 |

## 1. Purpose and scope

1. **Graded staff permissions** on the existing catalog: reads for every
   staff role, writes for staff `member` and `owner` (plan 4.1). The Step 2.0
   characterization test "any staff role can write the catalog" is inverted
   for `viewer` in the same diff (plan 4.3, fix A).
2. **Admin organization endpoints** (plan 1.3): directory, detail and
   members (detail and members reads are audited, O6), verification.
3. **Audit-event read endpoint** for staff.
4. **Staff team management** through the same member and invitation paths
   on the staff organization, through the staff permission layer (U8).
5. **One-time setup command** `python -m packly.cli.bootstrap_staff --email
   <address>` (plan 1.8) and the documented manual recovery procedure (O9).
6. **Frontend:** a minimal staff workspace (directory, organization detail
   with members, verification switch, recent audit events) and the staff
   team on the existing members and invitations screens.

Out of scope: business effects of verification (Phase 4, plan 1.6), staff
dashboards/GMV (plan 2.3 "later phases"), an HTTP route that creates or
recovers staff (never, plan 1.8 / O9).

## 2. Existing implementation (verified in code)

- `StaffAccess(min_role)` exists (`identity/deps.py`): staff membership read
  from the database; not staff → 403 `forbidden`; role too low → 403.
- Catalog routes use `StaffUser = StaffAccess()` for every operation
  (`catalog/deps.py`): any staff role passes, including `viewer`
  (characterized by `test_characterization_any_staff_role_can_write_catalog`).
- Audit actions `organization.verification_changed {verified}`,
  `staff.bootstrapped {os_user}`, `admin.organization.viewed {}`,
  `admin.organization.members_viewed {}` are already allowed (Step 2.3).
- One staff organization at most: unique partial index on
  `organizations(type) WHERE type = 'staff'` (Step 2.3).
- Member and invitation services refuse the staff organization (404),
  `OrgAccess` refuses it (404): U8 scheduled staff team management for 2.7.
- `IdentityService.verify_organization` exists but is unused and unaudited;
  it is replaced by the audited admin service.
- `/v1/me` returns `staff: {role} | null`.

## 3. Permission matrix (plan 4.1, platform staff)

| Action | Route | staff viewer | staff member | staff owner | non-staff |
|---|---|---|---|---|---|
| Directory | `GET /v1/admin/organizations` | ✓ | ✓ | ✓ | 403 |
| Organization detail (audited) | `GET /v1/admin/organizations/{id}` | ✓ | ✓ | ✓ | 403 |
| Organization members (audited) | `GET /v1/admin/organizations/{id}/members` | ✓ | ✓ | ✓ | 403 |
| Change verification | `PUT /v1/admin/organizations/{id}/verification` | 403 | ✓ | ✓ | 403 |
| Read audit events | `GET /v1/admin/audit-events` | ✓ | ✓ | ✓ | 403 |
| Read catalog | `GET /v1/admin/factories…` | ✓ | ✓ | ✓ | 403 |
| Write catalog | `POST/PATCH /v1/admin/…` | 403 | ✓ | ✓ | 403 |
| See the staff team | `GET /v1/organizations/{staff}/members` | ✓ | ✓ | ✓ | 404 |
| Manage the staff team (role, remove, transfer, invitations) | member and invitation routes on the staff organization | 403 | 403 | ✓ | 404 |
| Leave the staff team | `DELETE …/members/{self}` | ✓ | ✓ | ✓ (not the last owner) | 404 |

Staff rights never apply to tenant routes (a staff owner gets 404 on a
buyer's organization routes), and tenant roles give nothing under `/admin`.
The non-staff answer differs by layer on purpose, as today: `/v1/admin`
answers 403 (the route family is staff-only and public knowledge), the staff
organization's own paths answer 404 like any organization you do not belong
to.

## 4. API contracts

All responses `Cache-Control: no-store`; request schemas `extra="forbid"`.

### 4.1 `GET /v1/admin/organizations?type&verified&after&limit`

Buyer and factory organizations only (the staff organization is not a
tenant), newest first, keyset pagination like the other lists. Each item:
`{id, name, type, verified, address, created_at, member_count}`. Not
audited (O6: the directory is not audited).

### 4.2 `GET /v1/admin/organizations/{id}` and `…/members?after&limit`

Detail `{organization, member_count, owner_count}`; members as the tenant
member list (`MemberRead`: name, email, role, joined). Each successful read
writes exactly one audit event (`admin.organization.viewed` /
`admin.organization.members_viewed`, actor = staff user, organization_id =
the tenant) **in its own transaction, committed before the response is
sent**: a read that cannot be audited fails (500, generic body; 503 if the database is unavailable) and returns nothing.
Unknown id or the staff organization: 404 `not_found`, no event.

### 4.3 `PUT /v1/admin/organizations/{id}/verification` `{verified: bool}`

Staff member and above. Locks the organization row; when the value changes,
updates it and writes `organization.verification_changed {verified}` in the
same transaction; the same value is a no-op (200, no event), like Step 2.4's
updates. Returns the directory item. Unknown id or the staff organization:
404. Per-IP flood limit as the other admin mutations (30/minute, scope
`admin`).

### 4.4 `GET /v1/admin/audit-events?organization_id&after&limit`

Staff viewer and above, newest first, keyset on `(occurred_at, id)`.
Item: `{id, occurred_at, actor_type, actor_user_id, organization_id, action,
target_type, target_id, target_user_id, metadata}` (`request_id` is not
returned: it correlates with logs, an operator concern). Metadata never
contains emails, codes, tokens or IPs (O7, enforced at write). Reading the
audit trail is not itself audited (not in plan 3.1's action list).

### 4.5 Staff team on the member and invitation routes (U8)

`OrgAccess` admits the staff organization for exactly the member and
invitation routes (and `GET /v1/organizations/{staff}` so the existing
screens can load it); `PATCH /v1/organizations/{staff}` stays 404 (the
staff organization is not edited in Phase 2). A staff membership **is** the
membership in the staff organization, so the same rules apply unchanged:
owners manage, at least one owner remains, invitations grant `member` or
`viewer`, the last-owner rule, the organization lock. `/v1/me` adds
`staff.organization_id` (additive) so the frontend can link to the team.

### 4.6 Catalog grading

`StaffReader = StaffAccess(viewer)` on the three reads,
`StaffWriter = StaffAccess(member)` on the three writes. The idempotency
dependency runs after authorization (unchanged order: staff check before
key and body validation, characterized in 2.0).

## 5. Setup command (plan 1.8) and recovery (O9)

`python -m packly.cli.bootstrap_staff --email <address>`, in one transaction:
1. the user exists and is verified (registered through OTP), else exit 2;
2. no staff organization exists (checked, and enforced by the unique index),
   else exit 3 and nothing changes;
3. create the staff organization ("Packly") and the user's `owner`
   membership; write `staff.bootstrapped {os_user}` with `actor_type =
   system`, target the staff organization, `target_user_id` = the user;
4. print only the masked email and the organization id.

The OS user is `getpass.getuser()`, reduced to the audit value rule
(`[A-Za-z0-9_.-]`, ≤ 64) or `unknown`. No HTTP route can create a staff
organization (the schema refuses type `staff`; tests prove it).
**Recovery (O9):** a documented manual SQL procedure for operators with
database credentials (`docs/operations/staff-recovery.md`), which records an
audit event in the same transaction; no command or endpoint.

## 6. Frontend

| Piece | Behaviour |
|---|---|
| Navigation | When `/v1/me` has `staff`: a "فريق Packly" section with "المنشآت" (`/admin/organizations`) and "الفريق" (`/o/{staffOrgId}/members`) |
| `/admin/organizations` | Filters (type, verified), list with name, type, verified badge, member count; "عرض المزيد" |
| `/admin/organizations/:id` | Card (name, type, address, verified, counts), verification button for staff member and above (owner sees it too; a viewer sees only the badge), members table, recent audit events for this organization with Arabic action labels; a note that opening this page is recorded |
| Staff team | Existing members and invitations pages on the staff organization; the sidebar shows "فريق Packly" as the active organization |
| Non-staff opening `/admin/*` | The not-found page (the API answers 403; nothing is shown) |

## 7. Security considerations

- Authority from the database only (`StaffAccess` re-reads the staff
  membership per request; removal or demotion applies on the next request).
- Audited reads commit their event before data is returned (O6).
- The staff organization cannot be created, renamed or deleted over HTTP.
- Staff cannot use tenant routes on tenants; cross-tenant reads only via
  `/v1/admin`, each single-organization read audited.
- The bootstrap command works once and is audited; it needs database
  credentials, which already grant everything (no new access path).

## 8. Tests

| File | Covers |
|---|---|
| `tests/test_admin_organizations.py` | matrix for the five admin routes (staff viewer/member/owner, tenant owner, anonymous); directory filters, pagination, excludes staff org; detail/members write exactly one audit event each and none on 404; an audit write that fails → the request errors (a server answers 500) and returns no data; verification: member/owner only, one event on change, none on no-op; audit-events filter and pagination; staff owner gets 404 on tenant routes |
| `tests/characterization/test_char_catalog.py` | the staff-write characterization inverted: viewer 403 on every write and the database unchanged; member and owner still write |
| `tests/test_staff_team.py` | staff team through member and invitation routes: owner manages, member/viewer 403, non-staff 404, last-owner, invitation to the staff org accepted → `/v1/me.staff` set; `PATCH` staff org 404 |
| `tests/test_bootstrap_staff.py` | works once; refuses unverified/unknown users and a second run (nothing changed); writes one `staff.bootstrapped` event with a safe `os_user`; masked output |
| route inventory | new admin routes classified (`staff_viewer`, `staff_member`), catalog reclassified |
| frontend unit | admin pages, staff navigation, verification switch per role |
| `e2e/staff.spec.ts` | E8: a staff viewer sees the directory but no verify control; a staff member verifies an organization and the audit event appears; staff seeded with a test-only `e2e_server.py seed-staff` (guarded like `seed-membership`; creates the e2e staff organization "Packly e2e" if missing; never grants owner) |

## 9. Acceptance criteria

Plan 4.3 item 6 and E8 pass; the staff-viewer characterization is inverted;
every new route is in the inventory with its class; CI green; PROGRESS
updated with evidence.

## 10. Risks

| Risk | Handling |
|---|---|
| Audited read fails after data is fetched | Event committed before the response; on failure the transaction rolls back and the request errors (500, generic body) with no data |
| Staff owner demotes the last staff owner | Last-owner rule applies unchanged |
| Every staff owner lost | O9 manual procedure (documented, audited) |
| Large audit trail reads | Keyset pagination, indexes `(organization_id, occurred_at DESC)` exist; unfiltered reads use `occurred_at` order (a full index on it is added only if measured necessary) |

## 11. Implementation order

Backend (catalog grading + inversion → admin service and routes → staff
team via `OrgAccess` → bootstrap command → docs), then frontend, then E8.

## 12. Decisions taken under the Track A authorization

| # | Decision | Source |
|---|---|---|
| S1 | Directory excludes the staff organization | plan 1.3 (tenants), 4.1 |
| S2 | Audited reads commit the event before returning; if the event cannot be written, no data is returned (500) | plan 1.9 "never done without being recorded", O6 |
| S3 | Any staff role may list the staff team; only staff owners manage it | plan 4.1 ("manage" is owner-only), 1.3 "same endpoints … owner means staff owner" |
| S4 | `GET /v1/organizations/{staff}` allowed for staff members; `PATCH` stays 404 | U8 reuse of screens; Q7 (no org changes beyond plan) |
| S5 | `/v1/me.staff` gains `organization_id` (additive) | U8 screens need the id |
| S6 | Verification no-op writes no event | Step 2.4 precedent |
| S7 | `request_id` not exposed in the audit read API | O7 minimal exposure |
| S8 | Test-only `seed-staff` for E8 (one staff org per e2e database) | Step 2.5 U1 precedent |

## 13. Notes from implementation

- Regions on the admin page use `aria-label`, not `aria-labelledby`: on the
  Step 2.6 pages, `aria-labelledby` regions made Playwright's Firefox crash
  after an interaction (bisected; see PROGRESS, Step 2.6).
- The staff pages read `/v1/me` from the query cache (`useCachedMe`) that
  `Protected` already filled; they never decide access themselves (the API
  answers 403/404).
- The recovery procedure (O9) was run against a migrated test database in a
  rolled-back transaction: both the new-owner path and the
  `ON CONFLICT … SET role = 'owner'` path work, and the event is written.
