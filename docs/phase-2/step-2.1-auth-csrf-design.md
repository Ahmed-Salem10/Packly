# Phase 2, Step 2.1: authentication, sessions and CSRF (design)

## 1. Document status and scope

**Status: DRAFT, Revision 4. Nothing here is implemented.**

- **All decisions D1 to D27 are approved** (D1 to D3, D5 to D18, D20, D22,
  D23 earlier on 2026-12-05; D4, D19, D21 and D24 to D27 in the final
  Revision 4 approval). Section 11 holds the only authoritative definition
  of each.
- Summary of the approved design:
  - stable database sessions with a rotating refresh-token chain (9.1);
  - access JWT with `sub` and `sid` only, checked against the live session
    and user on every request (5.2);
  - refresh token only in the `__Host-packly_rt` HttpOnly cookie (6.1);
  - `AuthCsrfMiddleware` with exact Origin and a custom header (6.4);
  - a lost refresh response is recovered idempotently for 30 s (7.3);
  - a late duplicate of a rotation that has already moved on is answered
    409 `refresh_superseded` inside the presented token's own window, and is
    confirmed reuse after it (7.5, D28, Revision 5);
  - Web Locks preferred across tabs, with a secure fallback (8.4);
  - authentication, staff authorization and organization authorization are
    separate layers (5.2 to 5.4).
- The approved Phase 2 plan is restored verbatim in
  `docs/phase-2/phase-2-plan.md`; its table "Later decisions that supersede
  parts of this plan" lists where this design changes it.

- Base: branch `test/phase-2.0-characterization` at `b7405f2` (Step 2.0
  characterization tests, on top of `main` at `77af054`).
- Scope of Step 2.1 in the approved Phase 2 plan: new access-token claims
  with a per-request `sid` check, `/v1/me` from the database, the `OrgAccess`
  and `StaffAccess` dependencies, removal of `require_role` and of OTP
  `organization_id`, the O1 cookie mode, and the API contract notes.
- Approved inputs this design relies on (from the Phase 2 approval):
  - **Q3**: a non-member of an organization gets 404.
  - **Q9**: never trust a token's role or organization; drop those claims;
    add `sid` with a per-request session check; `/me` from the database;
    switching organization is client-side.
  - **O1**: refresh token in an HttpOnly, Secure, SameSite=Strict cookie;
    access token in memory; CSRF, Origin and the development/production
    cookie flow documented before implementation. (Its `/v1/auth` path is
    replaced by `Path=/` under approved D2.)
  - **O8**: test-only OTP sender in `APP_ENV=test` only.
  - Phase 1: accounts with an unverified email can never sign in or refresh.
- Environment approvals of 2026-12-05: `.env.test` is not modified (test-only
  defaults in `config.py`, 14.6); npm and Playwright downloads; a
  `packly_e2e` database in the existing PostgreSQL container; HTTPS on
  localhost with a self-signed certificate for browser tests.
- Every decision is listed once in section 11 with its approval status.
  Statements about browsers that were not verified in this environment are
  marked **(unverified)**.

### 1.1 Facts verified for this design

| Fact | Source |
|---|---|
| Python 3.13.9 has no `uuid.uuid7` (added in 3.14); existing ids come from the third-party `uuid6` package 2025.0.1 through `IdMixin` | interpreter check, `core/models.py`, `uv.lock` |
| FastAPI 0.163.1 reads the raw body and parses JSON before any dependency runs; a JSON decode error returns 422 at that point | `fastapi/routing.py` (request handler) |
| Dependencies run in declaration order; a sub-dependency with invalid parameters is skipped while others still run; Pydantic body validation runs after all dependencies | `fastapi/dependencies/utils.py::solve_dependencies` |
| `slowapi`'s `@limiter.limit` wraps the endpoint, so its Redis call happens after dependencies and validation | call order in `routing.py`; `core/ratelimit.py` |
| FastAPI's default `strict_content_type=True` does not parse a body without a JSON content type | `fastapi/routing.py` |
| SQLAlchemy 2.1.9: an ORM select returns an object already in the identity map without overwriting attributes it already loaded, unless `populate_existing` is set | `sqlalchemy/orm/loading.py`, `Query.populate_existing` |
| Starlette 1.10.0 `delete_cookie` defaults to `samesite="lax"`, `secure=False`, `httponly=False`; `set_cookie` supports every attribute needed (`partitioned` needs Python 3.14 and is not used) | `starlette/responses.py` |
| Starlette 1.10.0 `CORSMiddleware` with `allow_origins=["*"]` and `allow_credentials=True` echoes the caller's Origin | `starlette/middleware/cors.py` |
| A refused database connection reaches application code as the built-in `TimeoutError` (an `OSError`), not wrapped by SQLAlchemy | local experiment against `127.0.0.1:1`; no database touched |
| Fetch Standard, "append a request `Origin` header": for a method other than GET/HEAD, the referrer-policy rules that can produce `null` apply only when the request's mode is not `"cors"` | fetch.spec.whatwg.org, read 2026-12-05 |
| Fetch Standard, `Request` constructor: a string URL sets `fallbackMode` to `"cors"`, so `fetch(url)` defaults to mode `"cors"` | same |
| The test `client` fixture uses `base_url="http://test"`; httpx does not send `Secure` cookies to `http://` URLs | `tests/conftest.py`; httpx cookie policy |

## 2. Revision history

| Revision | Content |
|---|---|
| 1 | Initial design: session model, cookie and CSRF architecture, contracts, plan, security review, decisions D1 to D17. |
| 2 | Second review pass (findings R1 to R8, section 3): UUID4 session ids, column-level rotation transaction, ASGI CSRF middleware, corrected Origin rules, cross-tab algorithm, lost-response analysis, error classification, logging policy, transactional email change; decisions D18 to D23. |
| 3 | Restructured into this layout; each decision, task and risk stated once; one guarded method and path policy (D8) used everywhere; three authorization layers separated (section 5); logging policy made the single source for D17; approval status added to every decision; product impact of D21 stated. No security property was weakened. |
| 5 | Hotfix for the BT10 release blocker (2026-12-06, approved as Approach B4, D28): a used token whose successor has also been used is answered **409 `refresh_superseded`** while `now < T.used_at + window`, with no token, no cookie change, no write and no revocation; after that window it is confirmed reuse as before (7.5). Changes the "any failing condition is confirmed reuse" rule of 7.3 and step 5 of 7.2 for that one case only. D3 (scope of revocation) is unchanged. Accepted trade-off: reuse detection is delayed by at most the configured window in that case (7.5, 10.2, G.4). Frontend retries a 409 `refresh_superseded` at most twice (8.2). New test BT10b (12.2). No migration. |
| 4 | Your decisions of 2026-12-05 recorded (section 11); final approval of D4, D19, D21 and D24 to D27 with a 30 s window and the fully specified sealing construction (7.3). D19 replaced by an idempotent refresh-recovery mechanism with encrypted successor storage (7.3); D4 aligned with it; D21 changed to "Web Locks preferred, secure fallback, nobody blocked" (section 8). Approved fixes: bulk revocations lock the user row first (9.2); logout revokes the session of a used token (5.8); refresh-path 503 keeps the cookie (T23); per-token and per-IP refresh limits (D26); test clients with default Origin and header plus a bare client for CSRF tests (12.1); middleware order and request id on every rejection (6.4). Test-only configuration defaults (14.6). End-to-end environment (14.7). New decisions D24 to D27. Phase 2 plan restored to `docs/phase-2/phase-2-plan.md`. |

## 3. Findings from the previous review

### 3.1 Review pass 2 (resolved in Revision 2, kept in Revision 3)

| # | Finding | Status | Authoritative section |
|---|---|---|---|
| R1 | UUID generation | Resolved: standard-library `uuid4` for session and refresh-token ids | 9.1, D18 |
| R2 | Refresh concurrency, stale ORM state | Resolved in design: column-level reads, post-lock re-read, conditional update, partial unique index, READ COMMITTED, one lock order; two-connection tests required | 7.2, 9.2, T8 to T10 |
| R3 | Cross-tab refresh | Resolved in design, **unverified in browsers**: per-tab refresh inside one Web Lock, no token sharing | 8, D21, BT6 to BT12 (the hard Web Locks requirement was replaced in Revision 4, R17) |
| R4 | Lost refresh response | Superseded in Revision 4 by idempotent recovery (R9) | 7.3, D19 |
| R5 | CSRF execution order | Resolved in design: `AuthCsrfMiddleware` before routing and body reading | 6.4, D20, T13 |
| R6 | Origin and Referrer-Policy | Resolved; revision-1 claim corrected | 6.5, BT1 to BT5 |
| R7 | Cookie attributes and clearing | Resolved in design; changes approved O1, **requires your decision** | 6.1, D2 |
| R8a | Refresh cookie never authenticates other endpoints | Resolved | 5.2, T3 |
| R8b | Connectivity versus other database errors | Resolved in design; exact classes fixed by tests | 5.2, D22, T4 |
| R8c | Identifiers in logs | Resolved | 10.1, D17 |
| R8d | Transactional revocation, email change | Resolved in design | 5.8, 7.4, D23, T9 |

### 3.2 Review pass 3 (consistency, resolved in Revision 3)

| Item | Resolution |
|---|---|
| Duplicated or obsolete content | Each F task, G risk, decision and the characterization mapping appear once; superseded text removed |
| Logging | One policy (10.1); G.9 and D17 refer to it |
| Origin | Only the corrected Fetch rules remain (6.5) |
| CSRF | `AuthCsrfMiddleware` is the only guard; one policy (D8) used by 6.4, 12 and F5 |
| Authorization layers | Authentication, staff authorization and organization authorization are separate (5.2 to 5.4); F4 and F6 follow that split |
| Cookie | One attribute set for creation and deletion (6.1); development behavior separate (6.2) |
| Concurrency | Rotation transaction, stale-read test, lock order and isolation stated once (7.2, 9.2) |

### 3.3 Review pass 4 (your decisions and approved fixes, applied in Revision 4)

| # | Item | Status | Authoritative section |
|---|---|---|---|
| R9 | Lost refresh responses are more frequent than Revision 3 assumed (a refresh on every page load) | Resolved: idempotent recovery (approved D19, 30 s window D25) | 7.3, D4, D19, D24, D25 |
| R10 | Bulk revocations could deadlock with an email change | Resolved: every bulk revocation locks the `users` row `FOR UPDATE` first | 5.8, 9.2, T25 |
| R11 | Logout with a used or unknown cookie unspecified | Resolved: a used token's session is revoked; always 204 and cookie cleared | 5.8, 5.10, T24 |
| R12 | No test of a database outage on the refresh path | Resolved: 503, no `Set-Cookie` | 5.9, T23 |
| R13 | Per-IP refresh limit can block offices behind one NAT | Resolved: per-token and per-IP limits, enforced independently and atomically (approved D26) | 14.4, D26, T32 |
| R14 | Existing tests post to `/v1/auth` without Origin and header | Resolved: default client carries both; a bare client for CSRF tests | 12.1 (test clients), F5 |
| R15 | Middleware order not exact | Resolved: registration order stated; every rejection carries the request id | 6.4, T13 |
| R16 | New settings cannot go into `.env.test` | Resolved: defaults only when `APP_ENV=test` | 14.6, T18 |
| R17 | Web Locks as a hard requirement would block users | Resolved: Web Locks preferred, secure fallback (approved D21) | 8.4, D21 |
| R18 | End-to-end environment undefined | Resolved in design, with two open points | 14.7, D27, section 15 |

## 4. Architecture and invariants

### 4.1 Current flow (as of `b7405f2`)

1. `POST /v1/auth/email/otp/request` sends a code; `POST
   /v1/auth/email/otp/verify` or `POST /v1/auth/register` checks it and calls
   `IdentityService.login(user, organization_id)`.
2. `login` refuses unverified accounts, picks a membership (the requested
   organization, else the oldest) and inserts one `sessions` row holding the
   SHA-256 of a new opaque refresh token and the chosen `organization_id`. It
   signs an HS256 access token with `sub, org, role, type, iat, exp (900 s),
   jti`.
3. Both tokens are returned in the JSON body.
4. `current_user` only decodes the JWT; `CurrentUser` carries `org_id` and
   `role` from the token.
5. `POST /v1/auth/refresh` (token in the body) revokes the old row and
   inserts a new one per rotation; reuse revokes every session of the user.
