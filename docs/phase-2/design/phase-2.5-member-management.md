# Phase 2, Step 2.5: member management (design)

Status: **Revision 4, approved 2026-12-06.** All decisions U1–U12 (section
18.1) and the deliberate deadlock-classification test (10.3, 15.1) are
approved.

## Revision history

| Revision | Date | Change |
|---|---|---|
| 1 | 2026-12-06 | First proposal |
| 2 | 2026-12-06 | Transfer to a co-owner, staff conflict analysis, concurrency lifecycle, seeding guards, client-IP analysis, C5 split |
| 3 | 2026-12-06 | One definition per topic. The transfer target list includes co-owners. One error and precedence section (13), based on FastAPI 0.163.1 behaviour observed with a probe. U8 recorded as a scheduling decision for Phase 2.7. Duplicated decision tables, tests and criteria merged. Superseded statements removed. |
| 4 | 2026-12-06 | U8 approved as a scheduling decision (9.2). Corrections from checking the design against the code: the lock-wait proof now allows waiters queued behind each other (15.4); deadlock classification checked in the installed libraries (10.3); flood-limit storage errors and their effect on the event loop (13.4); return types that keep existing service tests valid (8.6); two existing tests that the new routes require changing (15.2); the "not at head" seeding test simplified (15.6); exact transfer summary strings (12.4). No product decision changed. |

- Branch: `feat/phase-2.5-member-management`, created from `origin/main` at
  `c171bcc` (merge of PR #5; tree identical to the Phase 2.4 commit
  `952c756`).
- Sources of truth, in order:
  1. Part C of the approved plan;
  2. Part B;
  3. the "later decisions" table in `docs/phase-2/phase-2-plan.md`;
  4. the Step 2.1 design (its section 11, D1–D27, is the authoritative list of its decisions);
  5. the code on `main`.

**Where each topic is defined (nowhere else):**

| Topic | Section |
|---|---|
| Endpoint contracts | 8 |
| Transfer semantics | 8.4 |
| Permission matrix | 9 |
| Ownership invariant, locking, races | 10 |
| Audit | 11 |
| Frontend | 12 |
| Error codes and precedence | 13 |
| Tests | 15 |
| Acceptance | 17 |
| Decisions and risks | 18 |
| Increments | 19 |

---

## 1. Purpose and scope

Let members of a buyer or factory organization see who belongs to it, and let
owners change roles, remove members and transfer ownership, with members
able to leave. The organization must always keep at least one owner,
including under concurrent requests, and every change must be audited.

Plan, section 5:

> **2.5** | Backend, then frontend | Members: list, role change, remove or
> leave, transfer. Frontend: members table and cards, confirmation dialogs,
> transfer dialog. | 4.3 items 2 and 4 including the concurrency test; E4, E5,
> E6.

## 2. Approved-plan references

| Topic | Where | What it fixes |
|---|---|---|
| Endpoints | Part B 1.3 | `GET …/members` (viewer+), `PATCH …/members/{user_id}` (owner), `DELETE …/members/{user_id}` (owner, or yourself = leave), `POST …/ownership-transfers` (owner). All request schemas reject unknown fields. Staff membership through the same endpoints on the staff organization (U8). |
| Errors | Part B 1.1 | Non-member or target outside the organization 404; role too low 403; last owner 409 `last_owner`; stable `code` in `{code, message, details, request_id}` |
| Revocation (fix E) | Part B 1.2 | Membership re-read on every request; removal → 404 and demotion → 403 on the next request; no session revocation |
| Owners (fix C) | Part B 1.4 | At least one owner always; checked under the organization-row lock; owners are peers; transfer quoted in 8.4 |
| Owner peers | Part C O5 | Transactional, audited, concurrency-tested |
| Explicit transfer choice | Part A Q4 | Whether the previous owner stays owner is an explicit choice |
| Member permissions | Part A Q5 | Members and viewers cannot manage members |
| Staff | Part A Q6; Part B 4.1 | Staff owner manages staff membership |
| `org_id` scoping | Part B 1.7 | Membership functions take a required `org_id`; users only through that organization's memberships |
| Audit | Part B 1.9, 3.1 | Same transaction; metadata per action (section 11) |
| Emails | Part C O11 | Members see co-members' email addresses |
| Matrix and tests | Part B 4.1, 4.3 items 1–4 and 7 | Matrix as data with unchanged-database checks; guessed ids; immediate revocation; owner rules incl. concurrency |
| Browser | Part B 4.4 | E4, E5, E6; E7 extended to `/members` |
| Screen | Part B 2.3, 2.4 | `/o/:orgId/members`, table/cards, ConfirmDialog, role badge, "load more" |
| Terms | Part C O10 | مالك / عضو / مشاهدة فقط; منشأة |
| e2e database | Plan later-decisions row (Step 2.4, Option A) | `prepare` recreates exactly `packly_e2e`; refuses while any other session is connected |
| Deployment | Step 2.1 design 6.8, G.8 | Proxy overwrites `X-Forwarded-For`; `FORWARDED_ALLOW_IPS` lists only the proxy; unverified |
| Characterization | `packly/tests/characterization/README.md` | `MemberRoleUpdate` rejects unknown fields in 2.5; `MemberAdd` in 2.6 |

## 3. Existing implementation findings (verified in code)

### 3.1 Backend

| Item | Location | Finding |
|---|---|---|
| Layer 1 | `identity/deps.py` `authenticated_session` | Bearer token, then live session and user from the database; 401 otherwise |
| Layer 3 | `identity/deps.py` `OrgAccess` | Column read of the caller's membership in `{org_id}`; non-member **or staff organization** → 404 `not_found`; below `min_role` → 403. Its `org_id` parameter is a path parameter of the dependency. No lock. |
| Models | `identity/models.py` | `memberships`: `UNIQUE (user_id, organization_id)`, index on `organization_id`, role CHECK, FKs `ON DELETE CASCADE`. No owner-count constraint. |
| Org lock | `repository.py` `get_organization_for_update` | `SELECT … FOR UPDATE`; used by `update_organization` and the old member functions |
| `change_member_role` | `service.py:316` | Lock, owner re-check, last-owner check; **no audit, no no-op, no 404/403 split** |
| `remove_member` | `service.py:360` | Lock; owner or self; last-owner check; **no audit, leave not distinguished, actor not re-checked when actor = target** |
| `list_members` | `service.py:393` | Unpaginated entities without user data |
| `add_member` | `service.py:283` | Direct add; replaced in 2.6; **unchanged in 2.5** |
| ORM reads | `MembershipRepository.get_membership` | Entities. The test `client` shares one session across requests, so an entity can be stale (10.5). |
| Audit | `core/audit.py`; migration `8c4f2d6e9a71` | Needed actions and keys already allowed in the Python whitelist and the DB CHECK (identical, test-enforced). Values match `^[A-Za-z0-9_.\-]{1,64}$`. `target_type` unconstrained. UPDATE, DELETE and TRUNCATE refused. |
| Errors | `core/errors.py` | `AppError(code, message, status, headers)`; validation errors → 422 `validation_error` |
| Pagination | `core/pagination.py` | `Page[T]`, keyset `(created_at, id)`, 400 `invalid_cursor` |
| IP limiter | `core/ratelimit.py` | slowapi, `key_func=get_remote_address` (= `request.client.host`), moving window on Redis. Used as a decorator on organization creation. |
| Client IP | `Dockerfile`, `core/config.py` | `uvicorn --proxy-headers`. `FORWARDED_ALLOW_IPS` (default `127.0.0.1,::1`) is validated: no wildcards; required in production. |
| Transactions | `core/db.py` | READ COMMITTED; the service owns commit/rollback |
| CSRF | `core/csrf.py` | Only `/v1/auth/*` |
| Inventory and matrix | `test_char_routes.py::ROUTES`; `test_organizations.py` `MATRIX`, `world` | Every route classified; matrix tied to `ROUTES`; actors owner, member, viewer, outsider, staff (staff owner), anonymous |
| e2e script | `scripts/e2e_server.py` | `prepare`, `serve`; `_targets()` runs the test guard first and derives exactly `packly_e2e` |
| e2e test gate | `tests/conftest.py` | `e2e_db` items deselected unless `PACKLY_RUN_E2E_DB_TESTS=1` |
| FastAPI | `fastapi 0.163.1` (installed) | Behaviour observed in 13.1 |
| Session check | `SessionRepository.is_session_live` | Plain SELECT, **no lock**. So the only lock a member mutation takes is the organization row (10.2). |
| Deadlock errors | `sqlalchemy 2.1.9` asyncpg dialect (`_asyncpg_error_translate`), `asyncpg 0.32.0` | `DeadlockDetectedError` falls through to the generic `PostgresError → Error` entry, so it surfaces as `sqlalchemy.exc.DBAPIError`, not `OperationalError` or `InterfaceError`. `is_db_unavailable` returns False unless the connection was invalidated, so the result is **500 `internal_error`, never 503** (10.3). |
| Flood-limit storage | `slowapi` `Limiter.limiter` property; `limits 5.8.0` `RedisStorage` | `limiter.limiter` returns the configured `MovingWindowRateLimiter`. `hit` and `get_window_stats` are **synchronous** redis-py calls on the event loop (as for every slowapi check; `core/ratelimit.py` bounds them with 1 s socket timeouts). `wrap_exceptions` defaults to False, so failures raise `redis.exceptions.RedisError` subclasses (13.4). |
| Existing service tests | `tests/identity/test_service.py` | `test_change_member_role_success` asserts `updated.role == MembershipType.viewer`. `test_remove_member_success` reads the membership afterwards. The signatures `change_member_role(actor, org, target, MemberRoleUpdate)` and `remove_member(actor, org, target)` must stay (8.6). |
| Tests that cover every route | `test_organizations.py::test_matrix_covers_every_actor_and_org_route`; `test_char_routes.py` anonymous and refresh-cookie tests | The first asserts that the `org_*` routes in `ROUTES` equal the 2.4 `MATRIX`, so adding member routes breaks it unless updated (15.2). The other two substitute `{org_id}` but not `{user_id}`. They still pass for the new routes (authentication runs before path validation, 13.1), but substituting `{user_id}` makes them test well-formed paths. |

