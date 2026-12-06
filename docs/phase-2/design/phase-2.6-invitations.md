# Phase 2, Step 2.6: invitations (design)

| | |
|---|---|
| Status | Implemented under the 2026-12-06 autonomy authorization (Track A); every decision below is derived from the approved plan, recorded in section 13 |
| Based on | `main` after Step 2.5 (PR #7) |
| Plan references | `docs/phase-2/phase-2-plan.md` Part B 1.3, 1.5, 1.7, 2.3, 3.1, 4.1, 4.2, 4.3 item 5, 4.4 E3, 5 row 2.6; Part C O3, O4, O10, O11 |

## 1. Purpose and scope

In-app invitations without email (plan 1.5): an owner invites an address
with the role `member` or `viewer`; the person signed in with that verified
address sees the invitation and accepts or declines it. No secret link: the
email OTP sign-in is the proof of the address.

**In scope:** the six endpoints of plan 1.3 for invitations; per-organization
limits (O4); audit events (plan 3.1); frontend: owner invitations page,
"my invitations" page, header badge, welcome-screen integration; E3.

**Out of scope:** sending any email (Phase 3 provides delivery; plan Q1
"no email"); staff-organization invitations (Step 2.7 reuses these paths
through `StaffAccess`, plan later-decisions table, U8); a background expiry
job (Phase 3).

## 2. Existing implementation (verified in code)

- Table `organization_invitations` exists since Step 2.3 (migration
  `8c4f2d6e9a71`) with every column, CHECK and index of plan 3.1: one pending
  row per `(organization_id, email)`, an index on pending `email`, and
  `(organization_id, status)`. **No migration is needed.**

  Verified on 2026-12-06 against a database migrated to head `8c4f2d6e9a71`
  (`pg_constraint`, `pg_indexes`), not assumed from the table's existence:
  CHECKs `email_normalized` (`email = lower(btrim(email))`), `role_known`
  (`member`, `viewer`), `status_known`, `responded_when_not_pending`,
  `accepted_user_only_when_accepted`; FKs organization `ON DELETE CASCADE`,
  inviter and accepted user `ON DELETE SET NULL`; unique partial index
  `uq_organization_invitations_one_pending (organization_id, email) WHERE
  status = 'pending'` (backs `invitation_pending` under concurrency, test
  I3); `ix_organization_invitations_pending_email` (the invitee lookup);
  `ix_organization_invitations_organization_id_status` (the owner list and
  the 100-pending count). The DB CHECK `ck_audit_events_action_known` and
  `ck_audit_events_metadata_allowed` include the four `invitation.*` actions
  with `{invitation_id, role}`. Nothing required by sections 3–7 is missing.
- Audit actions `invitation.created|revoked|accepted|declined` with metadata
  `{invitation_id, role}` are already allowed (Python allow-list and DB CHECK).
- `user_limits.consume()` implements atomic multi-window counters in Redis.
- Member mutations lock the organization row first (`_lock_member_org`,
  Step 2.5 design 10); the staff organization answers 404 there.
- `authenticated_session` admits only live sessions of verified users.

## 3. API contracts

All request schemas reject unknown fields (`extra="forbid"`). Every response
carries `Cache-Control: no-store`. Error body as everywhere:
`{code, message, details, request_id}`.

### 3.1 Owner side (`OrgAccess(owner)`; non-member or staff org 404, member/viewer 403)

| Endpoint | Success | Errors (besides 401/403/404/422/503) |
|---|---|---|
| `POST /v1/organizations/{org_id}/invitations` `{email, role}` | 201 `InvitationRead` | 409 `already_member`; 409 `invitation_pending`; 409 `pending_invitation_limit`; 429 `rate_limited` + `Retry-After` |
| `GET /v1/organizations/{org_id}/invitations?after&limit` | 200 `Page[InvitationRead]` (pending rows, newest first) | 400 `invalid_cursor` |
| `DELETE /v1/organizations/{org_id}/invitations/{invitation_id}` | 204 | 404 `invitation_not_found` |

`InvitationRead = {id, email, role, status: "pending" | "expired", expires_at,
created_at, invited_by: {id, name} | null}`. `status` is `expired` when a
pending row's `expires_at` has passed (derived; plan 1.5 marks it lazily).

Creation rules, in this order under the organization lock (section 5):
1. normalize the email exactly like sign-in (`_EmailMixin`: syntax, ASCII,
   trim, lower case, ≤ 100);
2. **already a member** (a membership whose user has this email) → 409
   `already_member` (owners see the member list anyway, plan 1.5);
3. a pending row for the address: still valid → 409 `invitation_pending`;
   expired → marked `expired` (`responded_at = now`), then continue;
4. live pending invitations (pending and not expired) ≥ 100 → 409
   `pending_invitation_limit` (O4);
5. insert with `expires_at = now + 7 days` (O3); one audit event.

The response never depends on whether a Packly account exists for the
address: the users table is consulted only through memberships of this
organization (step 2), which the owner can already see.

Cancelling sets `revoked` (`responded_at = now`) for a **pending** row of
this organization (expired-but-pending included); anything else, including
another organization's id, is 404 `invitation_not_found`.

### 3.2 Invitee side (`authenticated_session` only)

| Endpoint | Success | Errors |
|---|---|---|
| `GET /v1/me/invitations` | 200 `list[MyInvitationRead]` (≤ 100, newest first) | — |
| `POST /v1/me/invitations/{id}/accept` | 200 `MyInvitationAccepted {organization_id, role}` | 404 `invitation_not_found`; 409 `already_member` |
| `POST /v1/me/invitations/{id}/decline` | 204 | 404 `invitation_not_found` |

`MyInvitationRead = {id, organization: {id, name, type, verified}, role,
invited_by_name | null, expires_at, created_at}`; never the email
(it is the caller's own) and never other invitees.

`GET` lists rows that are `pending`, not expired, whose `email` equals the
caller's stored email **and** the caller's email is verified, and whose
organization the caller is not already a member of. The list is bounded:
one pending row per organization and address, so the size is the number of
organizations inviting this address; capped at 100 for safety.

**Accept** (one transaction, plan 1.5): read the invitation by id joined to
the caller's verified email (no lock); not found → 404. Lock the
organization row, then the invitation row `FOR UPDATE`; re-check pending,
not expired, email match; mismatch → 404 `invitation_not_found`. Caller
already a member → 409 `already_member` (the row stays pending; the invitee
can decline). Create the membership with the invited role, mark the row
`accepted` with `accepted_user_id` and `responded_at`, audit
`invitation.accepted` (actor = invitee). **Decline**: same lookup and locks,
mark `declined`, audit `invitation.declined`. Every mismatch (someone else's
id, unknown id, expired, already answered, revoked) is the same 404, so ids
reveal nothing (plan 1.5).

## 4. Limits (O4) and flood control

| Limit | Where | Behaviour |
|---|---|---|
| 30 invitation creations per hour per organization | `user_limits.consume("invite_create", org_id, (Window("hour", 30, 3600),))` after `OrgAccess(owner)`, before the database transaction | 429 `rate_limited` + `Retry-After`; Redis error → 503, nothing created. Counted per attempt (a 409 also counts), like organization creation |
| ≤ 100 live pending per organization | counted under the organization lock | 409 `pending_invitation_limit` |
| Per-IP flood limit 30/minute | first route dependency of the four mutations (`ip_flood_limit(scope="invitations")`), as Step 2.5 13.4 | 429 before authentication |

The limit key holds the organization id only (no email).

## 5. Concurrency and lock order

Every mutation takes the **organization row lock first**, then (accept,
decline, cancel) the invitation row: the same order as Step 2.5, so
invitation and member mutations never deadlock. Consequences:
- two concurrent creations for one address: serialized; the second sees the
  pending row → 409 `invitation_pending` (the partial unique index is the
  backstop: an `IntegrityError` on it is mapped to the same 409);
- two concurrent accepts (or accept and decline, or accept and cancel):
  serialized; exactly one wins, the other gets 404;
- accept racing a member removal: serialized by the organization lock;
- 100-cap: the count runs under the lock, so concurrent creations cannot
  exceed it.

## 6. Audit (plan 3.1, only these events)

| Action | Actor | target | metadata |
|---|---|---|---|
| `invitation.created` | owner | `invitation`, its id; `target_user_id` NULL | `{invitation_id, role}` |
| `invitation.revoked` | owner | invitation | same |
| `invitation.accepted` | invitee | invitation; `target_user_id` = invitee | same |
| `invitation.declined` | invitee | invitation; `target_user_id` = invitee | same |

Marking an expired row `expired` is housekeeping: no event. The invitee's
email is never written to the audit trail (O7).

## 7. Tenant scoping (plan 1.7)

Repository functions on `organization_invitations` take `org_id` as a
required argument, except the two documented exceptions of plan 1.7:
`GET /v1/me/invitations` (scope: the caller's verified email) and
accept/decline (scope: invitation id **and** the caller's email in the same
query; the organization comes from the row).

## 8. Frontend

| Piece | Behaviour |
|---|---|
| `/o/:orgId/invitations` (nav item "الدعوات", owners only) | Form: email (`dir="ltr"`) and role (عضو / مشاهدة فقط); list of pending invitations with role, inviter, expiry (or "منتهية"), cancel with confirmation. Non-owners who open the URL see a "صلاحيتك لا تسمح" state, never the list (the API answers 403 anyway) |
| `/invitations` | My invitations: organization name, type, verified badge (unverified clearly marked), role, inviter, expiry; accept / decline (decline confirmed). Accept → `/v1/me` refetched, navigate to `/o/{id}` |
| Header badge | Count of my invitations on the user menu / a header link; refetched on window focus and every 60 s |
| `/welcome` | Shows my pending invitations above the create card when there are any |
| Messages | Arabic for `already_member`, `invitation_pending`, `pending_invitation_limit`, `invitation_not_found`, 429 with the O4 numbers |

## 9. Security considerations

- Authority only from the database (`OrgAccess`, then re-read under lock).
- Invitations grant only `member` or `viewer` (schema `Literal` + DB CHECK).
- No account enumeration on creation (3.1); uniform 404 on the invitee side.
- Invitation emails visible to owners only (O11): only owner routes return them.
- Unverified organizations are shown as unverified to the invitee (plan 1.5).
- An owner demoted after inviting does not void the invitation: it was
  authorized when created; owners can cancel it.
- Denied attempts are logged without email addresses (masked), not audited.

## 10. Tests

| File | Covers |
|---|---|
| `tests/test_invitations.py` | permission matrix for the three owner routes (owner/member/viewer/outsider/staff/anonymous, DB unchanged on refusal); same response for registered and unregistered addresses; already member; duplicate pending; expired re-invite; 100-cap; 30/hour 429 with `Retry-After`; Redis down 503; cancel (own org, other org's id, already answered); my invitations (verified email only, excludes expired, answered, already-member orgs); accept (other email, expired, revoked, twice, already member → 409); decline; audit: exactly one event per action, no email in metadata; unknown fields 422; guessed ids 404 |
| `tests/identity/test_invitations_service.py` | service rules without HTTP: lock order, state transitions, CHECK-consistent `responded_at` |
| `tests/test_invitations_concurrency.py` (`e2e_db`, new CI step) | proven contention on the organization lock: two accepts → one membership; accept vs cancel; two creations same address → one row; concurrent creations at the 100-cap → never more than 100 |
| route inventory | the six routes added to `test_char_routes` and OpenAPI |
| frontend unit | pages, badge, messages, role-aware nav |
| `e2e/invitations.spec.ts` | E3: owner invites; new user registers, sees badge and invitation, accepts; owner sees the new member; decline path; axe |

## 11. Acceptance criteria

1. The six endpoints exist with the contracts above; OpenAPI and types regenerated.
2. Plan 4.3 item 5 cases pass, including concurrent double accept.
3. Limits enforced atomically and tested under concurrency.
4. One audit event per action with allowed metadata only.
5. E3 passes in the browser suite; axe clean on the new screens.
6. CI green; PROGRESS updated with evidence.

## 12. Risks

| Risk | Handling |
|---|---|
| Owner learns that an address is already a member | Accepted: the member list already shows it (plan 1.5) |
| Invitation spam to an address | 30/hour per organization, 100 pending, decline, verified badge; no notification is sent |
| Pending rows past expiry accumulate | Bounded by the 100-cap logic (expired rows do not count) and lazy marking; a cleanup job belongs to Phase 3 |
| Per-attempt counting lets a mistyped duplicate consume budget | Accepted, same as organization creation |

## 13. Decisions taken under the Track A authorization (derived, not new product rules)

| # | Decision | Source |
|---|---|---|
| I1 | No migration; existing table and audit actions | Step 2.3 |
| I2 | Error codes `already_member`, `invitation_pending`, `pending_invitation_limit`, `invitation_not_found` (all stable) | plan 1.1 "stable error codes", 1.5 |
| I3 | Pending cap is 409 (no `Retry-After` is meaningful); hourly limit is 429 | plan 1.1, O4 |
| I4 | Organization lock first, then invitation, for every mutation | Step 2.5 design 10 lock order |
| I5 | Owner list shows pending rows with derived `expired` status | plan 1.5 "expired … marked automatically when re-invited" |
| I6 | My invitations exclude organizations the caller already belongs to; accept then answers 409 `already_member` | plan 1.5 step 4 |
| I7 | Per-IP flood limit on the four mutations, as Step 2.5 | Step 2.5 13.4 |
| I8 | Staff-organization invitations stay 404 until Step 2.7 | U8 |