6. `POST /v1/auth/logout` revokes the row of the given token.
7. `require_staff` reads staff membership from the database; `require_role`
   trusts the token role.

### 4.2 Weaknesses

| # | Weakness | Recorded by (Step 2.0) |
|---|---|---|
| W1 | Organization and role in the token, trusted by `require_role` and `/me` | `test_characterization_access_token_carries_oldest_org_and_role`, `test_characterization_me_reports_the_token_role_not_the_database`, `tests/identity/test_auth.py::test_wrong_role_is_403` |
| W2 | Logout does not end the access token | `test_characterization_access_token_survives_logout` |
| W3 | Losing email verification does not end the access token | `test_characterization_access_token_survives_loss_of_email_verification` |
| W4 | A deleted user's token reaches authorization (admin 403, not 401) | `test_characterization_deleted_users_token` |
| W5 | Sessions bound to one organization chosen at sign-in | `test_characterization_refresh_after_removal_silently_drops_the_org`, `test_characterization_refresh_reissues_the_role_claim_from_the_database`, `test_characterization_login_into_a_foreign_organization_is_refused`, `test_characterization_login_without_memberships_has_no_org_claim` |
| W6 | Refresh token readable by JavaScript | contract |
| W7 | No session identity across rotations | repository behavior |
| W8 | Refresh expiry renewed on every rotation | service behavior |
| W9 | No cookie, CSRF or CORS policy | n/a |
| W10 | `update_user(email=...)` clears verification but leaves sessions live | `test_characterization_access_token_survives_loss_of_email_verification` |

### 4.3 Invariants Step 2.1 must guarantee

- **P1** No authorization decision reads a token claim other than `sub` and
  `sid`, and those only to find a live session.
- **P2** Every authenticated request checks in the database that session
  `sid` exists, belongs to `sub`, is not revoked, has not reached its absolute
  expiry, and that the user exists with a verified email.
- **P3** Logout, logout everywhere, user deletion, email change and refresh
  reuse take effect on the next request, including for access tokens already
  issued.
- **P4** Membership and role changes take effect on the next request without
  touching sessions.
- **P5** The refresh token is never readable by JavaScript, is accepted only
  from the cookie, only by the refresh and logout handlers, and only after
  `AuthCsrfMiddleware`. The cookie never authenticates any other endpoint.
- **P6** A refresh token rotates once. A retry with the same token inside the
  recovery window returns the same successor without rotating again (7.3);
  any other reuse ends its session.
- **P7** Every session has an absolute lifetime and an idle timeout.
- **P8** Staff privilege and organization privilege are separate checks, each
  read from the database on every request.
- **P9** Every revocation is one database transaction; no interleaving leaves
  a live session for an unverified or deleted user.

### 4.4 Components

- **Session**: one sign-in in one browser, stable id `sid`, absolute expiry,
  revocation state (schema in 9.1).
- **Refresh token**: opaque, one unused token per session at a time, rotated
  on every refresh (section 7).
- **Access token**: short JWT carrying `sub` and `sid` only (5.1).
- Three request layers, in this order on every protected route:
  1. authentication and session validation (5.2);
  2. staff authorization, on staff routes only (5.3);
  3. organization membership and role authorization, on organization routes
     only (5.4).
- `AuthCsrfMiddleware` in front of the authentication endpoints (6.4).

## 5. Authentication and authorization

### 5.1 Access token

HS256 JWT, same algorithm and key as today, lifetime
`ACCESS_TOKEN_EXPIRE_SECONDS` (900 s, unchanged).

| Claim | Value |
|---|---|
| `iss` | `packly` (D13) |
| `aud` | `packly-api` (D13) |
| `sub` | user id |
| `sid` | session id (UUID4) |
| `type` | `access` |
| `iat`, `exp` | issue and expiry time |
| `jti` | random UUID4; never logged (10.1) |

`org` and `role` are removed. Decoding requires `exp, sub, sid, type, iss,
aud`. Tokens issued before Step 2.1 have no `sid` and get 401.

### 5.2 Layer 1: authentication and session validation

Dependency `authenticated_session` (replaces `current_user`) returns
`Principal(user_id, session_id)` and nothing else.

1. Read `Authorization: Bearer <jwt>`. Missing, malformed, wrong signature,
   wrong `iss`, `aud` or `type`, expired, or missing `sid`: 401. The refresh
   cookie is never read here (P5).
2. One column-level query:
   ```sql
   SELECT s.id FROM sessions s JOIN users u ON u.id = s.user_id
   WHERE s.id = :sid AND s.user_id = :sub
     AND s.revoked_at IS NULL AND s.expires_at > now()
     AND u.email_verified_at IS NOT NULL
   ```
   No row: 401, one response for every reason.
3. Errors while running the query (D22):

   | Exception | Result |
   |---|---|
   | `OSError` and subclasses, including `ConnectionError` and built-in `TimeoutError` | 503 |
   | `sqlalchemy.exc.TimeoutError` (pool exhausted) | 503 |
   | `sqlalchemy.exc.DBAPIError` with `connection_invalidated` true | 503 |
   | `sqlalchemy.exc.OperationalError`, `sqlalchemy.exc.InterfaceError` | 503 |
   | anything else | propagates to the existing handler: 500 `internal_error` |

   The class list is a hypothesis to be confirmed by fault injection (T4); a
   class found misclassified is corrected before acceptance.

The query does not write. The idle timeout is enforced at refresh (7.1), so
a session can outlive its idle limit by at most one access-token lifetime. A
request already past this check when its session is revoked completes
(one-request window, G.5).

### 5.3 Layer 2: staff authorization

`StaffAccess(min_role)`, used only on staff routes (`/v1/admin/*`), runs after
layer 1:
- Reads the user's membership in the staff organization from the database.
  None: 403 `forbidden` (staff routes are not secret).
- In Step 2.1 every staff role passes (current behavior, inverted for writes
  in Step 2.7); `min_role` exists so 2.7 changes only call sites.
- Never consults token claims; independent of organization membership.
- Replaces `require_staff`.

### 5.4 Layer 3: organization membership and role authorization

`OrgAccess(min_role)`, used only on organization routes (from Step 2.4), runs
after layer 1:
- Reads the membership of `Principal.user_id` in the organization named in
  the URL path, from the database. None: 404 `not_found` (Q3). Role below
  `min_role` (`viewer < member < owner`): 403 `forbidden`. Returns
  `OrgContext(org_id, role)`.
- A staff organization is never reachable through it (404): staff privilege
  comes only from layer 2.
- Never consults token claims. `require_role` is deleted.
- In Step 2.1 no production route uses it; it is tested on a test-only
  application.

Order on a protected route: `AuthCsrfMiddleware` (authentication endpoints
only), layer 1 (401), layer 2 or 3 (403/404), request validation,
idempotency, handler.

### 5.5 `/v1/me`

Built only from the database for the `Principal`: the user, tenant
memberships with their organizations, and the staff membership if any
(contract in 5.10, shape D14).

### 5.6 Sign-in and organization selection

- `IdentityService.login(user_id)`: in one transaction, reads the user with
  `FOR SHARE`, refuses a missing or unverified user (403
  `email_not_verified`), creates the session and its first refresh token,
  commits. It no longer reads memberships.
- `EmailOTPVerify.organization_id` is removed; a client still sending it gets
  422 (`extra="forbid"`).
- Choosing an organization is client state; the organization id travels in
  the URL of organization requests and is checked by layer 3.

### 5.7 Email verification

- Sign-in: unverified account, 403 `email_not_verified`, no session
  (unchanged).
- Refresh: unverified owner, session revoked, 401, cookie cleared (unchanged
  rule).
- Every authenticated request: unverified, 401 (layer 1).
- Email change revokes all sessions in the same transaction (5.8, D23).

### 5.8 Revocation paths

All revocations are single transactions (P9). Lock order is in 9.2. Every
revocation also clears the recovery columns of the session's refresh tokens
(7.3) in the same transaction.

| Event | Transaction | Effect |
|---|---|---|
| Logout (one session) | Cookie hash looked up in `refresh_tokens` (used or unused). Found: `SELECT ... FROM sessions WHERE id = :sid FOR UPDATE`; `UPDATE sessions SET revoked_at = now(), revoke_reason = 'logout' WHERE id = :sid AND revoked_at IS NULL`; commit. Not found or no cookie: nothing to revoke. Always 204 with the clearing cookie | 401 on the next request of that session |
| Logout everywhere (D15) | `SELECT ... FROM users WHERE id = :u FOR UPDATE`; `UPDATE sessions ... reason 'logout_all' WHERE user_id = :u AND revoked_at IS NULL`; commit | 401 on every browser |
| User deleted | `DELETE FROM users`; sessions and tokens by `ON DELETE CASCADE` in the same statement | 401 |
| Email changed, only through `IdentityService.change_email` (D23) | `SELECT ... FROM users WHERE id = :u FOR UPDATE`; `UPDATE users SET email, email_verified_at = NULL`; `UPDATE sessions ... reason 'email_changed' WHERE user_id = :u AND revoked_at IS NULL`; commit | 401 |
| Confirmed refresh reuse, idle timeout, unverified owner at refresh | inside the rotation transaction (7.2), one session only | 401 |
| Absolute expiry | condition in every check | 401 |
| Membership removed or role changed | nothing to revoke: layer 3 reads per request | next organization request |
| Staff membership removed or demoted | nothing to revoke: layer 2 reads per request | next staff request |

Logout with a **used** token revokes its session: whoever presents a token
that belonged to the session may end it. This cannot be abused to extend
anything, and a thief who presents a stolen used token to logout only ends
the session sooner.

`UserRepository.update_user` stops accepting `email`, so no path changes an
email without revoking sessions.

### 5.9 Error responses

Shape unchanged: `{code, message, details, request_id}`.

| Situation | Status | `code` | Notes |
|---|---|---|---|
| Layer 1 failure (no, invalid, expired or foreign token; revoked, expired or unknown session; deleted or unverified user) | 401 | `unauthorized` | `WWW-Authenticate: Bearer`; generic message (D16) |
| Refresh failure (missing, unknown, used or expired cookie; revoked session) | 401 | `unauthorized` | `WWW-Authenticate: Bearer`; cookie cleared |
| `AuthCsrfMiddleware` refusal | 403 | `csrf_rejected` | cookie not cleared; `Cache-Control: no-store` |
| Sign-in with unverified email | 403 | `email_not_verified` | unchanged |
| Layer 2: not staff | 403 | `forbidden` | |
| Layer 3: not a member | 404 | `not_found` | |
| Layer 3: insufficient role | 403 | `forbidden` | |
| Database connectivity failure in layer 1, refresh or logout | 503 | `service_unavailable` | no `WWW-Authenticate`; no `Set-Cookie` (the cookie is kept, T23) |
| Other database or programming error | 500 | `internal_error` | existing handler |
| Rate limited | 429 | `rate_limited` | unchanged |

### 5.10 HTTP contract

Every request to the authentication endpoints is sent as described in 6.5
and must pass `AuthCsrfMiddleware` (6.4). Token responses carry
`Cache-Control: no-store`.

| Endpoint | Limit | Request | Success | Errors |
|---|---|---|---|---|
| `POST /v1/auth/email/otp/request` | 3/min | `{"email"}` | 202 (unchanged) | 403 `csrf_rejected`, 422, 429, 503 |
| `POST /v1/auth/email/otp/verify` | 5/min | `{"email", "code"}` | 200 `{"access_token", "token_type": "bearer", "expires_in": 900}` and the cookie | 401, 404 `registration_required`, 403 `email_not_verified`, 403 `csrf_rejected`, 422, 429, 503 |
| `POST /v1/auth/register` | 5/min | `{"email", "name", "phone"?, "code"}` | 201, as verify | 401, 409, 403 `csrf_rejected`, 422, 429, 503 |
| `POST /v1/auth/refresh` | 10/min per refresh-token hash and 120/min per IP (D26) | no body; cookie | 200, as verify, new cookie; a retry within the recovery window returns the **same** successor cookie (7.3) | 401 (cookie cleared), 403 `csrf_rejected`, 409 `refresh_superseded` (no `Set-Cookie`; 7.5), 429 (cookie kept), 503 (cookie kept) |
| `POST /v1/auth/logout` | 20/min per IP | no body; cookie if any | 204, cookie cleared; the session of the presented token is revoked even if the token is used (5.8) | 403 `csrf_rejected`, 429, 503 (cookie kept) |
| `POST /v1/auth/logout-all` (D15) | 5/min | no body; bearer | 204, cookie cleared | 401, 403 `csrf_rejected`, 429, 503 |
| `GET /v1/me` | none | bearer | 200, `Cache-Control: no-store`, body below | 401, 503 |