### 3.2 Frontend

| Item | Finding |
|---|---|
| Routes | `/o/:orgId` → `OrgLayout` → index, `settings`, `*` |
| `OrgLayout` | Loads `GET /v1/organizations/{id}` (`orgKey`); 404 → invalidate `ME_KEY`, render not-found |
| Mutations | Success: `setQueryData(orgKey)` and invalidate `ME_KEY`; 403/404: invalidate both |
| Messages | Arabic by `code`; `conflict` is worded for registration, so new 409s need their own codes |
| UI kit | No ConfirmDialog, table or pagination. Radix Dialog and DropdownMenu installed. |
| Browser tests | Desktop Chromium, Firefox, WebKit; OTP through the outbox |

### 3.3 CI

`.github/workflows/ci.yml` runs on push or PR to `main` or `develop`, and on manual dispatch.

- **`quality-and-tests` job:** ruff, format, mypy; migrate the test database, round trip, drift check; `pytest -q`; step 12, the opt-in `packly_e2e` lifecycle tests.
- **`frontend` job:** types check, typecheck, lint, unit tests, build.
- **`e2e` job:** separate runner and services.

Not verifiable here (no `gh`): whether CI ran on the merge of PR #5, and whether jobs are required status checks (R7).

## 4. Discrepancies and their resolution

| # | Finding | Resolution |
|---|---|---|
| X1 | Plan 1.3, 4.1 and Q6 have staff membership managed through the organization endpoints. Step 2.1 design 5.4 (and the code) make the staff organization unreachable through `OrgAccess`. | U8: scheduling decision (9.2) |
| X2 | Plan 1.4 doesn't address a transfer to oneself. Followed literally, it could leave zero owners. | Always refused, 409 `self_transfer` (8.4) |
| X3 | E4–E6 need a second member; invitations arrive in 2.6 | Test-only seeding (U1, 15.6) |
| X4 | Real concurrency needs real commits; audit rows can't be deleted | Suite runs in `packly_e2e` (U2, 15.7) |
| X5 | Plan 4.3 item 1 lists graded staff actors | Same actor set as 2.4; graded staff in 2.7 |
| X6 | Plan 1.4 cites `service.py:273, :317` | The same lock, now `_require_org_for_update` |
| X7 | Plan 2.4 components not built | Built in 2.5 as needed (12.2) |
| X8 | Plan 4.4 asks for mobile sizes; the Playwright projects are desktop only | The members spec sets a mobile viewport (15.5) |
| X9 | A non-member actor raises `PermissionDeniedError` | `ActorNotMemberError` → 404 (10.4) |
| X10 | Document path differs from the Step 2.1 convention | U12 |
| X11 | `PROGRESS.md` 2.4 says no Phase 2 CI run | Check on GitHub; record in 2.5 |
| X12 | With a decorator, the flood limit is checked after the authentication and membership reads (13.1) | Limit as the first route dependency (U7) |

## 5. In scope and out of scope

**In scope:**

1. The four member endpoints (8).
2. Last-owner invariant and actor re-check under the organization-row lock (10).
3. Audit events (11).
4. Flood limit as the first route dependency (13.1).
5. `MemberRoleUpdate` rejects unknown fields.
6. OpenAPI, generated types, route inventory, matrix.
7. Frontend members page and dialogs (12).
8. Test infrastructure: `seed-membership` (15.6), the concurrency suite and its CI step (15.7).
9. Browser tests (15.5).
10. Docs.

**Out of scope:**

- Invitations and the replacement of `add_member` (2.6).
- **Staff-organization member management (Phase 2.7, U8).** The staff permission layer for member routes isn't designed here.
- Graded staff permissions, admin endpoints and the staff setup script (2.7).
- Organization deletion (Q7).
- Session revocation on removal (rejected by fix E).
- Notifications.
- Job titles (G3).
- A DB-level owner-count constraint (10.6).
- The repository inventory test (2.8).

## 6. Architecture and data flow

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser (members page)
    participant A as FastAPI route
    participant RL as Flood limit (first route dependency)
    participant L1 as authenticated_session
    participant L3 as OrgAccess(min_role)
    participant S as IdentityService
    participant DB as PostgreSQL
    B->>A: PATCH /v1/organizations/{org}/members/{user} {role}
    Note over A: JSON body parsed first (malformed JSON → 422, 13.1)
    A->>RL: client IP → Redis moving window
    RL-->>A: allowed, or 429
    A->>L1: bearer token → live session in DB
    L1-->>A: Principal or 401
    A->>L3: caller's membership in {org} (column read, no lock)
    L3-->>A: OrgContext or 404 / 403
    Note over A: path and body validation → 422 (13.1)
    A->>S: change_member_role(actor, org, target, role)
    S->>DB: SELECT … FROM organizations WHERE id=:org FOR UPDATE
    S->>DB: re-read actor, read target, count owners
    S->>DB: UPDATE memberships …; INSERT audit_events …
    S->>DB: COMMIT
    A-->>B: response (13.2)
    B->>B: invalidate ["organization", org] (+ ["me"])