```json
{
  "user": {"id": "...", "name": "...", "email": "...", "phone": null},
  "memberships": [
    {"organization": {"id": "...", "name": "...", "type": "buyer",
                      "verified": false},
     "role": "owner"}
  ],
  "staff": {"role": "member"}
}
```

`memberships` lists tenant organizations only, ordered by membership creation
time then organization id; `staff` is `null` unless the user is staff.

Removed: refresh tokens in bodies, `RefreshRequest`, `LogoutRequest`,
`organization_id` at sign-in, top-level `organization_id` and `role` in
`/me`.

### 5.11 OpenAPI

Added: `AccessTokenResponse` (`access_token`, `token_type`, `expires_in`),
the `/me` schema, `logout-all`, the `X-Packly-CSRF` header and the 403
`csrf_rejected` response on authentication endpoints (through
`openapi_extra`, because the middleware is outside routing), the cookie as an
`apiKey` security scheme `in: cookie` on refresh and logout, `Bearer`
elsewhere. The schema is committed as `packly/openapi.json` with a drift test
(T21).

## 6. Cookie and CSRF behavior

### 6.1 Refresh cookie (D2)

One attribute set, built once from settings by a single helper, used for
both creation and deletion.

Creation (production and test):

```
Set-Cookie: __Host-packly_rt=<token>; Max-Age=<seconds>; Path=/; Secure; HttpOnly; SameSite=Strict
```

Deletion (same name, same scope, same attributes, empty value, zero age):

```
Set-Cookie: __Host-packly_rt=""; expires=<now>; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Strict
```

- `HttpOnly`: not readable by JavaScript.
- `__Host-` prefix: the browser accepts the cookie only with `Secure`,
  `Path=/` and no `Domain`, so a sibling subdomain cannot plant or overwrite
  it (cookie tossing). Without `Secure`, the browser also refuses the
  deletion cookie and keeps the old one; Starlette's `delete_cookie`
  defaults must therefore never be used directly.
- `SameSite=Strict`: never sent on a request initiated by another site.
- No `Domain`: host-only.
- `Max-Age`: remaining life of the refresh token (7.1).
- The cookie is read only by the refresh and logout handlers (P5).

This changes approved decision O1, whose cookie path was `/v1/auth`: the
`__Host-` prefix requires `Path=/`. Path is not a security boundary in
browsers; its only effect is which requests carry the cookie, and no other
handler reads it. The alternative that keeps O1 exactly is
`__Secure-packly_rt; Path=/v1/auth`, which loses the cookie-tossing
protection (D2).

### 6.2 Development, test and production

| | Production | Development (Vite) | Test (pytest) |
|---|---|---|---|
| Browser origin | `https://<app host>` | `http://localhost:5173` | none (httpx) |
| API reached through | reverse proxy, same origin | Vite proxy `/v1` to `127.0.0.1:8000`, same origin | ASGI transport |
| `AUTH_COOKIE_SECURE` | `true`; startup refuses `false` | `true` or `false` | `true` |
| Cookie name | `__Host-packly_rt` | `__Host-packly_rt` when secure, `packly_rt` when not | `__Host-packly_rt` |
| `AUTH_ALLOWED_ORIGINS` | the app origin, `https://` only | `http://localhost:5173` | `https://test` |

- `packly_rt` exists only with `AUTH_COOKIE_SECURE=false`, which only
  `APP_ENV=development` accepts. Its creation and deletion use the same
  attribute set without `Secure` (6.1 rule applies).
- Production origins: `https://`, no path, query, fragment, wildcard or
  `null`; values never echoed in configuration errors.
- Whether every browser accepts `Secure` cookies on `http://localhost` is
  **(unverified)**; the insecure option exists so development works anyway.
- Cookie tests use an `https://test` client (1.1).

### 6.3 CSRF threat model

The only credential a browser attaches automatically is the refresh cookie;
the access token travels in an `Authorization` header that browsers never add
on their own.

| Endpoint | Reads cookie | Sets or clears cookie | Attack without a guard |
|---|---|---|---|
| refresh | yes | sets | forced rotation racing the real client into reuse detection (forced sign-out) |
| logout | yes | clears | forced sign-out |
| otp/verify | no | sets | login CSRF: the victim is signed into the attacker's account |
| register | no | sets | same, with a new account |
| logout-all | no (bearer) | clears | none |
| otp/request | no | no | none beyond what an attacker can do directly |

Attackers: another site (blocked by SameSite, the Origin check and the custom
header); a same-site sibling origin, such as another subdomain or another
port on the same host (SameSite does not apply; the Origin check and the
custom header block it); a browser ignoring SameSite (Origin and header
block it); XSS on our origin (no CSRF defense applies, G.1).

### 6.4 `AuthCsrfMiddleware` (D8, D20)

The only CSRF guard. A pure ASGI middleware, in the style of
`RequestIdMiddleware`.

**Guarded requests (D8):** every HTTP request whose path (`scope["path"]`,
the percent-decoded path routing uses) is `/v1/auth` or starts with
`/v1/auth/`, and whose method is not `GET`, `HEAD` or `OPTIONS`. Today these
are the six `POST` endpoints of 5.10; any future method or route under the
prefix is guarded automatically.

**Checks, reading only `scope["headers"]` (the body is never received):**
1. Exactly one `Origin` header, equal to an entry of `AUTH_ALLOWED_ORIGINS`
   (exact comparison after lower-casing scheme and host and dropping a
   default port). Missing, repeated, `null` or any other value: refuse.
2. Exactly one `X-Packly-CSRF` header with value `1`. Otherwise: refuse.

**Refusal:** the middleware sends the 403 `csrf_rejected` response itself
(standard error shape, `request_id` from `scope["state"]`,
`Cache-Control: no-store`), never calls `receive`, and logs per 10.1.

**Placement and registration order:** Starlette inserts each
`add_middleware` call at the front of the stack, so the last one registered
runs first. In `main.py`, `app.add_middleware(AuthCsrfMiddleware)` is called
**before** the existing access-log and `RequestIdMiddleware` registrations.
Execution order on every request: `RequestIdMiddleware`, then the access-log
middleware, then `AuthCsrfMiddleware`, then Starlette's exception middleware
and the router. So the request id exists, a refusal is still access-logged,
and the guard runs before routing, body reading, JSON parsing, dependencies,
rate limiting, and any database, Redis or email access. T13 asserts the order
from `app.user_middleware` and that every refusal's body `request_id` equals
its `X-Request-ID` response header.

**Why not a FastAPI dependency or a custom `APIRoute`:** FastAPI parses JSON
before dependencies (1.1), so a dependency cannot turn "bad Origin with
malformed JSON" into a 403, and its position among other dependencies is a
convention that edits can break. A custom `APIRoute` covers only the routers
that use it.

**Body type after the guard:** endpoints with a body accept only
`application/json` (FastAPI default; pinned by T22). Refresh and logout take
no body.

### 6.5 Origin, request mode and Referrer-Policy

Fetch Standard (1.1): for a request whose method is not GET or HEAD, if the
mode is **not** `"cors"`, the referrer policy can replace the Origin with
`null` (`no-referrer` always; `no-referrer-when-downgrade`, `strict-origin`
and `strict-origin-when-cross-origin` on an HTTPS-to-HTTP request;
`same-origin` for a cross-origin request). If the mode **is** `"cors"`, the
real origin is sent whatever the referrer policy. `fetch(url)` with a string
URL defaults to mode `"cors"`, also for same-origin URLs. Requests in
`"same-origin"` or `"no-cors"` mode and HTML form submissions are subject to
the referrer-policy rules.

Frontend rules:
- Every API request is `fetch(urlString, { mode: "cors", credentials:
  "same-origin", ... })`, with `mode: "cors"` written explicitly.
- No HTML form posts to `/v1/auth/*`.
- `Referrer-Policy: strict-origin-when-cross-origin` is recommended for
  privacy; the guard does not depend on it.
- `Referer` is never used by the guard; `Origin` is required.

Browser tests BT1 to BT5 (section 12) confirm this in Chromium, Firefox and
WebKit; until they pass, the browser behavior is **(unverified)**.

### 6.6 CSRF token (D7)

Not added. Every guarded request must carry an exact allowed `Origin` (a page
cannot forge it in a browser) and a custom header (not sendable cross-origin
without a preflight the API never approves), and the cookie is
`SameSite=Strict`. A synchronizer or double-submit token would add a check
against the same attacker plus a stateful component that XSS reads anyway.
A token becomes necessary if an endpoint accepts form posts, the guard
accepts requests without `Origin`, the API grants credentialed CORS to
another origin, or the cookie starts authenticating other endpoints.

### 6.7 CORS (D10)

No `CORSMiddleware`: one origin in production, the Vite proxy in
development. Without it the API sends no `Access-Control-Allow-*` header and
browsers deny every cross-origin read and preflight. A future split origin
would need explicit origins, `allow_credentials=True`, explicit methods and
headers, and never `allow_origins=["*"]` (1.1).

### 6.8 Deployment assumptions (unverified until hosting exists)

1. One public HTTPS origin serves the frontend and routes `/v1/*` to the
   API; nothing else is served on it.
2. The proxy terminates TLS, sends HSTS, overwrites `X-Forwarded-For` and
   `X-Forwarded-Proto`; `FORWARDED_ALLOW_IPS` lists only the proxy.
3. Allowed origins come from configuration, never from `Host`.
4. The frontend has a strict Content-Security-Policy (Step 2.2).
5. Hosting and the registrable domain are not chosen yet.

## 7. Refresh rotation and concurrency

### 7.1 Lifetimes (D5)

- Session: absolute end `created_at + SESSION_ABSOLUTE_DAYS` (30).
- Each refresh token: `min(now + SESSION_IDLE_DAYS, session.expires_at)`
  (idle 7).
- Rotation never extends the absolute end; a recovery replay (7.3) extends
  nothing.
- Token format unchanged: `secrets.token_urlsafe(48)` (384 random bits),
  stored as SHA-256 hex, looked up through a unique index.
- Recovery window: `SESSION_REFRESH_RECOVERY_SECONDS`, default 30 s (D25).
  Values from 5 to 30 are accepted; anything above 30, zero, negative or
  non-integer makes startup fail, so configuration can only shorten the
  window, never weaken it.

### 7.2 Rotation transaction

Transaction rules (column reads, Core writes, READ COMMITTED, lock order) are
defined in 9.2. `T` is the presented token, `S` its successor.

```
h = sha256(cookie)

1. SELECT id, session_id FROM refresh_tokens WHERE token_hash = :h
      -- no lock; not found: 401, clear cookie
2. SELECT id, user_id, expires_at, revoked_at FROM sessions
      WHERE id = :session_id FOR UPDATE
      -- lock 1: waits for any concurrent rotation, replay, logout or
      -- email change of this session
3. session revoked or expires_at <= now(): 401, clear cookie
3a. UPDATE refresh_tokens SET recovery_* = NULL
      WHERE session_id = :session_id AND recovery_expires_at <= now()
      -- expired recovery data is erased before any decision (7.3, cleanup)
4. SELECT used_at, expires_at FROM refresh_tokens
      WHERE id = :T FOR UPDATE
      -- lock 2; a new statement after lock 1 was granted, so it sees every
      -- change committed before it started, including a concurrent used_at
5. used_at IS NOT NULL: go to the recovery decision (7.3). It either
      answers with the same successor (replay), answers 409
      refresh_superseded (7.5: S already used and now < T.used_at + window;
      ROLLBACK, no write, cookie untouched), or confirms reuse:
      UPDATE sessions SET revoked_at = now(), revoke_reason = 'refresh_reuse'
        WHERE id = :session_id AND revoked_at IS NULL;
      clear the session's recovery columns; COMMIT; log per 10.1;
      401, clear cookie
6. T expires_at <= now(): revoke ('idle_timeout'), COMMIT, 401, clear cookie
7. SELECT email_verified_at FROM users WHERE id = :user_id
      -- plain read, no lock (lock order, 9.2)
      missing or NULL: revoke ('email_unverified'), COMMIT, 401, clear cookie
8. UPDATE refresh_tokens
      SET used_at = now(), recovery_ciphertext = NULL,
          recovery_nonce = NULL, recovery_expires_at = NULL
      WHERE id = :T AND used_at IS NULL RETURNING id
      -- exactly one row required; zero rows: handle as step 5.
      -- Clearing T's own recovery columns ends the recovery of T's parent.
9. S = token_urlsafe(48); S.id = uuid4(); E = now + window (D25)
   C = seal(T, S, session_id, T.id, S.id, E)            (7.3, version 1)
   INSERT INTO refresh_tokens (id = S.id, session_id, parent_id = :T,
        token_hash = sha256(S), expires_at,
        recovery_ciphertext = C.ciphertext, recovery_nonce = C.nonce,
        recovery_expires_at = E, recovery_version = 1)
      -- allowed by the partial unique index only because step 8 succeeded
10. UPDATE sessions SET last_refreshed_at = now() WHERE id = :session_id
11. COMMIT; access token with the same sid; Set-Cookie S
```

Three independent safeguards make a stale read harmless: the post-lock
re-read (step 4), the conditional update (step 8, re-evaluated by PostgreSQL
against the newest committed row version under READ COMMITTED), and the
partial unique index (step 9). A second concurrent presentation of `T` waits
at step 2 and sees `used_at` at step 4; it then takes the recovery decision
(7.3) instead of rotating again. Proven by T8 and T30.

### 7.3 Idempotent refresh recovery (D4, D19, D24, D25)

**Problem.** The server commits a rotation `T → S`, but the response never
reaches the browser: a connection drop after the commit, a proxy timeout, a
reload or navigation while the refresh is in flight, or a tab closed during
the request **(unverified per browser, BT9)**. The browser keeps `T`. Because
the frontend refreshes on every page load, this is not rare enough to answer
with a forced email-code sign-in.

**Rule.** A presentation of `T` after `T` was rotated is a **retry of the same
refresh operation**, and gets the **same rotation result**, when all of the
following hold at the moment of the decision (inside locks 1 and 2):
1. the session is live (step 3 already passed);
2. `T` has exactly one successor `S` (`S.parent_id = T`);
3. `S.used_at IS NULL` (nobody has moved the chain on);
4. `S.recovery_expires_at > now()` (inside the window);
5. `open(S.recovery_ciphertext)` with `T` succeeds, and `sha256(result)`
   equals `S.token_hash`.

Then the server performs **no rotation and no write**: it answers 200 with
`Set-Cookie: S` (same value, `Max-Age` from `S.expires_at`) and a newly
signed access token for the same `sid`. Access tokens are never stored, so
the access token is a fresh one; the rotation state (which refresh token is
current, the session, all expiries) is identical. A retry of a retry inside
the window gets `S` again. Any condition failing means **confirmed reuse**:
step 5 of 7.2 revokes the session (D3), **with one exception since Revision
5:** when condition 3 alone decides (`S` exists and is already used) and the
presented token's own window is still open, the answer is 409
`refresh_superseded` (7.5).

**Storage (no plaintext successor).** `S` is stored only as:
- `token_hash = sha256(S)` (as every token), and
- `recovery_ciphertext`, `recovery_nonce`, `recovery_expires_at`,
  `recovery_version`, present only while `S` is unused and its window has not
  been cleaned up.

**Sealing, version 1** (D24, PyCA `cryptography`; no primitive is built by
hand). Byte strings below are ASCII; `||` is concatenation; ids are the
16-byte big-endian UUID values; `E` is `recovery_expires_at` as a signed
64-bit big-endian count of microseconds since the Unix epoch (UTC).

```
# 1. Server pepper: domain-separated from the JWT signing use of the secret.
P = HKDF(hash = SHA-256, length = 32,
         salt = "packly/refresh-recovery/pepper-salt/v1",
         info = "packly/refresh-recovery/pepper/v1")
      .derive(JWT_SECRET_KEY as UTF-8)

# 2. Per-successor key: the parent token is the input key material,
#    the pepper is the salt, and the ids bind it to exactly one successor.
K = HKDF(hash = SHA-256, length = 32,
         salt = P,
         info = "packly/refresh-recovery/key/v1" || session_id
                || parent_id || successor_id)
      .derive(T as UTF-8)

# 3. Authenticated encryption.
nonce = os.urandom(12)                       # CSPRNG, 96 bits
AAD   = "packly/refresh-recovery/aad/v1" || session_id || parent_id
        || successor_id || E
ciphertext = AESGCM(K).encrypt(nonce, S as UTF-8, AAD)   # includes the tag
```

- **Hash and salt strategy:** HKDF with SHA-256 throughout. The pepper uses
  a fixed, versioned salt; the per-successor key uses the pepper as salt, so
  the key depends on both a server secret and the client-held parent token.
- **Domain separation:** every HKDF `info`, the AAD prefix and the pepper
  salt carry a distinct `packly/refresh-recovery/.../v1` label, so no
  derived value can collide with another use of `JWT_SECRET_KEY` or with
  `sha256(T)`.
- **Nonce uniqueness:** each key `K` encrypts exactly one message, because
  a parent has at most one successor (unique `parent_id`, 9.1) and a key's
  info contains the successor id. A key is therefore never used twice, with
  any nonce. The 96-bit nonce from the operating-system CSPRNG adds a second,
  independent guarantee.
- **AAD binding:** the ciphertext authenticates its session, parent,
  successor, expiry and algorithm version. A ciphertext copied to another
  row, or an expiry edited in the database, fails authentication.
- **Version:** `recovery_version` (CHECK `= 1`) selects the construction; a
  future version 2 is added beside it, never in place.
- **No plaintext:** `T` is never stored (only `sha256(T)`); `S` exists only
  as its hash and ciphertext. A database dump alone, or the server secret
  alone, cannot recover `S`.

**Opening.** Only after conditions 1 to 4 of the rule hold. The server
recomputes `P`, `K` and the AAD from the stored ids and expiry and the
presented `T`, decrypts, and compares `sha256(plaintext)` with
`S.token_hash` in constant time. **Any failure** (authentication-tag
failure, wrong length, wrong version, corrupted bytes, hash mismatch) is
treated as **confirmed reuse**: the session is revoked and the client gets
the generic 401. The log event `auth.refresh_reuse` carries only the revoked
session id and the reason `recovery_failed` (10.1); no cryptographic detail
reaches the API response or the log.

**Server-secret change.** Changing `JWT_SECRET_KEY` changes `P`; recoveries
sealed before the change can no longer be opened and become confirmed reuse.
At most one window (30 s) of in-flight recoveries is affected; those users
sign in again. There is no multi-key support (14.5).

**Cleanup.** The recovery columns are set to NULL:
- when `S` is rotated (step 8 of the next rotation);
- by every revocation of the session (5.8), in the same transaction;
- at the start of every refresh of the session (after lock 1), for every
  token of that session whose `recovery_expires_at` has passed;
- by the session-cleanup command (14.4), for expired recovery data of idle
  sessions. Until then such a row is useless: the window check refuses it
  before any decryption, and it cannot be opened without `T`.
- A database CHECK forbids recovery columns on a used token (9.1).

**Concurrency.** Every decision runs under lock 1 (session) and lock 2
(`T`), and reads `S` with `SELECT ... FOR UPDATE` after `T` (parent before
child, 9.2). Two simultaneous retries of `T` both get `S`. A retry of `T`
racing a rotation of `S`: whichever commits first decides; if `S` was rotated
first, the retry is confirmed reuse (the chain moved on, so `T`'s holder is
not the current holder). Replay versus logout: serialized; after logout, 401.

**Security trade-offs (why this needs your approval).**
- **Weaker immediate theft detection inside the window.** Without recovery,
  any second presentation of a used token ends the session at once. With it,
  someone holding `T` who presents it within 30 s after the rotation gets `S`
  instead of triggering revocation. Concretely: a cookie stolen shortly
  before the victim's refresh can be turned into a working successor if used
  within 30 s. Both parties then hold `S`; detection happens when their
  chains diverge (one rotates `S`, the other later presents `S` outside the
  window or after its successor was used), which ends the session. An
  attacker who repeatedly refreshes within 30 s of the victim could stay
  undetected longer; this requires observing the victim's refresh timing.
- **Not stealthy.** Every replay is logged as `auth.refresh_replayed` and
  counted (10.1); an unusual rate is a monitoring signal.
- **No plaintext successor at rest.** Recovering `S` needs `T` and the
  server secret; `T` is not stored anywhere.
- **Bounded.** Replays need a live session, an unused successor and an open
  window; they extend no expiry; the per-token rate limit (D26) caps
  repeated presentations of one token at 10 per minute.
- **Compared with strict detection** (the Revision 3 recommendation): far
  fewer forced sign-ins on lost responses and on racing tabs without Web
  Locks (8.4), at the cost of the 30 s detection gap above.
- **Stated plainly:** anyone holding the old bearer token during the
  recovery window can obtain its successor.
- **Why 30 seconds (D25).** A lost response is retried by the same browser
  within seconds: the frontend retries once after 2 s (8.2), a reload starts
  a refresh at once, and the fallback de-duplication waits at most 5 s.
  30 s covers those with a wide margin, including slow mobile reconnects,
  while halving the exposure of the 60 s first proposed. Shorter windows
  (for example 10 s) would miss reconnects after brief network loss and turn
  them back into forced sign-ins.

**Rejected alternatives.**
- Deriving `S` deterministically from `T` and a server key (no storage):
  a leaked server key plus any one old token would reveal every future token
  of that chain, forever. Encryption limits exposure to open windows.
- Storing `S` in plaintext or encrypted with a server-only key: a database
  dump plus that key would expose every open successor.
- Issuing a fresh successor on retry (Revision 2 option b): a retry would
  perform another rotation, which your D19 direction excludes.

### 7.4 Interleavings

| Interleaving | Outcome |
|---|---|
| Two refreshes with one token, inside the window | second waits on lock 1, sees `used_at`, receives the same successor (replay) |
| A retry of a rotated token after the window | confirmed reuse: session revoked, 401 |
| A retry of `T` after `S` was rotated, inside `T`'s own window | waits on lock 1, sees `S.used_at`, 409 `refresh_superseded`: nothing written, cookie kept (7.5) |
| A retry of `T` after `S` was rotated, after `T`'s window | confirmed reuse: session revoked, 401 |
| Refresh and logout | serialized on the session row; refresh or replay after logout: 401 |
| Email change, then sign-in | sign-in's `FOR SHARE` on `users` waits; it then reads `email_verified_at` NULL and refuses |
| Sign-in, then email change | the email change waits for sign-in to commit; its `UPDATE sessions` then revokes the new session |
| Refresh in progress, then email change | the email change waits on the session row, then revokes (READ COMMITTED re-check); the new access token has the same `sid` and is dead too |
| Email change committed, then refresh or replay | step 3 sees the revoked session: 401 |
| Logout everywhere and email change at once | both lock the `users` row first; they run one after the other, no deadlock |
| Revocation while a request runs | the request completes; the next gets 401 |
| Membership removed during an organization request | the request completes; the next gets 404 |

Proven by T9, T25 and T30 with separate committed connections (the
`db_session` fixture cannot run concurrent requests).

### 7.5 Superseded late presentations (Revision 5, D28)

**Problem (BT10 in WebKit).** Without Web Locks, tab C sends a refresh with
`T0`; its delivery is delayed (about 200 ms was observed) while tab A rotates
`T0 → T1` and tab B rotates `T1 → T2`. When `T0` arrives, its successor `T1`
is already used, so 7.3 condition 3 fails and, before Revision 5, the session
was revoked as confirmed reuse although no token had been stolen. No client
protocol can bound network delivery or cross-tab storage visibility, so this
cannot be closed in the browser alone.

**Rule.** Inside locks 1, 2 and the successor lock, for a presented token `T`
with `T.used_at IS NOT NULL`:
1. the replay of 7.3 is tried first, unchanged (successor unused, window
   open, sealed copy opens with `T`);
2. otherwise, if the successor `S` exists and `S.used_at IS NOT NULL`, and
   `now < T.used_at + SESSION_REFRESH_RECOVERY_SECONDS`:
   - if the user's email is no longer verified: revoke (`email_unverified`),
     401, clear cookie, as on every other refresh path;
   - else: **ROLLBACK** (this also undoes the step 3a cleanup), log
     `auth.refresh_superseded`, answer **409 `refresh_superseded`** with
     `Cache-Control: no-store` and **no `Set-Cookie`** (neither a token nor a
     clearing one);
3. otherwise: confirmed reuse, exactly as before (revoke, 401, clear cookie).