```

`OrgAccess` is a first filter. **The service's re-check under the lock is the authority.** Reads take no lock: a read already past `OrgAccess` when a removal commits may complete, and the next request gets 404 (Step 2.1 design).

## 7. Database and migration design

**No migration.**

- **Roles:** the CHECK constraint already restricts them.
- **Audit:** the actions and keys are already allowed (section 11).
- **Indexes:** listing and owner counts use `ix_memberships_organization_id`; a composite index isn't justified at Phase 2 sizes.
- **Uniqueness:** `UNIQUE (user_id, organization_id)` prevents duplicates.

Existing data is compatible: every organization created through production code has an owner.

New `MembershipRepository` functions (required `org_id`, column reads and Core writes only):

| Function | Query | Notes |
|---|---|---|
| `list_members_page(org_id, *, after, limit)` | `memberships JOIN users` where `organization_id = :org`, keyset `(created_at, id)` ascending, `LIMIT :limit+1` | `membership.id, created_at, role, users.id, users.name, users.email`; no phone |
| `membership_row(org_id, user_id)` | `id, user_id, role, created_at` | Locked paths |
| `set_role(org_id, user_id, role)` | `UPDATE … RETURNING id`, `synchronize_session=False` | Exactly 1 row |
| `delete_member(org_id, user_id)` | `DELETE … RETURNING id` | Exactly 1 row |
| `count_owners(org_id)` | existing | Only under the lock |

The existing entity functions stay for `add_member` and its tests until 2.6.

## 8. API contracts

All routes are under `/v1/organizations/{org_id}`. They have these properties in common:

- Bearer token required.
- `org_id` and `user_id` are UUID path parameters.
- Bodies use `extra="forbid"`.
- Responses carry `Cache-Control: no-store`.
- Tag `Organizations`.
- Every error status and code a route can return is declared in `responses=`.

**Error codes, their conditions and their precedence are defined only in section 13.** The lists below name the codes each route can return.

### 8.1 `GET /v1/organizations/{org_id}/members`

- **Dependencies:** `OrgAccess(viewer)`. No flood limit (reads).
- **Query:** `after` (cursor), `limit` 1–100, default 50.
- **200:** `Page[MemberRead]`, oldest membership first:
  ```json
  {
    "items": [
      {
        "user": {"id": "uuid", "name": "string", "email": "string"},
        "role": "owner | member | viewer",
        "joined_at": "2026-12-06T10:00:00Z"
      }
    ],
    "next_cursor": "string | null"
  }
  ```
- **Codes:** `unauthorized`, `not_found`, `invalid_cursor`, `validation_error`, `service_unavailable`.
- **Audit:** none.

### 8.2 `PATCH /v1/organizations/{org_id}/members/{user_id}`

- **Dependencies, in order:** flood limit; `OrgAccess(owner)`.
- **Body:** `MemberRoleUpdate {role}`.
- **200:** `MemberRead`.
- **Service steps, under the lock:**
  1. re-check the actor;
  2. look up the target;
  3. same role → no-op (U5);
  4. last-owner check;
  5. update;
  6. audit `membership.role_changed`;
  7. commit.
- **Codes:** `rate_limited`, `service_unavailable`, `unauthorized`, `not_found`, `forbidden`, `validation_error`, `member_not_found`, `last_owner`.

### 8.3 `DELETE /v1/organizations/{org_id}/members/{user_id}`

- **Dependencies, in order:** flood limit; `OrgAccess(viewer)`.
- **204.**
- **Service steps, under the lock:**
  1. re-check the actor;
  2. if target ≠ actor, the actor must be an owner (checked **before** the target lookup);
  3. look up the target;
  4. last-owner check;
  5. delete;
  6. audit `membership.left` (actor = target) or `membership.removed`;
  7. commit.
- Sessions aren't revoked.
- **Codes:** `rate_limited`, `service_unavailable`, `unauthorized`, `not_found`, `forbidden`, `validation_error`, `member_not_found`, `last_owner`.

### 8.4 `POST /v1/organizations/{org_id}/ownership-transfers` (authoritative transfer semantics)

**Plan text (Part B 1.4, verbatim):**

> Transfer: `POST …/ownership-transfers {target_user_id, previous_owner:
> "keep_owner" | "member" | "viewer"}`, all in one transaction: 1. lock the
> organization; 2. check the caller is an owner and the target is a member
> (otherwise 404); 3. promote the target to owner; 4. then apply
> `previous_owner` to the caller. Because the promotion comes first, the
> last-owner rule always holds; `keep_owner` simply makes a co-owner. A target
> that is already owner with `keep_owner` returns 409 (`already_owner`). One
> audit event is written.

**Transfer outcomes (the only definition):**

| Target | `previous_owner` | Result | Basis |
|---|---|---|---|
| Member or viewer of the organization | `keep_owner` | 200: target becomes owner; caller stays owner | Plan steps 3–4 |
| Member or viewer of the organization | `member` / `viewer` | 200: target becomes owner; caller takes the chosen role | Plan steps 3–4 |
| Existing co-owner | `keep_owner` | **409 `already_owner`** | Plan, explicit |
| Existing co-owner | `member` / `viewer` | **200: the caller steps down**; target stays owner (nothing written for the target) | Plan steps 2–4: the target is a member, step 3 is a no-op, and the plan defines 409 only for `keep_owner` |
| The caller | any | **409 `self_transfer`** | Followed literally, the steps would leave zero owners for a sole owner, contradicting "the last-owner rule always holds" (X2) |
| Not a member of this organization, or unknown id | any | 404 `member_not_found` | Plan step 2 |

**Dependencies, in order:** flood limit; `OrgAccess(owner)`.

**Body:** `OwnershipTransferCreate {target_user_id: UUID, previous_owner: "keep_owner" | "member" | "viewer"}`. Both fields are required (Q4) and unknown fields are forbidden.

**200 (U4):** `OwnershipTransferResult {target: MemberRead, previous_owner: MemberRead}`. These are both memberships after the transfer; `target.role` is always `owner`.

**Transaction, in this order:**
1. `SELECT … FROM organizations WHERE id = :org FOR UPDATE`; missing → `not_found`.
2. Read the caller's membership: absent → `not_found`; role ≠ owner → `forbidden`.
3. `target_user_id == caller` → `self_transfer`. No further reads.
4. Read the target's membership in this organization: absent → `member_not_found`.
5. Target role = owner and `previous_owner = keep_owner` → `already_owner`.
6. If the target isn't owner: `set_role(target, owner)`.
7. If `previous_owner ≠ keep_owner`: `set_role(caller, previous_owner)`.
8. Defensive check: `count_owners ≥ 1`. Unreachable by construction; a failure rolls back.
9. Audit `ownership.transferred`. Exactly one event; no `role_changed` events.
10. Commit.

Any failure rolls back everything.

**Codes:** `rate_limited`, `service_unavailable`, `unauthorized`, `not_found`, `forbidden`, `validation_error`, `self_transfer`, `member_not_found`, `already_owner`.

### 8.5 Schemas (in `identity/schemas.py`)

- `MemberUser {id, name, email}`
- `MemberRead {user: MemberUser, role: MembershipType, joined_at: datetime}`
- `MemberRoleUpdate {role}` with `extra="forbid"` (changed)
- `PreviousOwner = Literal["keep_owner", "member", "viewer"]`
- `OwnershipTransferCreate {target_user_id: UUID, previous_owner: PreviousOwner}` with `extra="forbid"`
- `OwnershipTransferResult {target: MemberRead, previous_owner: MemberRead}`

`MembershipRead` and `MemberAdd` are unchanged.

### 8.6 Service interface (`IdentityService`)

| Method | Signature | Returns |
|---|---|---|
| `list_members_page` | `(org_id, *, after, limit)`. Called only after `OrgAccess(viewer)`. | `list[MemberPageEntry]` (`id`, `created_at` of the membership for the cursor, and `member: MemberRead`), length ≤ `limit + 1`. Corrected during implementation: `MemberRead` alone has no membership id for the keyset cursor. |
| `change_member_role` | `(actor_id, org_id, target_user_id, data: MemberRoleUpdate)` (**unchanged**) | `MemberRead`. It has `.role`, so `test_change_member_role_success` stays valid. |
| `remove_member` | `(actor_id, org_id, target_user_id)` (**unchanged**) | `None` |
| `transfer_ownership` | `(actor_id, org_id, data: OwnershipTransferCreate)` | `OwnershipTransferResult` |

`MemberRead` is built from the column rows of 7 joined to `users` inside the same transaction, after the writes and before the commit.

The old `list_members(actor_id, org_id)` and the entity functions stay unchanged for `add_member` and existing tests until 2.6.

## 9. Permission matrix

### 9.1 Tenant organizations (organization A)

"Staff" is a staff-organization owner who isn't in A. "Outsider" owns organization B. Requests are well-formed. Malformed requests are covered in 13.1.

| Operation | Anon | Outsider | Staff | Viewer | Member | Owner |
|---|---|---|---|---|---|---|
| `GET …/members` | 401 | 404 | 404 | 200 | 200 | 200 |
| `PATCH …/members/{other}` | 401 | 404 | 404 | 403 | 403 | 200, 404 `member_not_found`, or 409 `last_owner` |
| `PATCH …/members/{self}` | 401 | 404 | 404 | 403 | 403 | 200, or 409 `last_owner` if sole owner |
| `DELETE …/members/{other}` | 401 | 404 | 404 | 403 | 403 | 204, 404 `member_not_found`, or 409 `last_owner` |
| `DELETE …/members/{self}` (leave) | 401 | 404 | 404 | 204 | 204 | 204, or 409 `last_owner` if sole owner |
| `POST …/ownership-transfers` | 401 | 404 | 404 | 403 | 403 | per the 8.4 outcome table |

Special cases:

- **Unknown `org_id`:** identical to the non-member case.
- **Under A's path, a B member or an unknown `user_id`:** identical `member_not_found`. B is unchanged.
- **Member or viewer, DELETE on another (even unknown) valid UUID:** 403.
- **Forged token claims:** ignored.
- **Removed user's token:** 404 on the next A request; still works for `/me` and other organizations.
- **Demoted owner:** 403 on the next owner-only request.
- **Logged-out session:** 401.

### 9.2 Staff organization (U8, scheduling decision)

**In Phase 2.5:** the staff organization's id gets 404 `not_found` on all four member routes for every caller, as on the Step 2.4 organization routes. 2.5 adds no staff behaviour.

**Decision (approved 2026-12-06 as a scheduling decision):** staff member management will use **the same member paths, authorized through the staff permission layer (layer 2, `StaffAccess`) instead of `OrgAccess`, in Phase 2.7.**

- This satisfies plan 1.3 ("the same organization endpoints") and 4.1 ("staff organization endpoints", staff owner only).
- It keeps Step 2.1 design 5.4 ("never reachable through [`OrgAccess`]") unchanged.

Consequences for 2.5:
- Staff-organization authorization is not modified.
- No staff member-management backend or UI is built.
- The staff layer for these routes is not designed in this document.
- The Phase 2.7 scope in the plan is unchanged.

**Why it needed approval:** no approved decision assigned this to a step. The 2.5 row of the plan's step table doesn't mention staff, the 2.7 row doesn't list staff membership management, and the plan's later-decisions table didn't mention it.

**Plan entries to update** (in Step 2.5.8):

1. The **"Later decisions that supersede parts of this plan"** table at the top of `docs/phase-2/phase-2-plan.md`: a new row for the Part B 1.3 sentence "Staff membership is managed through the same organization endpoints on the staff organization; there, 'owner' means staff owner." Now: "Implemented in Step 2.7 on the same member paths, authorized through layer 2 (`StaffAccess`). In Steps 2.5–2.6 the staff organization answers 404 on member routes."
2. The **Part B section 5 row 2.7** is verbatim historical text and isn't edited (the table above is the authoritative change list). The row in (1) names Step 2.7 explicitly.

## 10. Ownership invariant and concurrency

### 10.1 Invariants

- **I1.** For every organization, at the commit of any transaction from these endpoints, there is at least one owner.
- **I2.** A change commits only if, when applied, its actor is a member with the required role.

### 10.2 Mechanism (existing; no new database object)

Every member mutation, like `update_organization`, is one transaction.

The request's session has already run the layer-1 and layer-3 reads in that transaction (autobegin). Those are plain SELECTs that take no row locks (3.1). **The first statement the service method issues** is the organization lock, through the existing `_require_org_for_update`:

1. **First**, `SELECT … FROM organizations WHERE id = :org FOR UPDATE`. This is the only explicit lock.
2. **Then**, column reads of the actor and target. Under READ COMMITTED, statements after the wait see everything committed before the lock was granted.
3. **Then**, `count_owners`, if needed.
4. **Then**, writes (implicit row locks) and the audit INSERT.
5. `COMMIT`.

Mutations of one organization are serialized; different organizations don't contend.

### 10.3 Deadlocks, retries, waiting

- **One explicit lock, taken first.** Each of these transactions takes the organization lock before any other row lock; later row locks are only on that organization's memberships.
- **Other writers of `memberships`** hold no organization lock while waiting for a membership row:
  - `create_organization`: a new organization;
  - `add_member`: no HTTP route;
  - FK cascades: no HTTP route;
  - `seed-membership`: takes the organization lock first (15.6).
- **Referencing inserts** take `FOR KEY SHARE` and wait behind `FOR UPDATE` without a cycle.
- **2.6 requirement:** invitation acceptance takes the organization lock first.
- **Retries:** none. A deadlock or serialization error rolls back with no change and no audit.
- **Deadlock classification (verified in the installed libraries, 3.1):** asyncpg's `DeadlockDetectedError` (`40P01`) reaches the router as `sqlalchemy.exc.DBAPIError`. `is_db_unavailable` returns False for it, so the response is **500 `internal_error`** (logged with `request_id`): never 503 and never retried.
  - A test in 15.1 pins this with a real `40P01`.
  - Because that test commits nothing and only takes row locks inside transactions it rolls back, it runs in the ordinary suite against `packly_test`.
  - **Approved scope:** this deliberate, isolated deadlock is the only one allowed. Any other deadlock in a member-management test is a stop condition, to be investigated.
- **Waiting:** no `lock_timeout` (R4).

### 10.4 Exceptions (service → response)

| Exception | Raised when | Code (section 13) |
|---|---|---|
| `ActorNotMemberError` (subclass of `PermissionDeniedError`, so the lasting test `test_owner_of_a_cannot_manage_or_list_members_of_b` stays valid) | Actor missing under the lock | `not_found` |
| `PermissionDeniedError` | Actor lacks the role | `forbidden` |
| `SelfTransferError` | Transfer target = caller | `self_transfer` |
| `MembershipNotFoundError` (existing type, kept for the IDOR test) | Target not in the organization | `member_not_found` |
| `AlreadyOwnerError` | `keep_owner` to a co-owner | `already_owner` |
| `LastOwnerError` | The change would leave no owner | `last_owner` |

### 10.5 ORM identity map

The locked paths use column reads and Core writes with `RETURNING`, never entities, so an entity cached earlier in the same session can't hide a change.

### 10.6 Alternatives considered

| Alternative | Why not in 2.5 |
|---|---|
| Deferred owner-count constraint trigger | New mechanism and migration; the plan specifies the row lock (R2) |
| `SERIALIZABLE` with retry | Global change plus retry machinery |
| Advisory locks | Duplicate the row lock |
| `FOR NO KEY UPDATE` | Changes the 2.4 lock without benefit |

### 10.7 Race scenarios (the only definition; tested in 15.4)

"Either order" means PostgreSQL may grant the lock to either waiter. Both serial orders are valid and the tests accept exactly those outcomes.

| # | Initial state | Concurrent operations | Valid outcomes | Final owners; audit events |
|---|---|---|---|---|
| C1 | owners A, B | A: PATCH B→member; B: PATCH A→member | {200, 403} | one of {A}, {B}; 1 |
| C1b | owners A, B | A: PATCH A→member; B: PATCH B→member | {200, 409 `last_owner`} | one of {A}, {B}; 1 |
| C2 | owners A, B | A: DELETE B; B: DELETE A | {204, 404 `not_found`} | one of {A}, {B}; 1 |
| C3 | owners A, B | A: DELETE A (leave); B: PATCH A→member | Leave first: {204, 404 `member_not_found`}. PATCH first: {200, 204} | {B}; 1 or 2 respectively |
| C4 | owners A, B; member C | A: transfer→C `member`; B: DELETE C | Removal first: {404 `member_not_found`, 204}, owners {A, B}. Transfer first: {200, 204}, owners {B}. | as stated; 1 or 2 |
| C5a | **sole owner A**; members C, D | A: transfer→C `member`; A: transfer→D `member` | **{200, 403}**: after the first, A is a member | {C} or {D}; 1 |
| C5b (control) | sole owner A; members C, D | A: transfer→C `keep_owner`; A: transfer→D `keep_owner` | **{200, 200}**: A stays owner, so the second is valid | {A, C, D}; 2 |
| C5c | sole owner A; members C, D | A: transfer→C `keep_owner`; A: transfer→D `member` | keep first: {200, 200}, owners {C, D}. member first: {200, 403}, owners {D}. | as stated; 2 or 1 |
| C6 | sole owner A; member M | A: leave; A: leave | {409, 409} | {A}; 0 |
| C7 | owner A; member M | M: leave; A: DELETE M | Leave first: {204, 404 `member_not_found`}. DELETE first: {204, 404 `not_found`}. | {A}; 1 |
| C8 | owners A, B | A: transfer→B `member`; B: transfer→A `member` | {200, 200}: the first is a step-down to a co-owner; the second actor is still owner and its target is now a member | {A} or {B}; 2 |

C5a, C5b and C5c distinguish a real authorization failure (C5a's 403, because the actor is no longer owner) from a valid second transfer (C5b: the actor stays owner). Any outcome, owner set or event count outside the row fails the test.

## 11. Audit events (the only definition)

Checked against `core/audit.py::ALLOWED_METADATA` and migration `8c4f2d6e9a71::AUDIT_METADATA` (identical, test-enforced). No new action or key.

Common to all events:

- **Written with** `audit.record` in the same transaction, before commit.
- **Actor:** `actor_type="user"`, `actor_user_id = caller`.
- **Organization:** `organization_id = org`.
- **Target:** `target_type="user"`, `target_id = target_user_id = target's user id` (U11).
- **Request:** `request_id` from the context.