**Properties.**
- **Nothing is issued.** The 409 contains no token; an attacker holding an
  old token gains no session from it.
- **Nothing is written.** No row changes, so a 409 cannot change the outcome
  of any later request.
- **The window is never extended.** It is anchored at `T.used_at`, which is
  written once (`mark_used` only sets it while NULL) and is the moment of
  `T`'s own rotation, so it ends exactly when the recovery window of `T`'s
  successor would have ended. Repeated presentations of `T` do not move it.
  The length is read from the current configuration (5 to 30 s, D25); a
  configuration change applies to windows already running.
- **Every earlier check still wins:** unknown token, ended, revoked or expired
  session (steps 1 to 3) answer 401 first. Tampered or unopenable sealed data
  exists only on an **unused** successor (`no_recovery_when_used` CHECK), so
  that case never reaches this branch and stays confirmed reuse (T27).
  `reuse_no_successor` and `reuse_window_closed` stay confirmed reuse.
- **Lock order and isolation are unchanged** (session row, token row,
  successor row; READ COMMITTED, 9.2). The 409 path holds its locks only for
  its reads.
- **Rate limits apply first:** a 409 spends the token's and the IP's budget
  (D26) like any refresh.
- Clocks: `now` and `used_at` both come from the application clock. Clock
  skew between application instances shortens or lengthens the window by the
  skew; this is not bounded by this design.

**Accepted trade-off (D28).** If an attacker holding a copy of `T` rotates
the chain at least twice before the legitimate client next refreshes, the
legitimate client's `T` is answered 409 instead of revoking the session.
Its retries carry the same stale cookie and keep getting 409 until `T`'s
window ends, then the next presentation is confirmed reuse and the session
is revoked. **Reuse detection is therefore delayed by at most the configured
window (30 s by default) in this specific consumed-successor case.** The 409
also tells the holder of an old token that the session was refreshed within
the window. In exchange, presenting an old token inside its window can no
longer force a legitimate user to sign in again. This is not absolute replay
prevention: it narrows false positives inside the window only.

**What remains unsolved.** A delay longer than the window still ends the
session (fails closed). The out-of-order replay case of 8.4 is unchanged.

**Frontend.** 8.2: a 409 `refresh_superseded` is retried at most twice inside
the same coordination, each retry a new request carrying whatever cookie the
browser holds at that moment, then reported as transient. Never a sign-out.
Older frontends treat an unknown 409 as transient (no sign-out).

Proven by `tests/identity/test_refresh_superseded.py`, the 7.5 cases in
`test_sessions_concurrency.py` and `test_auth_ratelimit.py`, and BT10b.

## 8. Frontend cross-tab contract

### 8.1 Rules

- The access token lives only in memory, per tab: never `localStorage`,
  `sessionStorage`, IndexedDB or a readable cookie.
- **Every tab obtains its own access token from its own refresh response.**
  A tab never assumes it holds a valid token because another tab refreshed,
  and tokens are never passed between tabs.
- Refresh coordination (D21): the Web Lock `packly-auth-refresh` when the
  browser has Web Locks; otherwise the fallback in 8.4. **No user is blocked
  because Web Locks is missing.** Correctness never depends on the lock: the
  server answers a racing retry idempotently (7.3). The lock only removes
  redundant refreshes and the out-of-order case described in 8.4.
- Because the session id is stable, one tab's rotation does not invalidate
  other tabs' access tokens; each tab refreshes about once per access-token
  lifetime.
- Cross-tab signals carry only `{type, at}` with `type` in `signed_out`,
  `refresh_started`, `refresh_finished`: no token, no identifier. Channel:
  `BroadcastChannel("packly-auth")`, or, where it is missing, `storage` events
  on the `localStorage` key `packly-auth-signal` (a signal value, never a
  token).
- The frontend never reads, writes or deletes the cookie; it learns whether a
  session exists only by calling refresh.

### 8.2 Refresh algorithm (per tab)

State: `accessToken`, `accessTokenExpiresAt`, `refreshPromise`.

```
function refreshAccessToken():
    if refreshPromise: return refreshPromise          // join this tab's refresh
    refreshPromise = coordinate(doRefresh)            // 8.4 chooses the mode
        .catch(() => ({ kind: "transient" }))         // lock wait timed out
        .finally(() => { refreshPromise = null })
    return refreshPromise

async function doRefresh():
    // With Web Locks this runs while the lock is held, from before sending
    // until the response is handled. The browser stores Set-Cookie while
    // processing the response headers, before fetch() resolves, so the next
    // holder sends the rotated cookie (confirmed by BT6).
    let res
    try {
        res = await fetch("/v1/auth/refresh", {
            method: "POST", mode: "cors", credentials: "same-origin",
            cache: "no-store", headers: { "X-Packly-CSRF": "1" },
        })                                       // never aborted (7.3)
    } catch {
        return { kind: "transient" }             // the server may have rotated;
    }                                            // a retry within 30 s replays
    if (res.status === 200) {
        const body = await res.json()
        accessToken = body.access_token
        accessTokenExpiresAt = now() + body.expires_in * 1000
        return { kind: "ok" }
    }
    if (res.status === 401) {
        accessToken = null
        signal({ type: "signed_out" })
        return { kind: "signed_out" }
    }
    if (res.status === 403) return { kind: "bug" }   // csrf_rejected
    if (res.status === 409 && code === "refresh_superseded")
        return { kind: "superseded" }                 // 7.5
    return { kind: "transient" }                      // 429, 5xx, other 409
```