| Action | When | Metadata (exactly) |
|---|---|---|
| `membership.role_changed` | PATCH with an actual change | `{from_role, to_role}` |
| `membership.removed` | DELETE, actor ≠ target | `{role}` (the role at removal) |
| `membership.left` | DELETE, actor = target | `{role}` |
| `ownership.transferred` | Transfer, 200 (all 200 rows of the 8.4 table) | `{previous_owner_role}`: `owner` for `keep_owner`, else `member` / `viewer`. `target_user_id` = the owner after the transfer. |

- **Never logged:** email addresses, names, phones, tokens, OTPs, IPs, user agents, free text.
- **Not audited:** reads, no-ops and refusals. Refusals go to structured logs (`membership.denied` with `reason`, `org_id`, `request_id`).
- **Limitation (R9):** a step-down transfer's event can't record that the target was already an owner. Only one key is allowed, and adding one needs a migration.

## 12. Frontend (the only definition)

### 12.1 Routing, navigation, data

- **Route:** `o/:orgId/members` → `MembersPage` in `OrgLayout`.
- **Nav:** "الأعضاء" with `UsersIcon`.
- **`features/members/queries.ts`:**
  - `membersKey(orgId) = ["organization", orgId, "members"]`, under `orgKey`;
  - infinite query, 50 per page, "عرض المزيد";
  - mutations for role change, removal, leave and transfer.
- **`api.members`:** typed from the regenerated schema.

### 12.2 Components

- **`ConfirmDialog`:** on Radix Dialog.
  - Confirm shows a loading state.
  - Escape, click-outside and both buttons are disabled while pending.
  - Focus starts on cancel for destructive actions and returns to the trigger.
  - Errors appear inside the dialog with `role="alert"`.
- **`RoleBadge`.**
- **Row action menu:** Radix DropdownMenu, `aria-label="إجراءات {name}"`.
- **Responsive list:** a semantic table at `md` and up, cards below.
- **Success messages:** a `Notice` with `role="status"`.

### 12.3 Members page

- **Header:** title and member count; "مغادرة المنشأة" for everyone; "نقل الملكية" for owners.
- **Columns:**

  | Column | Content |
  |---|---|
  | Name | Initials avatar, name, "(أنت)" on the caller's row |
  | Email | `<bdi dir="ltr">` |
  | Role | Badge |
  | Joined | Western digits |
  | Actions | Owners only |
- **Owner row actions:**
  - "تغيير الدور" ("تغيير دوري" on their own row);
  - "نقل الملكية إليه" on **every other row, co-owners included**;
  - "إزالة من المنشأة" on every other row.
- **Members and viewers:** no actions column.
- **Visibility** comes from `OrganizationDetail.role`; **the backend enforces everything.**
- **Sole owner leaving:**
  - The dialog explains "أنت المالك الوحيد. انقل الملكية أو عيّن مالكاً آخر أولاً." and disables confirm.
  - The server's 409 remains the authority.
- **States:** skeleton (`aria-busy`); error with retry; defensive empty state; load more.

### 12.4 Flows

**Role change:**
- Three `RadioCard`s, the current role preselected; save is disabled until changed.
- Success: invalidate `orgKey` (and `ME_KEY` if self); show a status notice.

**Removal:**
- Danger ConfirmDialog, then invalidate `orgKey`.

**Leave:**
- ConfirmDialog.
- On 204:
  - `removeQueries(orgKey)`;
  - invalidate `ME_KEY`;
  - forget the remembered organization if it matches;
  - navigate to `/`.

**Transfer** (follows 8.4 exactly):
1. **Target and role:**
   - **Target list:** every organization member except the caller, co-owners included (from the loaded pages, with "عرض المزيد"). The caller is never listed.
   - **Role afterwards:** three required `RadioCard`s with nothing preselected: "أبقى مالكاً" (`keep_owner`), "عضو", "مشاهدة فقط".
   - **If the selected target is an owner,** only "أبقى مالكاً" is disabled, with the hint "هذا العضو مالك بالفعل. اختر دورك الجديد إن أردت التنحي". "عضو" and "مشاهدة فقط" stay enabled.
   - Changing the target to a non-owner re-enables "أبقى مالكاً".
2. **Summary:**
   - Non-owner target, `keep_owner`: "سيصبح {name} مالكاً، وستبقى مالكاً."
   - Non-owner target, `member` / `viewer`: "سيصبح {name} مالكاً، وسيصبح دورك: {role}."
   - Co-owner target (`member` / `viewer` only): "سيبقى {name} مالكاً، وسيصبح دورك: {role}."
   - `{role}` is the role label from `labels.ts` (عضو / مشاهدة فقط).
   - Confirm "تأكيد النقل".
3. **Success:** invalidate `orgKey` and `ME_KEY`.

**Responses**, mapped by `code` (13.2), never server text:

| Response | Behaviour |
|---|---|
| 403 | Invalidate `ME_KEY` and `orgKey`; controls follow the refetched role |
| 404 `not_found` | Invalidate both; `OrgLayout` renders not-found |
| 404 `member_not_found` | Invalidate `membersKey`; message in the dialog |
| 409 | Message in the dialog; invalidate `membersKey` |
| 429 | Existing message with `Retry-After` |
| 401 | Session layer (refresh, then the expired dialog); no automatic mutation retry |
| Network or 5xx | Existing messages |
| 422 | Generic "راجع البيانات المدخلة." Unexpected, because the UI sends only valid bodies. |

### 12.5 Accessibility and RTL

- Logical CSS only.
- `bdi` for emails.
- Labelled icon buttons.
- Labelled and described dialogs, focus trapped and returned.
- Polite status messages, assertive errors.
- 44 px mobile targets.
- axe clean at serious and critical.

## 13. Error semantics and precedence (the only definition)

### 13.1 Observed request-processing order

**Source:** the installed `fastapi 0.163.1` (`fastapi/routing.py`, `fastapi/dependencies/utils.py`), confirmed on 2026-12-06 by a throwaway probe outside the repository. The probe was a minimal app with the planned structure: a route-level limit dependency, then a `get_db` generator, `authenticated_session`, `OrgAccess(min_role)` with its own `org_id` path parameter, the endpoint's `user_id` path parameter and an `extra="forbid"` body. It used no database, and recorded which stages ran.

| Stage | What happens | If it fails |
|---|---|---|
| S0 | Middleware: request id, access log, CSRF (only `/v1/auth`) | — (no database) |
| S1 | The JSON body is parsed **before any dependency** | Malformed JSON → **422**; no dependency runs, **the flood limit isn't consumed** |
| S2 | Route-level dependencies run first: the flood limit | **429**; nothing else ran |
| S3 | `authenticated_session` (opens the DB session, reads session and user) | **401**; processing stops |
| S4 | `OrgAccess`. If its `org_id` is malformed, it **is skipped** (error recorded) and solving continues. Otherwise it reads the membership. | 404 or 403 raised; processing stops |
| S5 | Endpoint path parameters (`user_id`) and the body schema are validated **after** dependencies; all recorded errors are reported together | **422** |
| S6 | Service under the organization lock (8.2–8.4) | per 13.2 |

**Probe results** (status, then stages that ran):

| Request | Result |
|---|---|
| PATCH, malformed JSON, outsider | 422; nothing |
| PATCH, unknown body field, outsider | 404; limit, auth, OrgAccess |
| PATCH, unknown body field, member | 403; same stages |
| PATCH, unknown body field, owner | 422; same stages |
| PATCH, malformed `org_id`, outsider | 422; limit, auth (OrgAccess skipped) |
| PATCH, malformed `org_id`, anonymous | 401; limit, auth |
| PATCH, malformed `user_id`, outsider | 404 |
| PATCH, malformed `user_id`, owner | 422 |
| PATCH, missing body, outsider | 404 |
| DELETE, malformed `user_id`, outsider | 404 |
| DELETE, malformed `user_id`, member | 422 |
| Any of the above except malformed JSON, with the limit refusing | 429; only the limit ran |

**Consequences:**

- A non-member's well-formed but invalid body gets **404**, so validation reveals nothing about the organization.
- A malformed `org_id` gets **422** for any authenticated caller. That depends only on the input, so it reveals nothing.
- A member's DELETE with a malformed `user_id` gets 422 before the service's owner-or-self check (input-only, reveals nothing).
- **Database access:**
  - Only three request kinds are claimed to reach **no database**: malformed JSON (S1), a rate-limited request (S2) and a limit-store failure (S2).
  - Each claim must be proven in the project by tests P1, P2 and P3 (15.3).
  - Every other request reads the database at S3.

### 13.2 Codes (authoritative)

| Code | Status | Condition | Stage | Routes |
|---|---|---|---|---|
| `validation_error` | 422 | Malformed JSON | S1 | PATCH, transfer |
| `rate_limited` | 429 (+ `Retry-After`) | Flood limit refused (13.4) | S2 | PATCH, DELETE, transfer |
| `service_unavailable` | 503 | Limit store unreachable (S2) or database unreachable (S3–S6) | S2–S6 | all |
| `unauthorized` | 401 | No or invalid token, revoked session | S3 | all |
| `not_found` | 404 | Unknown organization, not a member, staff organization (9.2), or the actor removed concurrently (S6) | S4, S6 | all |
| `forbidden` | 403 | Role below the route's minimum (S4); actor demoted concurrently, or a non-owner deleting someone else (S6) | S4, S6 | PATCH, DELETE, transfer |
| `validation_error` | 422 | Malformed `org_id` or `user_id`, unknown or missing body fields, bad enum, `limit` out of range | S5 | all |
| `invalid_cursor` | 400 | Bad cursor | S5 / handler | GET |
| `self_transfer` | 409 | Transfer target = caller | S6 | transfer |
| `member_not_found` | 404 | Target not a member of this organization (unknown id, other organization, removed concurrently) | S6 | PATCH, DELETE, transfer |
| `already_owner` | 409 | Transfer to an existing co-owner with `keep_owner` | S6 | transfer |
| `last_owner` | 409 | Demote, remove or leave would leave no owner | S6 | PATCH, DELETE |

New codes in 2.5: `member_not_found`, `self_transfer`, `already_owner`, `last_owner` (U9). Their Arabic messages:

| Code | Message |
|---|---|
| `last_owner` | "يجب أن يبقى للمنشأة مالك واحد على الأقل. عيّن مالكاً آخر أولاً." |
| `already_owner` | "هذا العضو مالك بالفعل." |
| `member_not_found` | "لم يعد هذا الشخص عضواً في المنشأة." |
| `self_transfer` | "لا يمكنك نقل الملكية إلى نفسك." (defensive; the UI never lists the caller) |

### 13.3 Precedence

Malformed JSON 422 (S1) → `rate_limited` / limit-store 503 (S2) → `unauthorized` (S3) → `not_found` / `forbidden` from `OrgAccess` (S4) → `validation_error` (S5) → in the service, in order:
- PATCH: `not_found`, `forbidden`, `member_not_found`, `last_owner`.
- DELETE: `not_found`, `forbidden` (non-owner deleting someone else), `member_not_found`, `last_owner`.
- Transfer: `not_found`, `forbidden`, `self_transfer`, `member_not_found`, `already_owner`.

Tests P1–P14 (15.3) assert exactly this table.