Inside the same coordination, `superseded` is retried at most twice, 250 ms
apart; each retry is a new request, so the browser attaches the cookie it
holds at that moment (another tab's response may have set a newer one). The
frontend never reads or sends the cookie itself. After the second retry the
result is `transient`, never `signed_out` (Revision 5).

- A sent refresh is never aborted by the client. The lock wait has a 30 s
  timeout that aborts only the wait.
- After a `transient` network failure the tab retries the refresh once,
  after 2 s, so that a lost response is recovered inside the 30 s window
  (7.3). No other automatic retry; a second `transient` keeps the user signed
  in and shows a retry message.

### 8.3 API requests (per tab)

```
async function api(request):
    if !accessToken or accessTokenExpiresAt - now() < 30 s:
        r = await refreshAccessToken()
        if r.kind != "ok": return handle(r)
    tokenUsed = accessToken
    res = await send(request, tokenUsed)
    if res.status != 401: return res
    if accessToken != tokenUsed:              // THIS tab refreshed meanwhile
        return send(request, accessToken)     // one retry, no new refresh
    r = await refreshAccessToken()
    if r.kind != "ok": return handle(r)
    return send(request, accessToken)         // exactly one retry
```

`handle`: `signed_out` shows a sign-in dialog over the current page (state
kept where possible, message "انتهت الجلسة"); `transient` keeps the session
and shows a retry message; `bug` reports an error. 503 is never treated as a
sign-out.

- Start-up: `refreshAccessToken()`; `ok` then `GET /v1/me`; `signed_out`
  shows sign-in; `transient` shows a retry screen.
- Logout: inside `coordinate`, call logout, clear the token, signal
  `signed_out`. A tab receiving `signed_out` clears its token and shows
  sign-in.

### 8.4 Coordination modes (D21)

`coordinate(fn)`:

1. **Web Locks available** (`navigator.locks`): run `fn` inside
   `navigator.locks.request("packly-auth-refresh", { mode: "exclusive",
   signal: AbortSignal.timeout(30_000) }, fn)`. Refreshes of all tabs run
   strictly one after another, including response handling.
2. **Web Locks missing (fallback):**
   - in-tab single flight (as above);
   - best-effort de-duplication: before sending, the tab signals
     `refresh_started`; a tab that saw another tab's `refresh_started` less
     than 5 s ago waits until it sees `refresh_finished` or 5 s pass, adds a
     random delay of 0 to 300 ms, then **performs its own refresh** (it never
     uses another tab's result);
   - after its response, it signals `refresh_finished`.

   Two tabs that still refresh at the same moment present the same cookie;
   the server serializes them and the second receives the same successor
   (7.3). Nobody is signed out.

**Remaining risk of the fallback (secure, not silent).** If responses of
concurrent refreshes arrive out of order, an older replay response can
overwrite a newer cookie in the browser (tab A rotates `T → S`; tab B's
retry of `T` is answered with `S` but delivered late, after tab C already
rotated `S → U`; the browser ends with `S`). The next refresh presents `S`:
inside the window it is answered with `U` (replay); outside the window, for
example 15 minutes later, it is confirmed reuse and the user must sign in
again. This needs three refreshes within one response latency and is reduced
by the de-duplication above. It fails closed (sign-in), never open. It does
not arise with Web Locks, because each refresh's response is handled before
the next one starts.

**Product impact.** Browsers without Web Locks (according to public
compatibility tables, not verified here: before Chrome and Edge 69, Firefox
96, Safari and iOS 15.4) can sign in and use Packly with multiple tabs. They
pay with slightly more refresh traffic and the rare forced sign-in described
above. No browser is refused because of Web Locks. Packly needs a secure
context for the cookie anyway (HTTPS in production, `localhost` in
development).

**`BroadcastChannel` missing:** signals go through `storage` events instead;
if both are missing, other tabs learn about a sign-out at their next request
(401, then refresh 401).

## 9. Database schema and transaction rules

### 9.1 Schema (D1, D18)

`sessions` after the migration:

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | standard-library `uuid4`, set by the application (the model overrides `IdMixin`'s `uuid7`) |
| `user_id` | uuid NOT NULL, FK `users` ON DELETE CASCADE | `ix_sessions_user_id` kept |
| `expires_at` | timestamptz NOT NULL | absolute end (meaning changes) |
| `last_refreshed_at` | timestamptz NOT NULL DEFAULT now() | new |
| `revoked_at` | timestamptz NULL | existing |
| `revoke_reason` | varchar(32) NULL | new; CHECK in (`logout`, `logout_all`, `refresh_reuse`, `idle_timeout`, `email_changed`, `email_unverified`, `migration`) |
| `created_at`, `updated_at` | timestamptz | existing |
| removed | `refresh_token_hash` with `uq_sessions_refresh_token_hash`; `organization_id` with its FK | |

CHECK `(revoked_at IS NULL) = (revoke_reason IS NULL)`.

`refresh_tokens` (new):

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | `uuid4` |
| `session_id` | uuid NOT NULL, FK `sessions` ON DELETE CASCADE | index `ix_refresh_tokens_session_id` |
| `token_hash` | varchar(64) NOT NULL | unique `uq_refresh_tokens_token_hash` |
| `expires_at` | timestamptz NOT NULL | |
| `used_at` | timestamptz NULL | |
| `parent_id` | uuid NULL, FK `refresh_tokens` ON DELETE CASCADE | the token this one replaced; NULL for a session's first token; unique `uq_refresh_tokens_parent_id` (one successor per token) |
| `recovery_ciphertext` | bytea NULL | AES-256-GCM ciphertext of this token, sealed with the parent's token (7.3) |
| `recovery_nonce` | bytea NULL | 12 bytes |
| `recovery_expires_at` | timestamptz NULL | end of the recovery window |
| `recovery_version` | smallint NULL | sealing construction version; CHECK `= 1` |
| `created_at`, `updated_at` | timestamptz | |

Partial unique index `uq_refresh_tokens_one_active ON refresh_tokens
(session_id) WHERE used_at IS NULL`.

CHECKs:
- `(recovery_ciphertext IS NULL) = (recovery_nonce IS NULL)`,
  `(recovery_ciphertext IS NULL) = (recovery_expires_at IS NULL)` and
  `(recovery_ciphertext IS NULL) = (recovery_version IS NULL)`;
- `used_at IS NULL OR recovery_ciphertext IS NULL` (no recovery data on a
  used token);
- `octet_length(recovery_nonce) = 12`.

No column ever holds a refresh token in plaintext.

Why UUID4 (D18): Python 3.13.9 has no standard-library `uuid7`; nothing about
sessions needs time-ordered ids; a `sid` travels inside every access token,
and UUID7 would reveal the sign-in time and carry 74 random bits instead of
122. Other tables keep `uuid7` from `uuid6`.

Why a separate token table (D1): a stable `sid` across rotations, revocation
of one browser's session, reuse detection scoped to one session, and an
absolute lifetime stored once.

Growth: about one token row per 15 minutes of active use; cleanup in 14.4.

### 9.2 Transaction rules

1. **No ORM entities in session and token transactions.** Rotation,
   revocation and the per-request check read with column selects (plain
   rows, not tracked by the identity map). Any future entity read in these
   transactions must use `.execution_options(populate_existing=True)`.
2. **Core writes.** `update()` and `insert()` statements with
   `execution_options(synchronize_session=False)`; `RETURNING` where a row
   count decides the outcome.
3. **Isolation: READ COMMITTED**, the PostgreSQL default (nothing in
   `core/db.py` changes it). Under REPEATABLE READ step 4 of 7.2 would read
   an old snapshot and step 8 would fail with a serialization error. The
   rotation asserts the level (T10).
4. **Global lock order: `users` row, then `sessions` rows, then
   `refresh_tokens` rows.**

   | Path | Locks, in order |
   |---|---|
   | Sign-in | `users` FOR SHARE; inserts new session and token rows |
   | Refresh and recovery replay | `sessions` FOR UPDATE, then the presented token FOR UPDATE, then its successor FOR UPDATE (parent before child); `users` read without a lock |
   | Logout (one session), reuse, idle, unverified revocation | `sessions` (one row, FOR UPDATE or UPDATE) |
   | **Bulk revocation** (logout everywhere, email change) | `users` FOR UPDATE **first**, then `sessions` (UPDATE of all the user's live rows) |
   | User deletion | `users` (DELETE) with cascade |

   Bulk revocations always take the user row first, so two of them for one
   user (for example logout everywhere and an email change) run one after
   the other instead of locking session rows in different orders. Single
   session paths never wait on `users` while holding a session lock.

5. **One transaction per revocation** (5.8), committed before the response;
   it also clears the recovery columns of the session's tokens.
6. **Id generation**: `uuid.uuid4()` for both tables (T11).

## 10. Security review and residual risks

### 10.1 Logging policy (authoritative; D17)

- Never logged: `Authorization`, `Cookie` and `Set-Cookie` headers; access or
  refresh tokens and their hashes; OTP codes; email addresses; bodies of
  authentication requests; `jti`; user ids; live session ids; the value of a
  rejected `Origin`.
- Routine events (`auth.signed_in`, `auth.refreshed`, `auth.logged_out`)
  carry no identifiers; the request id links them to the access log.
- Security events may carry a **session id only after that session has been
  revoked**: `auth.refresh_reuse` (warning; session id),
  `auth.session_revoked` (session id, reason). An operator maps a session id
  to its user in the database.
- `auth.refresh_replayed` (info): a recovery replay (7.3). The session is
  live, so no identifier; the request id only. Its rate is monitored.
- `auth.refresh_superseded` (info): a 409 of 7.5. The session is live, so no
  identifier; the request id only. A sustained rate for one client is a
  signal worth investigating (a stale cookie, or a chain moved on by someone
  else).
- `auth.csrf_rejected` (warning): route and reason (`origin_missing`,
  `origin_mismatch`, `origin_duplicate`, `header_missing`,
  `header_invalid`); no identifiers, no Origin value.
- `auth.unavailable` (warning): exception type only.
- Per-request 401s are not logged.
- Audit events (Step 2.3) will record session creation and revocation in the
  database.

### 10.2 Token theft and replay

| Stolen | Attacker gets | Ends when |
|---|---|---|
| Access token | API access for at most 15 min | expiry or any revocation of the session |
| Refresh cookie | a running session | the legitimate client's next refresh after the attacker's (reuse), logout everywhere, absolute expiry |
| A used refresh token, presented within 30 s of its rotation while its successor is unused | the successor (recovery replay, 7.3): a shared session | the first divergence of the two chains (confirmed reuse), logout everywhere, absolute expiry |
| A used refresh token whose successor is also used, presented within the window of its own rotation | nothing (409, 7.5); the session is not revoked by this presentation | the first presentation after that window (confirmed reuse), logout everywhere, absolute expiry |
| A used refresh token, any other time | nothing; presenting it ends the session | immediately |
| JWT signing key | tokens for any `sub` and `sid`, usable only with a live session id of that user | key change (G.9) |

### 10.3 Residual risks

**G.1 XSS is not solved.** A script on our origin can call refresh (same
origin, can set the custom header) and obtain access tokens while the page is
open. HttpOnly only prevents taking the refresh token away. Defenses are on
the frontend (CSP, no unsafe HTML), specified in Step 2.2.

**G.2 Sibling origins.** SameSite does not apply between same-site origins;
protection rests on the Origin check, the custom header, the absence of CORS
and the `__Host-` prefix. With the D2 alternative (`__Secure-`, `Path=/v1/auth`)
a compromised sibling can toss a cookie.

**G.3 Reuse false positives.** A lost refresh response retried after the
30 s window, or the out-of-order case of the fallback mode (8.4), ends the
session and forces an email-code sign-in. Inside the window, recovery (7.3)
prevents it. The cross-tab algorithm (section 8) is not yet verified in
browsers; cross-tab safety is not claimed until BT6 to BT12 pass.

**G.4 Reuse false negatives.** A stolen cookie used while the victim is idle
keeps working until the victim's next refresh, logout everywhere or the
absolute expiry (30 days). No device binding, by choice. The recovery window
adds one more case: a used token presented within 30 s of its rotation joins
the chain instead of ending it (7.3, trade-offs). Since Revision 5 (7.5), a
used token whose successor is also used and that is presented within its own
window is answered 409 instead of ending the session: if an attacker rotated
the chain at least twice before the victim's next refresh, detection is
delayed by at most the configured window.

**G.5 Time-of-check window.** A request authenticated just before a
revocation completes.

**G.6 Database dependency.** Every authenticated request needs PostgreSQL;
an outage is a total outage. A proxy or client must never turn 503 into a
sign-out.

**G.7 Origin depends on the request mode.** Correct while the frontend uses
`mode: "cors"` and no form posts (6.5); a change to `"same-origin"` mode
under a `no-referrer` policy would make sign-in fail (fails closed).
Confirmed only by BT1 to BT5.

**G.8 Proxy misconfiguration.** Forwarded headers and TLS cannot be tested
until hosting exists. Missing TLS fails closed (the `__Host-` cookie is not
stored).

**G.9 Signing key.** HS256, one key, no `kid`. A leaked key lets an attacker
mint tokens, limited to live sessions whose UUID4 ids the attacker would also
need; live session ids are never logged (10.1). Changing the key invalidates
all access tokens at once; clients refresh (refresh tokens are database
records) and nobody is signed out. The procedure is in 14.5.

**G.10 Error classification can be wrong.** An unlisted connectivity
exception gives 500 instead of 503 (the client signs out only on a refresh
401, so no sign-out); a listed programming error would be hidden as 503. T4
fixes the list; the 503 log carries only the exception type (10.1).

**G.11 Logout covers one browser.** Suspected theft needs logout everywhere
(D15).

**G.12 Rate limits** do not stop a distributed attacker; token entropy
(384 bits) does. The per-token refresh limit caps replays of one token; the
per-IP limit caps unknown-cookie floods per address (D26).

**G.13 Test limits.** Row locks need separate committed connections; cookie,
Origin and cross-tab behavior need real browsers (Step 2.2).

**G.14 Not production-ready by itself.** Also required: the 6.8 hosting
checks, CSP, monitoring of reuse, replay and CSRF events, a scheduled session
cleanup (14.4) and the key-change procedure (14.5).

**G.15 Recovery depends on the server secret.** The recovery pepper derives
from `JWT_SECRET_KEY`. Anyone with that key and a database dump can open a
successor only with the parent token too, which is never stored; but with the
key alone an attacker can already mint access tokens (G.9). Changing the key
cancels open recoveries (at most one window of forced sign-ins).

**G.16 New cryptographic dependency.** Recovery uses AES-256-GCM and HKDF
from the PyCA `cryptography` package (D24), a widely used, maintained
library; it adds a compiled dependency to the image and must be kept up to
date.

## 11. Decisions D1–D27

Every decision below was approved by you on 2026-12-05. This table is the
only authoritative definition; other sections refer to it.

| # | Decision | Recommendation | Alternative | Status |
|---|---|---|---|---|
| D1 | Session model and migration timing | `sessions` with a stable `sid` plus `refresh_tokens` (9.1); the session migration is part of Step 2.1 (14.1) | Keep today's table | **Approved** |
| D2 | Refresh cookie | `__Host-packly_rt; Path=/; Secure; HttpOnly; SameSite=Strict`, no `Domain`; `packly_rt` only with Secure off in development; identical attributes for deletion (6.1). Replaces O1's `/v1/auth` path | `__Secure-packly_rt; Path=/v1/auth` | **Approved** |
| D3 | Scope of revocation on confirmed reuse | The affected session only | Every session of the user | **Approved** |
| D4 | Concurrent or repeated refreshes with one token | The server answers a retry inside the recovery window with the same successor, without rotating again (7.3); Web Locks reduce how often this happens (D21) | No server tolerance; client serialization only (Revision 3) | **Approved** |
| D5 | Lifetimes | Absolute 30 days, idle 7 days, access token 15 min | Other values | **Approved** |
| D6 | Access with an unverified email | 401 on every request | Keep access until the token expires | **Approved** |
| D7 | CSRF token in addition to Origin and header | No (6.6) | Double-submit token | **Approved** |
| D8 | Guarded requests | Every request with path `/v1/auth` or under `/v1/auth/` and a method other than `GET`, `HEAD`, `OPTIONS` (6.4) | Only endpoints that read or set the cookie | **Approved** |
| D9 | Refresh token in request bodies | Removed; cookie only | Keep a body mode for native clients | **Approved** |
| D10 | CORS | None; frontend and API on the same origin (6.7, 6.8) | Explicit-origin CORS for a split deployment | **Approved** (condition: same origin) |
| D11 | Existing sessions at upgrade | All revoked; everyone signs in once | Migrate each row | **Approved** |
| D12 | Sessions at downgrade | **The downgrade deletes all session and refresh-token data**; everyone signs in once (14.1) | Refuse the downgrade while sessions exist | **Approved** |
| D13 | `iss` and `aud` claims | Add and require | Omit | **Approved** |
| D14 | `/me` shape | Tenant memberships plus a separate `staff` field (5.10) | One list including the staff organization | **Approved** |
| D15 | `POST /v1/auth/logout-all` | Add in Step 2.1 | Defer | **Approved** |
| D16 | 401 detail | One code `unauthorized`, generic message | Separate codes | **Approved** |
| D17 | Identifiers in logs | The 10.1 policy | Log user and session ids on every event | **Approved** |
| D18 | Session and refresh-token ids | Standard-library `uuid4` (9.1) | `uuid7` from `uuid6` | **Approved** |
| D19 | Lost refresh response | Idempotent recovery (7.3): a retry with the same token inside the window returns the same successor and never creates another; successors stored only as AES-256-GCM ciphertext under an HKDF key from the parent token and a server pepper; every other presentation of a used token is confirmed reuse and revokes that session. **Trade-off: anyone holding the old token during the 30 s window can obtain its successor** (7.3) | Strict detection: every lost response forces an email-code sign-in (Revision 3) | **Approved** |
| D20 | CSRF mechanism | `AuthCsrfMiddleware` only (6.4) | Dependency or custom `APIRoute` | **Approved** |
| D21 | Cross-tab refresh and browser baseline | Web Locks when available; otherwise single flight plus best-effort signalling, with correctness from D19; **no browser refused** (8.4) | Refuse browsers without Web Locks (Revision 3) | **Approved** |
| D22 | Database errors during authentication | Connectivity classes to 503, everything else 500 (5.2) | Every database error to 503 | **Approved** |
| D23 | Email changes | Only `IdentityService.change_email` (5.8) | Keep `update_user(email=...)` | **Approved** |
| D24 | Cryptography for recovery | The maintained PyCA `cryptography` package (AES-256-GCM, HKDF-SHA256) as a runtime dependency; no primitive built by hand | Hand-assembled standard-library construction (rejected) | **Approved** |
| D25 | Recovery window | 30 s (`SESSION_REFRESH_RECOVERY_SECONDS`; only 5 to 30 accepted, so configuration can shorten but never lengthen it; 7.1) | 60 s (larger theft gap) | **Approved** |
| D26 | Refresh rate limits | 10/min per refresh-token hash and 120/min per IP, each enforced atomically and independently; logout 20/min per IP; logout everywhere 5/min per IP (14.4) | Per IP only (Revision 3: 20/min) | **Approved** |
| D28 | Late presentation of a used token whose successor is also used | 409 `refresh_superseded` while `now < T.used_at + window`: nothing issued, written, revoked or set; confirmed reuse after the window (7.5). Accepted: detection delayed by at most the window in that case | Confirmed reuse at once (Revisions 1 to 4); client-side lease coordination only (rejected: cannot bound network delivery) | **Approved 2026-12-06** |
| D27 | End-to-end environment | 14.7: `packly_e2e` database in the existing PostgreSQL container; a separate Redis database number; a launcher that loads the test settings without printing secrets or values | Use the test database and test Redis directly | **Approved** |

## 12. Test strategy and acceptance criteria

### 12.1 Backend tests (Step 2.1; pytest against the test database)

**Test clients.** The default `client` fixture uses `base_url="https://test"`
and sends `Origin: https://test` and `X-Packly-CSRF: 1` on every request, so
existing tests keep exercising the guarded endpoints as a real frontend
would. A separate `bare_client` fixture sends neither header and is used only
by the CSRF rejection tests (T13) and by tests that need a request without
the headers.

| ID | Test | Section |
|---|---|---|
| T1 | Claims exactly 5.1; missing `sid`, wrong `iss`, `aud` or `type`, other key, `alg=none`, expired: 401 | 5.1 |
| T2 | Layer 1: revoked, expired, other user's `sid`, deleted user, unverified user: 401 with `WWW-Authenticate: Bearer`, on `/me` and on a staff route | 5.2 |
| T3 | Cookie alone: for every non-public route in the inventory, a valid refresh cookie without `Authorization` gets 401; cookie with an invalid bearer token, 401 | P5 |
| T4 | Fault injection in layer 1: `OSError`, built-in `TimeoutError`, `sqlalchemy.exc.TimeoutError`, `OperationalError`, `InterfaceError`, `DBAPIError` with `connection_invalidated`: 503 without `WWW-Authenticate`; `ProgrammingError`, `DataError`, `RuntimeError`: 500 | 5.2 |
| T5 | Logout: the access token gets 401 next; exact clearing `Set-Cookie`; repeated logout 204; logout without cookie 204 | 5.8, 6.1 |
| T6 | Logout everywhere: every session of the user ends; other users unaffected | 5.8 |
| T7 | Rotation: new token works; a used token outside the recovery conditions is confirmed reuse; reuse revokes only that session and its access tokens (other sessions of the user live); absolute end not extended; idle limit enforced; the database refuses two unused tokens for one session and a second successor for one parent | 7.1, 7.2, 9.1 |
| T8 | **Stale read, two connections**: connection B looks up `T` (step 1) and also loads the `RefreshTokens` ORM entity, simulating an identity-map copy; connection A locks the session, rotates `T → S` and keeps its transaction open; B starts its refresh and is shown waiting on the lock (`pg_locks` or a bounded wait); A commits; B completes. Expected, **inside the window**: B performed no rotation and answered with the same `S` (replay); the session is live; exactly one token is unused and it is `S`; no row was inserted by B. **Variant with the window closed** (window shortened or `recovery_expires_at` moved into the past by the test): B classified `T` as reused; the session is revoked with `refresh_reuse`; B issued no token | 7.2, 7.3, 9.2 |
| T9 | Interleavings with separate committed connections: refresh and logout; email change before sign-in; sign-in before email change; email change during a refresh; each ends with no live session for an unverified user | 7.4 |
| T10 | The rotation transaction runs at READ COMMITTED (`SHOW transaction_isolation`) | 9.2 |
| T11 | Session and refresh-token ids are UUID version 4 | 9.1 |
| T12 | Exact `Set-Cookie` strings for creation and deletion (production attributes; development name and attributes when insecure); no refresh token in any response body; `Cache-Control: no-store` on token responses | 6.1, 6.2 |
| T13 | `AuthCsrfMiddleware`, with `bare_client`, for every guarded route and for an unknown path and a non-POST method under `/v1/auth`: missing, repeated, `null`, other-origin, scheme, host or port mismatched `Origin`; missing or wrong `X-Packly-CSRF`: 403 `csrf_rejected`. **Invalid Origin with malformed JSON: 403, not 422. Invalid Origin with `text/plain`: 403. Invalid Origin with a large body: 403 and the body is never received (a `receive` spy records no call).** Every refusal has no side effect: a `get_db` override that fails the test if called, Redis and limiter spies with no calls, the test email sender with no message, no `Set-Cookie`. **Every refusal carries a `request_id` equal to its `X-Request-ID` header.** The middleware order in `app.user_middleware` is `RequestIdMiddleware`, access log, `AuthCsrfMiddleware`. An allowed request passes unchanged; `GET`, `HEAD`, `OPTIONS` are not guarded | 6.4 |
| T14 | A cross-origin preflight gets no `Access-Control-Allow-*` header | 6.7 |
| T15 | `/me` from the database: demotion and removal visible at once; staff reported separately | 5.5 |
| T16 | Layer 2: forged claims and staff removal (Step 2.0 tests keep passing); deleted user 401; organization membership grants no staff access | 5.3 |
| T17 | Layer 3 on a test-only app: non-member 404, insufficient role 403, role change applies on the next request, staff organization 404, staff membership grants no organization access | 5.4 |
| T18 | Settings: insecure cookie outside development refused; non-HTTPS, wildcard, `null` or path-bearing origins refused in production; values never echoed; **test-only defaults apply only with `APP_ENV=test`; with `APP_ENV=development` or `production` and the variables unset, startup fails** | 6.2, 14.6 |
| T19 | Captured logs during sign-in, refresh, replay, reuse, logout, CSRF refusal and 503 contain none of the items 10.1 forbids | 10.1 |
| T20 | Migration: rolled-back upgrade and downgrade (as in Phase 1) plus the CI upgrade, downgrade, upgrade and check; the downgrade leaves `sessions` empty | 14.1 |
| T21 | Route inventory updated (`logout-all`); committed OpenAPI with a drift test | 5.11 |
| T22 | After the guard: a body with `text/plain` or no content type from an allowed origin gets 422 (pins `strict_content_type`) | 6.4 |
| T23 | **Refresh-path outage**: fault injection (the T4 connectivity classes) during refresh and during logout gives 503 with no `Set-Cookie` header, so the browser keeps its cookie; the token is still usable afterwards | 5.9 |
| T24 | **Logout semantics**: with an unused token, the session is revoked; with a **used** token, its session is revoked; with an unknown token or no cookie, nothing is revoked; all four answer 204 with the exact clearing cookie | 5.8 |
| T25 | **Bulk revocation lock order** (two connections): logout everywhere and an email change for the same user started at once both complete without a deadlock error; the second one waits on the `users` row (shown via `pg_locks`); all sessions end | 9.2 |
| T26 | Recovery replay: after a rotation `T → S`, presenting `T` inside the window returns `Set-Cookie` with exactly `S`, an access token with the same `sid`, no new `refresh_tokens` row and no change to any expiry; a second retry returns `S` again | 7.3 |
| T27 | Recovery refusals, each confirmed reuse with only that session revoked and the generic 401: window passed; successor already consumed; session revoked before the retry (401, nothing recovered); session past its absolute expiry; ciphertext bytes corrupted; authentication tag altered; stored expiry altered (AAD mismatch); wrong version; a different parent token; server secret changed between sealing and opening. No response body or log line contains cryptographic detail | 7.3 |
| T28 | Recovery storage: no column of any row contains a refresh token or its base64 or hex form; recovery columns are NULL after `S` is rotated, after logout, logout everywhere, confirmed reuse and email change; the database rejects recovery columns on a used token and a nonce of the wrong length | 7.3, 9.1 |
| T29 | Recovery concurrency (two connections): two retries of `T` at once both get `S`; a retry of `T` racing a rotation of `S` gives either the replay (retry first) or confirmed reuse (rotation first), never two successors | 7.3, 7.4 |
| T30 | Two refreshes with one token at once (no prior loss): exactly one rotation; the other answer is the replay of the same successor | 7.2, 7.3 |
| T31 | Sealing: HKDF-SHA256 with the labels of 7.3, AES-256-GCM with a 12-byte CSPRNG nonce and the full AAD; two seals of the same input produce different nonces; opening with any AAD component changed fails | 7.3 |
| T32 | Refresh rate limits, each atomic and independent: the 11th refresh with one token within a minute gets 429 even when the IP is under its limit; the 121st refresh from one IP gets 429 even with fresh cookies; 30 concurrent requests never let either counter exceed its limit; Redis keys contain the token hash, never the token; 429 does not clear the cookie | 14.4 |

### 12.2 Browser tests (Step 2.2 acceptance; Playwright; Chromium, Firefox, WebKit)

Run over HTTPS on localhost with a local self-signed certificate (14.7): the
app at `https://localhost:5443`, a same-site attacker page at
`https://localhost:5444`, and a cross-site attacker page served on
`https://127.0.0.1:5445` (a different site). Whether every engine treats the
self-signed origin as secure for `__Host-` cookies is **(unverified)** and is
checked first by BT0.

| ID | Test |
|---|---|
| BT0 | Sign-in sets `__Host-packly_rt` in every engine (cookie present in the browser context, with `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/`) |
| BT1 | A same-origin `fetch` POST in `"cors"` mode sends `Origin` equal to the app origin under the default policy, `no-referrer` and `same-origin` |
| BT2 | The same request in `"same-origin"` mode under `no-referrer` is refused (documents the mode rule) |
| BT3 | A page on another site posting a form to, or fetching in `no-cors` mode, `/v1/auth/refresh`: cookie not sent, request refused, session unchanged |
| BT4 | A same-site, different-origin page (`https://localhost:5444`): cookie sent, request refused (Origin mismatch, missing header), session unchanged |
| BT5 | A cross-origin `fetch` with `X-Packly-CSRF` triggers a preflight the API does not approve; the POST is never sent |
| BT6 | Two tabs, both access tokens expired (short test lifetime), API calls at the same moment: both succeed, no `auth.refresh_reuse` event, session live |
| BT7 | Five tabs reloaded at once: all signed in, no reuse event |
| BT8 | Logout in tab A: tab B shows sign-in at once; its next request gets 401, then refresh 401 |
| BT9 | A tab closed or reloaded during its refresh: the next refresh within the window is a replay; the session stays live; outcome recorded per engine |
| BT10 | `navigator.locks` removed by the test: two and five tabs refreshing at once all stay signed in (fallback, 8.4); no unsupported-browser page exists |
| BT10b | A refresh carrying `T0` is held in the network until another tab has rotated `T0 → T1 → T2`, then delivered with `T0`: the server answers 409 `refresh_superseded`, the app retries with the browser's current cookie (`T2`) and gets 200, no `auth.refresh_reuse`, no sign-out (7.5) |
| BT11 | `navigator.locks` and `BroadcastChannel` removed: logout in tab A reaches tab B through `storage` events; no token appears in `localStorage` or `sessionStorage` at any time |
| BT12 | Lost response: the test lets the refresh reach the server, then aborts delivery of its response; the app's automatic retry is answered with the same cookie (replay); the user stays signed in |

Cross-tab safety (section 8) and the Origin rules (6.5) are not claimed
until BT0 to BT12 pass.

### 12.3 Characterization tests (Step 2.0) in Step 2.1

| Test | Outcome |
|---|---|
| `test_characterization_access_token_carries_oldest_org_and_role` | Inverted: claims exactly 5.1 (T1) |
| `test_characterization_login_without_memberships_has_no_org_claim` | Folded into T1 |
| `test_characterization_login_into_a_foreign_organization_is_refused` | Deleted with organization selection; replaced by T17's 404 case |
| `test_characterization_me_reports_the_token_role_not_the_database` | Inverted (T15) |
| `test_characterization_refresh_reissues_the_role_claim_from_the_database` | Replaced: role change applies on the next layer-3 request (T17) |
| `test_characterization_refresh_after_removal_silently_drops_the_org` | Replaced: removed member gets 404 from layer 3 (T17) |
| `test_characterization_access_token_survives_logout` | Inverted: 401 (T5) |
| `test_characterization_access_token_survives_loss_of_email_verification` | Inverted: access 401 and sessions revoked through `change_email`; refresh refusal kept (T2, T9) |
| `test_characterization_deleted_users_token` | `/me` 401 kept; `/v1/admin` becomes 401 (T2) |
| Tests registered for Steps 2.3 to 2.7 | Unchanged |

Existing tests updated or removed in Step 2.1:
- `tests/identity/test_auth.py`: `test_me_returns_user_and_role`,
  `test_wrong_role_is_403`, `test_me_expired_token_is_401`,
  `test_refresh_rotates_tokens`,
  `test_reused_refresh_token_is_401_and_revokes_family` (reuse now revokes
  one session, D3), `test_unknown_refresh_token_is_401`,
  `test_logout_revokes_refresh_token`.
- `tests/identity/test_security.py`: the access-token tests.
- `tests/identity/test_router.py`:
  `test_verify_selects_the_requested_membership`,
  `test_verify_with_an_organization_the_user_is_not_in_is_403`,
  `test_refresh_rotation_and_reuse_detection_after_email_sign_in`,
  `test_refresh_of_an_unverified_account_is_401_and_revokes_the_session`,
  `test_email_change_unverifies_and_blocks_refresh`, and every test reading
  `refresh_token` from a response body.
- `tests/identity/test_repository.py`: `test_user_update` (if it changes the
  email), `test_session_create_get_and_revoke`, `test_revoke_all_sessions`.
- `tests/identity/test_service.py`: `test_login_refuses_an_unverified_account`
  and other `login` callers.
- `tests/test_email_identity_migration.py`: re-checked once the new revision
  is head (the Step 2.0 register lists it under 2.3; it moves to 2.1).
- `tests/characterization/README.md`: register updated.

Every change to an existing test is listed in the Step 2.1 review with its
reason; no assertion is weakened.

## 13. Implementation plan F1–F7

One step, tasks reviewed in order; each ends with the full suite, Ruff,
format and mypy passing.

| Task | Scope | Main files | Acceptance | Rollback |
|---|---|---|---|---|
| **F1 Settings** | `AUTH_ALLOWED_ORIGINS`, `AUTH_COOKIE_SECURE`, `SESSION_ABSOLUTE_DAYS`, `SESSION_IDLE_DAYS` (replacing `REFRESH_TOKEN_EXPIRE_DAYS`), `SESSION_REFRESH_RECOVERY_SECONDS`; 6.2 validation; test-only defaults (14.6) | `core/config.py`, `.env.example`, `.env.test.example`, `.github/workflows/ci.yml`, `tests/test_config.py` | T18 | revert |
| **F2 Schema and repositories** | migration (14.1); models with `uuid4` ids and recovery columns; `SessionRepository` with column reads and Core writes only (9.2) | `migrations/versions/<new>.py`, `identity/models.py`, `identity/repository.py`, `tests/identity/test_repository.py`, a migration test file | T7 (database invariants), T11, T20, T28 (constraints) | downgrade (session data deleted, D12) |
| **F3 Sessions, rotation, recovery, revocation** | `create_access_token(user_id, session_id)`, decoding (5.1), `login(user_id)` (5.6), rotation (7.2), recovery and sealing (7.3, D24), `logout` (used tokens included), `logout_all` and `change_email` locking the user row first, `update_user` refusing `email` (5.8) | `core/security.py`, `core/recovery_crypto.py`, `identity/service.py`, `identity/repository.py`, `pyproject.toml` and `uv.lock` (D24), `tests/identity/test_security.py`, `tests/identity/test_service.py`, a concurrency test file | T1, T7, **T8**, T9, T10, T24 to T31; one helper takes locks in the 9.2 order | revert with F2 |
| **F4 Layer 1 and layer 2** | `authenticated_session` with error classification (5.2); `/me` from the database (5.5); `StaffAccess` replacing `require_staff` (5.3) | `identity/deps.py`, `identity/router.py`, `identity/schemas.py`, `catalog/deps.py`, `tests/identity/test_auth.py`, `tests/characterization/test_char_identity.py`, `tests/characterization/test_char_catalog.py` | T2, T3, T4, T15, T16; Step 2.1 characterization tests inverted in the same diff (12.3); no code reads `org` or `role` from a token | revert |
| **F5 Cookie, `AuthCsrfMiddleware`, limits** | cookie helper (6.1); cookie on verify, register, refresh, logout, logout everywhere; body tokens removed; `AuthCsrfMiddleware` registered as in 6.4 (D8); refresh limits (D26); `Cache-Control: no-store`; refresh and logout 503 without `Set-Cookie` | `identity/router.py`, `identity/schemas.py`, `core/csrf.py`, `core/ratelimit.py`, `main.py`, `tests/conftest.py` (`https://test` client with default headers, `bare_client`), `tests/identity/test_router.py`, `tests/identity/test_auth.py`, a CSRF test file | T5, T6, T12, **T13**, T14, T19, T22, T23, T32 | revert |
| **F6 Sign-in without organization selection; layer 3** | remove `EmailOTPVerify.organization_id`; `login` without organization; delete `require_role`; add `OrgAccess` and `OrgContext` (5.4) | `identity/schemas.py`, `identity/router.py`, `identity/deps.py`, `tests/identity/test_router.py`, `tests/identity/test_auth.py` | T17; tests listed in 12.3 deleted or replaced | revert |
| **F7 Contract and documentation** | route inventory, OpenAPI snapshot and drift test, READMEs, `PROGRESS.md`, the Step 2.0 register, the key-change procedure (14.5), the cleanup command note (14.4) | `tests/characterization/test_char_routes.py`, `tests/characterization/README.md`, `packly/openapi.json`, docs | T21 | revert |

Browser tests BT0 to BT12 belong to Step 2.2.

## 14. Rollback and operational considerations

### 14.1 Migration (D1, D11, D12)

**Sequence for Phase 2:**
1. Step 2.1: the session migration, on top of `5f1c2a9e7d40` (this section).
2. Step 2.3: the plan's migration 3.1 (organizations, memberships,
   invitations, audit events), on top of the Step 2.1 revision. Its downgrade
   refusals (plan 3.2) are unchanged and do not involve sessions.

Step 2.1 revision:
- Upgrade: revoke every live session (`revoke_reason = 'migration'`) before
  dropping `refresh_token_hash`; add columns and constraints; create
  `refresh_tokens` with its indexes and CHECKs; drop `refresh_token_hash` and
  `organization_id`. Existing session ids (UUID7) are all revoked; new rows
  use UUID4; the column type is unchanged.
- Downgrade: **deletes every row of `refresh_tokens` (the table is dropped)
  and every row of `sessions`**, then restores the old columns. This is
  deliberate (D12): no session can be translated back into the old one-row
  format. Users, memberships and organizations are untouched; everyone signs
  in again.

### 14.2 Compatibility

- Users, memberships and organizations are untouched. Every session ends at
  the upgrade, and tokens without `sid` are refused: everyone signs in once.
  There are no real users today.
- Phase 1 email OTP is unchanged (codes, storage, attempts, quotas, delivery,
  the unverified-account rule, `registration_required`), except that verify
  and register set the cookie, lose organization selection and pass
  `AuthCsrfMiddleware`.
- Removed: `require_role`; `CurrentUser.org_id` and `role`;
  `TokenPayload.org_id` and `role`; the `org` and `role` claims; refresh
  tokens in bodies; `organization_id` at sign-in; `sessions.organization_id`;
  refresh re-reading memberships; email changes through `update_user`. No
  client depends on them.

### 14.3 Rollback

Old code expects `refresh_token_hash`, so a code rollback requires the
database downgrade; together they sign everyone out. Only sessions are lost,
never users or organizations.

### 14.4 Operations

- Database availability: layer 1 needs PostgreSQL on every request; the
  query uses the request's own database session; no cache of session
  validity (it would delay revocation, P3).
- Rate limits (D26):
  - refresh: **10/min per refresh-token hash** and **120/min per IP**. A
    normal browser presents each token once, plus at most a few replays, so
    10 per token per minute is never reached legitimately; it caps hammering
    with one stolen token. The per-IP limit is loose so that an office behind
    one NAT address (many users, every page load refreshing) is not blocked;
    it caps floods of random cookies from one address, each of which costs
    one indexed lookup. A request without a cookie counts only per IP. Redis
    keys use the SHA-256 of the token, never the token.
  - logout 20/min per IP; logout everywhere 5/min per IP; OTP request 3/min,
    verify 5/min, register 5/min per IP (unchanged).
  - A distributed attacker is not stopped by any per-IP limit; the 384-bit
    token entropy is what protects tokens.
  - `AuthCsrfMiddleware` refusals cost no Redis call.
  - Both refresh limits are fixed-window counters in Redis, each updated by
    one atomic Lua script (increment, set expiry on first use, compare), so
    concurrent requests cannot exceed either limit and one limit never
    consumes the other's budget.
- Session cleanup: a command that deletes sessions ended more than 30 days
  ago (tokens follow by cascade) and clears recovery columns whose window has
  passed. Written in Step 2.1 (F7) as a documented command; scheduling it
  needs hosting and is a pre-launch item.
- Monitoring: `auth.refresh_reuse`, `auth.refresh_replayed`,
  `auth.csrf_rejected` and `auth.unavailable` rates; tooling not chosen yet.

### 14.5 Signing-key change procedure (to be written in Step 2.1 docs)

Replace `JWT_SECRET_KEY` and restart: every access token becomes invalid at
once; clients refresh with their cookies and receive tokens signed with the
new key; nobody is signed out. Recoveries sealed before the change (at most
one 30 s window, 7.3) can no longer be opened and are treated as reuse, so a
user whose refresh response was lost in those seconds signs in again. Overlapping
keys (`kid`) are out of scope.

### 14.6 Configuration defaults (approved: no `.env.test` change)

| Setting | `APP_ENV=test` | `development` | `production` |
|---|---|---|---|
| `AUTH_ALLOWED_ORIGINS` | default `https://test` | **required** (for example `http://localhost:5173`) | **required**, HTTPS origins only |
| `AUTH_COOKIE_SECURE` | default `true` | **required**; `false` allowed | **required**; must be `true` |
| `SESSION_ABSOLUTE_DAYS`, `SESSION_IDLE_DAYS`, `SESSION_REFRESH_RECOVERY_SECONDS` | code defaults 30, 7, 60 (the approved policy values, D5, D25) | same | same |

- Defaults for the two security settings exist only when `APP_ENV=test`; any
  other environment refuses to start without explicit values (T18).
- Your development `.env` will need the two required lines before the
  development server starts after Step 2.1; I do not edit it. I will give the
  exact lines in the Step 2.1 report.
- `.env.example` and `.env.test.example` document the settings.
- The end-to-end server overrides `AUTH_ALLOWED_ORIGINS` explicitly (14.7).

### 14.7 End-to-end environment (approved in part; details D27)

- Database: `packly_e2e`, created inside the existing PostgreSQL container,
  migrated to head; no other database is created, modified or dropped.
- Redis: the existing test Redis instance on a separate logical database
  number, so end-to-end keys never mix with pytest keys (D27).
- Backend: uvicorn with `APP_ENV=test` (so the test-only OTP sender of O8 is
  allowed), `AUTH_ALLOWED_ORIGINS=https://localhost:5443`,
  `AUTH_COOKIE_SECURE=true`. A launcher script loads the test settings
  through the application's own settings loader (as pytest does) and
  replaces only the database name and Redis database number; it never prints
  configuration values (D27).
- Frontend: Vite serving over HTTPS on `https://localhost:5443` with a local
  self-signed certificate generated into an ignored directory, proxying `/v1`
  to the backend; Playwright with `ignoreHTTPSErrors` for that certificate.
  Production cookie settings are not changed for tests.
- Isolation: each end-to-end run uses fresh email addresses; the database is
  reset only by migrating `packly_e2e` down and up, never by touching other
  databases.

## 15. Unresolved questions and missing details

No decision is open: D1 to D27 are approved (section 11).

Items you need to act on:
1. **Development `.env`.** Add `AUTH_ALLOWED_ORIGINS` and
   `AUTH_COOKIE_SECURE` before running the development server after
   Step 2.1 (14.6). I do not edit `.env` files.

Open facts that only tests or deployment can settle:
2. **Browser facts** (6.5, section 8, 12.2): Origin under each mode and
   policy, `Set-Cookie` timing before `fetch()` resolves, tab closure during
   a refresh, and whether each engine accepts the `__Host-` cookie on a
   self-signed localhost origin; confirmed only by BT0 to BT12.
3. **Database exception mapping** (5.2): settled by T4 and T23.
4. **Hosting and domain** (6.8): every deployment assumption stays
   unverified until hosting and the registrable domain are chosen.

Missing historical detail: none of the approved Phase 2 plan's text is
missing (see `docs/phase-2/phase-2-plan.md`, "Content that could not be
recovered").