### 13.4 Flood limit and trusted client IP

**Client IP (verified in `slowapi 0.1.10`, `uvicorn 0.54.0`):**
- slowapi keys on `request.client.host`.
- uvicorn's proxy-headers middleware (`--proxy-headers` in the Dockerfile; on by default in `uvicorn.run`) replaces the client only when the TCP peer is in `FORWARDED_ALLOW_IPS`. It then takes the right-most `X-Forwarded-For` address that isn't trusted; if all are trusted, it falls back to the left-most.
- Settings reject wildcards and non-IP entries and require the variable in production.

| Situation | Spoofable? |
|---|---|
| Direct client (not a trusted peer) | No: headers are ignored |
| Behind a trusted proxy that appends or overwrites the header | No: prepended values are skipped |
| Trusted list includes ranges where clients live | **Yes**: the left-most fallback |
| Unset variable (non-production) with a local process in front | **Yes**, for requests through it |
| Shared NAT | Not spoofing; users share one bucket |

**Conclusion:** the limit is flood control only, never an authorization or abuse guarantee. Its production effectiveness depends on the unverified deployment assumptions (Step 2.1 design 6.8, G.8; R8). Member management's security doesn't depend on it.

**Mechanism (U7):**
- A route-level dependency `ip_flood_limit("30/minute", scope="members")` on PATCH, DELETE and transfer. It is the first route dependency (S2), so a refused request runs nothing else (observed, 13.1).
- It uses slowapi's storage through its public `limiter.limiter` property (`hit(RateLimitItemPerMinute(30), "members", client_ip)`) and respects `limiter.enabled`, which stays off in the `client` fixture and the e2e backend.
- Refusal: 429 `rate_limited` in the standard error body `{code, message, details, request_id}` (13.2), with `Retry-After` from `get_window_stats`. (Correction made during implementation: the existing slowapi decorator handler answers `{"error": …}` without a `code`, so this dependency uses `AppError`, like the per-user limit on organization creation. This is the format 13.2 already specified.)
- **Store failure:** `limits 5.8.0` raises `redis.exceptions.RedisError` subclasses (`wrap_exceptions` is off, 3.1). The dependency catches `RedisError` (only that) and raises 503 `service_unavailable`. The calls are synchronous, as for every existing slowapi check, and bounded by the 1 s socket timeouts in `core/ratelimit.py`.
- The 30 per minute is one budget shared by the three routes.
- There is no per-user limit: the plan sets none for these owner-gated, audited actions.

Organization creation keeps its 2.4 decorator (R8).

## 14. Security considerations

| Concern | How it's handled |
|---|---|
| **IDOR** | Every membership query includes `organization_id = :org`; cross-organization ids become `member_not_found`; tests check B unchanged. |
| **Escalation** | Owner-only role changes; bodies forbid unknown fields; path ids aren't overridable; self-transfer refused; the staff organization is unreachable (9.2). |
| **Stale authority** | Layer 3 per request, plus the re-check under the lock; forged-claim test on PATCH members. |
| **Disclosure** | Identical 404 bodies; `member_not_found` identical for unknown and foreign users; emails only to co-members; no phone; validation never runs before the membership check for well-formed JSON (13.1). |
| **Audit integrity** | Same-transaction events with whitelisted metadata; trigger unchanged. |
| **Abuse** | Flood limit before any database access (13.4); not a security boundary. |
| **Lock holding** | Only short transactions take the lock (R4). |
| **CSRF** | Bearer-only routes. |
| **Removed member's sessions** | Stay valid for identity only (fix E). |
| **Test seeding** | No HTTP route; exactly `packly_e2e`; guard-validated; member/viewer only (15.6). |

## 15. Tests (the only definition)

All new tests are written first and fail, then pass. No `xfail` or `skip`.

### 15.1 Service and repository (`tests/identity/test_members_service.py`)

- **`list_members_page`:** org-scoped; keyset across equal `created_at`; `limit + 1`; no phone.
- **Role change:**
  - every `from → to` pair;
  - no-op writes nothing;
  - last-owner refusal incl. self-demotion;
  - promotion;
  - `ActorNotMemberError`, `PermissionDeniedError` and `MembershipNotFoundError` cases.
- **Remove / leave:**
  - owner removes a member, viewer and co-owner;
  - sole owner removal and leave refused;
  - member and viewer leave;
  - non-owner removing another → `PermissionDeniedError`, even for an unknown target.
- **Transfer:** one test per row of the 8.4 outcome table, with:
  - member and viewer targets × each `previous_owner`;
  - co-owner × `keep_owner` → `AlreadyOwnerError`, nothing written;
  - co-owner × `member` / `viewer` → caller demoted, target unchanged, one event;
  - self × each `previous_owner` → `SelfTransferError`, owners unchanged, no event;
  - non-member target;
  - non-owner caller.
- **Rollback:** `audit.record` forced to raise after the first write leaves no change and no event.
- **Deadlock classification (10.3):**
  - Two `packly_test` connections lock two rows in opposite order inside transactions that are rolled back.
  - Assert that the loser's error is `DBAPIError` with SQLSTATE `40P01`, and that `is_db_unavailable` returns False for it.
  - Nothing is committed.
- **Lock order:** a `before_cursor_execute` recorder shows `FOR UPDATE` on `organizations` before the first `memberships` statement, for each mutation.

### 15.2 API (`tests/test_members.py`; reuses the 2.4 `world`)

- **Matrix:** every row of 9.1 × six actors, asserting status **and** code (transfer row: a valid member target). For each refusal, A's membership snapshot and audit count are unchanged.
  - The four routes are added to `ROUTES`; DELETE gets the new class `org_viewer_self_or_owner`.
  - **Existing tests that change (3.1):**
    - `test_matrix_covers_every_actor_and_org_route` is extended so the `org_*` routes equal the 2.4 matrix plus the member matrix;
    - the two `test_char_routes.py` anonymous and refresh-cookie tests also substitute `{user_id}`.

    Their assertions are unchanged.
  - The member matrix is tied to `ROUTES` as in 2.4.
- **Transfer outcomes:** each row of the 8.4 table through the API (status, code, response body, owners, one event or none).
- **Guessed ids:** under A's path, a B member and an unknown UUID give identical `member_not_found` bodies. The outsider, an unknown organization and the staff organization give identical `not_found` bodies on all four routes.
- **Revocation:**
  - same token: 200, then 404 after removal via the API;
  - a demoted owner gets 403 right after;
  - the removed user keeps `/v1/me` and another organization;
  - a forged owner claim gets 403.
- **Validation (owner caller):**
  - unknown fields on PATCH and transfer (inverts the `MemberRoleUpdate` characterization case; `MemberAdd` kept until 2.6; README register updated);
  - missing `previous_owner`;
  - bad enum;
  - `limit` 0 and 101;
  - bad cursor.
- **Pagination and shape:** keyset paging; exact fields; `no-store`.
- **Audit:**
  - one event per success with exact keys, actor, organization, `target_user_id` and `request_id`;
  - none for refusals and no-ops;
  - metadata scan finds no `@`, no digit-only codes and no JWT-like values.
- **503:** database unavailable is mapped.

### 15.3 Precedence and flood limit (`tests/test_members_precedence.py`)

These mirror 13.1 and 13.3 exactly. "Zero statements" is proven with two instruments:
- a `before_cursor_execute` listener counting statements on the test engine;
- a `get_db` override that fails the test if it is entered.

The limit is forced to refuse by enabling it with a stubbed storage hit, cleaned up after.

| # | Request | Expected |
|---|---|---|
| P1 | PATCH, malformed JSON, outsider | 422 `validation_error`; **zero statements; `get_db` not entered**; limit storage not hit |
| P2 | PATCH, DELETE and transfer each, limit refusing (owner, outsider and anonymous) | 429 `rate_limited` with `Retry-After`; **zero statements; `get_db` not entered**; no change |
| P3 | Limit store raising | 503 `service_unavailable`; zero statements |
| P4 | PATCH, malformed `org_id`, anonymous | 401 |
| P5 | PATCH, malformed `org_id`, outsider | 422 |
| P6 | PATCH, unknown body field, outsider | 404 `not_found` |
| P7 | PATCH, unknown body field, member | 403 |
| P8 | PATCH, unknown body field, owner | 422 |
| P9 | PATCH and DELETE, malformed `user_id`, outsider | 404 `not_found` |
| P10 | PATCH, malformed `user_id`, owner; DELETE, malformed `user_id`, member | 422 |
| P11 | Transfer, missing body: outsider and owner | 404; 422 |
| P12 | Transfer to self (owner, valid body), each `previous_owner` | 409 `self_transfer` |
| P13 | DELETE, member, another valid but unknown UUID | 403 |
| P14 | Limit registration | `ip_flood_limit` is `dependant.dependencies[0]` on PATCH, DELETE and transfer; 30 calls in a minute from one IP pass and the 31st is refused (dedicated key, deleted after) |

**If a project test observes an order different from 13.1,** the implementation stops and 13.1 and 13.3 are revised for review. Tests are never bent to the document.

### 15.4 Concurrency (`tests/test_members_concurrency.py`)

Runs per U2 and the lifecycle in 15.7. Scenarios: every row of 10.7 (C1, C1b, C2, C3, C4, C5a, C5b, C5c, C6, C7, C8). Each scenario creates its own organization and users.

**Proof of contention (`asyncio.gather` alone isn't evidence):**

1. **Blocker:** a dedicated connection (`application_name=packly_conc_blocker`) holds `BEGIN; SELECT id FROM organizations WHERE id = :org FOR UPDATE`. Its pid is recorded.
2. **Start the requests:** the two requests start as tasks through the ASGI app; their connections come from an engine with `application_name=packly_conc_req`.
3. **Observer:** an AUTOCOMMIT connection polls every 20 ms, up to 10 s:
   ```sql
   SELECT pid, pg_blocking_pids(pid) AS blockers
   FROM pg_stat_activity
   WHERE datname = 'packly_e2e'
     AND application_name = 'packly_conc_req'
     AND wait_event_type = 'Lock'
     AND query ILIKE '%FROM organizations%FOR UPDATE%'
   ```
   **The test fails unless exactly 2 rows appear, with:**
   - every blocker pid being either the blocker or the other waiting request;
   - at least one of the two blocked directly by the blocker.

   Revision 3 required both to list the blocker. That is wrong for row locks: the second waiter queues on the tuple lock held by the first waiter, so its blocking pid is the first waiter, not the blocker.

   This proves both requests passed authentication and layer 3 and are waiting on the organization lock itself.
4. **Release:** the blocker rolls back (it changed nothing); the requests are awaited with a timeout.
5. **Assertions:**
   - the response pair is in the row's valid set;
   - no 5xx;
   - the final owners and the organization's audit events match the row;
   - `pg_stat_database.deadlocks` for `packly_e2e` is unchanged.

**Mutation check** (run once during implementation, recorded in `PROGRESS.md`, not committed): with the actor re-check of 10.4 monkeypatched out, C1 and C2 end with zero owners and the suite fails.

(Correction made during implementation: the prediction above was wrong in its detail. With the re-check replaced by "the actor is an owner", the last-owner count, which reads the database, still keeps one owner, so C1 and C2 fail with 409 `last_owner` where 403 is required, not with zero owners. The decisive failure is **C5a**: the second transfer by A, who had just stepped down, succeeds: outcome (200, 200) with owners {C, D}, so a non-owner made D an owner. That is the stale-authorization bypass the re-check prevents. In the unmodified service, C5a gives {200, 403} as specified. Two deterministic regression tests in the default suite now cover the C5a class without concurrency: `tests/identity/test_members_service.py::test_a_former_owner_cannot_act_on_a_stale_owner_role` and `tests/test_members.py::test_owner_who_stepped_down_after_the_route_check_is_refused`, the latter committing the step-down after `OrgAccess` has approved the request and before the service's lock.)

### 15.5 Frontend

**Unit and component (`members.test.tsx`), with fixtures typed from the generated schema:**
- owner vs. member vs. viewer controls;
- "(أنت)";
- sole-owner leave dialog;
- transfer dialog:
  - lists every member except the caller, **co-owners included**;
  - both choices required;
  - for a co-owner target, **only** "أبقى مالكاً" is disabled while "عضو" and "مشاهدة فقط" are enabled;
  - switching to a non-owner re-enables it;
  - the summary text for each case;
- the four new codes → Arabic;
- 403/404 refetch;
- table vs. cards;
- dialog focus and pending behaviour;
- axe;
- `navFor`.

**Browser (`frontend/e2e/members.spec.ts`, members seeded per 15.6):**

| Test | Scenario |
|---|---|
| **E4** | Owner demotes seeded member M to viewer. M loses controls after the refetch; M's direct PATCH from the page gets 403. |
| **E5** | Owner removes M. M's next action shows not-found with no member data; the organization leaves M's switcher. |
| **E6** | Sole owner A transfers to M with "عضو". A loses owner controls. M, now sole owner, tries to leave and sees the Arabic last-owner message; nothing changes. |
| **E7** | A user from organization B opens `/o/{A}/members`: not-found, no names or emails in the DOM. |
| Step down | Owner A promotes M to owner, then opens the transfer dialog on M. "أبقى مالكاً" is disabled; A chooses "عضو". A becomes member, M stays owner. |
| Leave | A seeded member leaves and lands on `/welcome` or their other organization. |
| Stale UI | Two owner contexts. One removes M; the other, still showing M, tries a role change, sees the `member_not_found` message, and the list refreshes. |
| Mobile | 390×844: cards, action menu, axe. |

### 15.6 Test-only seeding: `scripts/e2e_server.py seed-membership` (U1)

**Interface:**
```
uv run python scripts/e2e_server.py seed-membership --org-id <uuid> --email <address> --role member|viewer
```
The browser helper calls it with `execFileSync` and fixed arguments (never a shell), as `prepare.mjs` calls `prepare`.

**Guards, in order. Each fails closed with exit 3 and changes nothing:**

1. **No HTTP route.** The command lives only in `packly/scripts/`. Nothing under `src/packly` imports it (test), and the route inventory is unchanged.
2. **Environment and server.** `_targets()` runs unchanged:
   - the test guard validates the TEST targets (local host, explicit port, `*_test`, not the development server, `APP_ENV=test`);
   - `packly` must not be imported first;
   - `e2e_database_url()` derives exactly `packly_e2e` on the validated server.

   `_point_settings_at()` confirms the settings resolve to it.
3. **Exact database.** On the opened connection: `current_database()` must equal the literal `packly_e2e`, and `alembic_version` must equal the script head.
4. **Arguments:**
   - `--org-id` must parse as a UUID;
   - `--email` gets the same ASCII rule and normalization as `_EmailMixin`;
   - `--role` accepts only `member` or `viewer`. **Owner can't be requested**, so seeding never changes the owner set.
5. **One transaction, the application's lock order:**
   1. organization `FOR UPDATE`; missing → refuse;
   2. type must be `buyer` or `factory` (**staff refused**);
   3. at least one owner exists;
   4. the user exists by `lower(email)` with `email_verified_at` set (**no user created**);
   5. not already a member (**no role changed**);
   6. INSERT one membership (**no organization created**);
   7. commit.
6. **No audit event:** there's no seeding action, and adding one needs a migration. `packly_e2e` is recreated every run; browser tests never count audit events across seeding.
7. **Output:** only `e2e_server: seed-membership on host:port/packly_e2e` and `e2e_server: 1 membership seeded`.

`prepare`, `serve`, `_targets()`, `e2e_database_url()` and `recreate_e2e_database()` are unchanged and only reused. The subcommand issues no DDL and connects only to `packly_e2e`.

**Tests (`tests/test_e2e_seed.py`):**

| Kind | Cases |
|---|---|
| Pure, in the default run | Parser refuses `--role owner`, a malformed UUID and a non-ASCII email |
| Subprocess guard refusals (fabricated environment, as in `test_e2e_lifecycle.py`) | Non-`_test` name; non-local host; development port; `APP_ENV` not test. Each prints exactly `e2e_server: refused by the test guard (UnsafeTestConfig).` and exits 3. |
| `e2e_db`, after `_prepare()` | Success inserts exactly one row and no audit row. Unknown organization, staff organization, organization without an owner (raw SQL in `packly_e2e`), unknown email, unverified user and existing member each refuse, with the membership snapshot unchanged. Database not at head refuses. After `_prepare()`, the test sets `alembic_version.version_num` in `packly_e2e` to a value that isn't the head, through the derived URL, and restores it afterwards. No downgrade is run: the audit migration's downgrade would have to drop the append-only table. |
| Static | No reference to `seed_membership` under `src/packly` |

### 15.7 CI and lifecycle (U2)

| Stage | What happens | Connections to `packly_e2e` afterwards |
|---|---|---|
| CI step 11, `pytest -q` | `e2e_db` items deselected. This process's application engine points at `packly_test`. | none |
| CI step 12, `pytest -q tests/test_e2e_lifecycle.py tests/test_e2e_seed.py` (opt-in) | Each `e2e_db` test calls `_prepare()` (a subprocess `prepare`: guard; refuse if any other session is connected; DROP/CREATE exactly `packly_e2e` over the `packly_test` maintenance connection; upgrade head). Engines use `NullPool` and are disposed in `finally`. | none at the end of each test |
| CI step 13, new: `pytest -q tests/test_members_concurrency.py` (opt-in) | A module-scoped fixture calls `_prepare()` **once, before opening any connection**, then creates three `NullPool` engines on the derived URL (`packly_conc_req`, `packly_conc_blocker`, `packly_conc_observer`). | the fixture's own |
| During each scenario | `get_db` is overridden to yield **a new session per request** from the `packly_conc_req` engine, so each request has its own connection and transaction. Tokens are created on a separate committed setup session. `limiter.enabled = False`. | per request |
| Module teardown | Clear overrides; dispose engines; first assert through the observer that no other `packly_conc_*` backend remains. | **none** |

Step 13 in the workflow:

```yaml
- name: Member concurrency tests (packly_e2e)
  env:
    PACKLY_RUN_E2E_DB_TESTS: "1"
  run: uv run pytest -q tests/test_members_concurrency.py
```

- **Audit isolation:**
  - Committed audit events exist only in `packly_e2e`, which the next `prepare` destroys whole.
  - Each scenario counts only its own organization's events.
  - The module also asserts that `count(*)` of `audit_events` in `packly_test` (read-only) is unchanged.
- **No destructive preparation while connections exist:**
  1. `prepare` refuses (exit 3, nothing dropped) while any other session is connected, including a running local e2e backend.
  2. `prepare` runs only before the module opens connections.
  3. Engines are disposed at module end.
  4. Steps run sequentially in one job; the browser job uses another runner and other services.
- **Guarantee that it runs:**
  - The module is entirely `e2e_db`. Without the opt-in all items are deselected, pytest exits **5**, and the step fails.
  - The fixture fails, rather than skipping, if `prepare` fails.
  - The workflow runs this job on every PR to `main` and `develop` and on pushes to them, with no path filter and no condition on the step.
  - Whether the job is a **required status check** is a GitHub setting I couldn't verify here (R7).
- **Local use:** `PACKLY_RUN_E2E_DB_TESTS=1 uv run pytest -q tests/test_members_concurrency.py`, only while no e2e backend is running.

## 16. Migration and deployment sequence

1. No migration; `alembic check` stays clean.
2. **Backend first** (additive): new routes; `MemberRoleUpdate` forbids unknown fields (no client used it); regenerate `openapi.json`.
3. **Frontend next:** regenerate `schema.d.ts`; members page.
4. **Rollback:** reverting the frontend hides the page; reverting the backend removes routes (the frontend shows not-found). Audit rows stay by design.
5. **CI:** step 12 gains one file; step 13 is new.
6. **Development database:** untouched.

## 17. Acceptance criteria (the only list)

1. Plan 4.3 item 2: 15.2 guessed-id tests pass; B unchanged.
2. Plan 4.3 item 4:
   - 15.1 and 15.2 owner tests pass for every 8.4 row;
   - 15.4 passes with contention proven in every scenario;
   - the mutation check is recorded.
3. Matrix (9.1) passes with unchanged-database checks; `ROUTES` updated.
4. Revocation through the real endpoints (15.2).
5. Audit (section 11) assertions pass.
6. Precedence tests P1–P14 pass, matching 13.1 and 13.3 exactly.
7. Every seeding guard in 15.6 has a passing refusal test.
8. OpenAPI and types regenerated; `api:check` clean; the characterization register updated.
9. Frontend 15.5 unit tests and axe pass. Desktop and mobile. No raw server text.
10. Browser tests in 15.5 pass in Chromium, Firefox and WebKit.
11. CI steps 12 and 13 as in 15.7. `PROGRESS.md` records actual local and CI results.
12. No regressions: `add_member` and its tests unchanged; no migration.
13. The staff organization returns 404 on all member routes (9.2), tested in 15.2.

## 18. Decisions and risks (the only list)

### 18.1 Decisions (all approved 2026-12-06)

| # | Decision | Recommendation | Alternatives | Status |
|---|---|---|---|---|
| **U1** | Second member for browser tests before invitations | `seed-membership` as in 15.6 | Move E4–E6 to 2.6; build invitations first | **Approved 2026-12-06** |
| **U2** | Where the real-commit concurrency suite runs | `packly_e2e`, opt-in, CI step 13 (15.7) | `packly_test` with permanent audit rows; a third disposable database | **Approved 2026-12-06** |
| **U3** | Transfer semantics | The 8.4 outcome table (co-owner + `keep_owner` → `already_owner`; co-owner + `member`/`viewer` → allowed; self → `self_transfer`) | Refuse every co-owner target (adds a rule the plan lacks) | **Approved 2026-12-06** (derived from plan 1.4; self-transfer rejection added) |
| **U4** | Transfer response | 200 `OwnershipTransferResult` | 204 | **Approved 2026-12-06** |
| **U5** | PATCH to the current role | 200, no write, no event | 409 | **Approved 2026-12-06** |
| **U6** | Member list | limit 50/100; `user{id,name,email}`, `role`, `joined_at`; no phone | Other fields | **Approved 2026-12-06** |
| **U7** | Flood limit | Per-IP 30/minute shared by the three mutations, as the first route dependency over slowapi's storage (13.4); no per-user limit | Decorator (database reads before refusal); per-user Redis limit; none | **Approved 2026-12-06** |
| **U8** | Staff-organization members | **Scheduling decision:** out of 2.5 (staff organization 404 on member routes); in **Phase 2.7** staff member management uses **the same member paths through the staff permission layer (`StaffAccess`)**. Record it as a new row in the plan's later-decisions table, for the Part B 1.3 sentence (9.2). | Separate admin endpoints (contradicts 1.3); build it in 2.5 | **Approved 2026-12-06** |
| **U9** | New codes | `member_not_found`, `self_transfer`, `already_owner`, `last_owner` (13.2) | Reusing `conflict` (worded for registration) | **Approved 2026-12-06** |
| **U10** | Sole owner leave | Always 409 `last_owner`; UI explains | — | **Approved 2026-12-06** |
| **U11** | Audit target | `target_type="user"`, `target_id = target_user_id` | Membership id (lost on removal) | **Approved 2026-12-06** |
| **U12** | Document location | Keep `docs/phase-2/design/` as requested | `docs/phase-2/step-2.5-…` | **Approved 2026-12-06** |

### 18.2 Risks

| # | Risk | Mitigation or status |
|---|---|---|
| R1 | Future code writes memberships without the organization lock first | Rule in 10.3; reusable lock-order test (15.1) |
| R2 | Raw SQL or a cascade removes the last owner | No HTTP path; DB guard deferred (10.6); Phase 2 risk table |
| R3 | An in-flight read completes after removal | Accepted (Step 2.1 design) |
| R4 | No `lock_timeout` | Short holders; revisit with monitoring |
| R5 | Browser tests aren't true races | True races are proven in 15.4 only |
| R6 | Bundle size | Code splitting in 2.8 |
| R7 | CI results after the PR #5 merge, and required status checks, unverified | Check on GitHub; require `Code Quality & Tests` on `main` |
| R8 | **Open operational risk.** The per-IP flood limit depends on proxy trust (`FORWARDED_ALLOW_IPS`) and is shared by every user behind one NAT address (13.4); no per-user limit by decision (U7). Malformed JSON isn't counted (S1). Organization creation still checks its IP limit after authentication reads. | Documented; creation is unchanged (out of scope); flagged for 2.8 |
| R9 | A step-down event doesn't record that the target was already owner | Needs a migration and a plan change to alter |

## 19. Implementation increments

Each increment ends with its focused tests passing and the full backend or frontend checks green. Nothing is committed without your approval. **No increment starts before every decision in section 18.1 is approved.**

| # | Increment | Files | Done when |
|---|---|---|---|
| 2.5.1 | Service and repository core: section 7 functions; 10.4 exceptions; 8.6 service methods (8.2–8.4 logic with audit); deadlock classification test (10.3) | `identity/repository.py`, `identity/service.py` (where the existing exceptions are defined), `tests/identity/test_members_service.py` | 15.1 passes; existing tests unchanged |
| 2.5.2 | API, contract, matrix, precedence: 8.5 schemas; routes with `ip_flood_limit`; `ROUTES` and the matrix, including the two changed existing tests (15.2); characterization inversion and register; `openapi.json` | `identity/schemas.py`, `identity/organizations_router.py` (or `members_router.py` + `main.py`), `core/ratelimit.py`, `tests/test_members.py`, `tests/test_members_precedence.py`, characterization files, `packly/openapi.json` | 15.2 and 15.3 pass; full backend checks green |
| 2.5.3 | Concurrency suite and CI step 13 | `tests/test_members_concurrency.py`, `.github/workflows/ci.yml` | 15.4 passes opt-in; mutation check recorded |
| 2.5.4 | Seeding command and guard tests; CI step 12 file list | `scripts/e2e_server.py`, `tests/test_e2e_seed.py`, `.github/workflows/ci.yml`, `frontend/e2e/helpers.ts` | 15.6 passes; lifecycle tests unchanged |
| 2.5.5 | Frontend data layer and components | `frontend/src/**` | typecheck, lint, vitest, build, `api:check` green |
| 2.5.6 | Members page and dialogs with unit tests | `MembersPage.tsx`, dialogs, `members.test.tsx` | 15.5 unit tests and axe pass |
| 2.5.7 | Browser tests, one browser at a time, then all three | `frontend/e2e/members.spec.ts` | 15.5 browser tests pass in 3 browsers |
| 2.5.8 | Docs and final verification; the approved U8 row in the plan's later-decisions table (9.2) | `PROGRESS.md`, READMEs, `docs/phase-2/phase-2-plan.md` (one row) | Your review, then the commit you authorize |
