# Packly Phase 2 plan (restored record)

Status: **restored record of the approved Phase 2 plan.** Parts A, B and C
below are copied verbatim (only the chat paste markers were removed) from the
working session transcript in which they were written and approved on
2026-12-05. Nothing in Parts A to C was edited, summarized or completed.

- Part A: the decisions Q1–Q12 and review fixes A–H that the plan applies.
- Part B: the approved plan itself (backend architecture, frontend
  architecture, data model, permission matrix, tests, step sequence,
  completion criteria, open decisions O1–O11 as proposed).
- Part C: the approval message with the final O1–O11 decisions. Where Part C
  differs from the recommendation in Part B, **Part C wins**.

## Later decisions that supersede parts of this plan

The Step 2.1 design (`docs/phase-2/step-2.1-auth-csrf-design.md`,
Revision 4) and its approved decisions D1–D27 change the following points.
The verbatim text below is kept unchanged as the historical record; this
table is the authoritative list of what no longer applies.

| Plan text (Part B unless noted) | Superseded by | Now |
|---|---|---|
| 1.2: `sessions.organization_id` "stops being written; the column is kept" and 3.1: "`sessions`: unchanged" | D1, D11 | Step 2.1 adds its own migration: new `refresh_tokens` table, `sessions` reshaped, `organization_id` and `refresh_token_hash` dropped, all sessions revoked at upgrade |
| 3.1: "one Phase 2 migration (on top of `5f1c2a9e7d40`)" | D1 | Two migrations: the Step 2.1 session migration on top of `5f1c2a9e7d40`, then the Step 2.3 migration (3.1 content) on top of it |
| 3.3: existing tokens with `org`/`role` "keep working ... until they expire" | D11, D13 | Tokens without `sid`, `iss`, `aud` are rejected at once; everyone signs in again |
| 1.2 and Part C O1: cookie "limited to `/v1/auth`" | D2 | `__Host-packly_rt; Path=/; Secure; HttpOnly; SameSite=Strict`, no Domain |
| 1.2: `/me` returns "a `staff_role` (or none)" | D14 | `/me` returns a separate `staff` object (`{"role": ...}` or `null`) |
| 4.3 item 3: "a refresh-token reuse still revokes all the user's sessions (existing behaviour)" | D3, D4, D19, D25 | Confirmed reuse revokes only the affected session; a retry with the same token within 30 s, while its successor is unused, returns the same successor without a new rotation |
| 1.6: per-IP plus per-user organization-creation limits; O4 values | unchanged (Step 2.3) | Refresh additionally gets per-token and per-IP limits (D26) in Step 2.1 |
| 2.2: "On a 401 ... If that also fails, it clears its state and goes to `/login`" | Step 2.1 design section 8 | Sign-in dialog over the current page; Web Locks preferred with a secure fallback (D21) |
| 2.4 terminology table: viewer "مشاهد", buyer "علامة تجارية / مشترٍ", organization "المنشأة" | Part C O10 | viewer "مشاهدة فقط", buyer "مشتري / علامة تجارية", organization "منشأة" |
| 4.4: end-to-end tests "against the real FastAPI on the test database and test Redis" | Approval of 2026-12-05 (environment preparation) | End-to-end tests use a separate `packly_e2e` database in the existing PostgreSQL container, over HTTPS on localhost with a local self-signed certificate |
| Step 2.1 design 14.7: "the database is reset only by migrating `packly_e2e` down and up, never by touching other databases" | Approval of 2026-12-05 (Step 2.4, e2e lifecycle Option A) | The intent is kept: every run starts from a clean `packly_e2e` and no other database is touched. The downgrade-based reset was removed because the Phase 1 migration and the append-only audit trail (Step 2.3) refuse to downgrade over existing data. Instead `scripts/e2e_server.py prepare` drops and recreates exactly `packly_e2e` and upgrades it to head: the name is a constant that must equal `packly_e2e`, derived only after the test guard has validated the test server; the DROP and CREATE run over a connection to the validated `*_test` database, never to the target; if any other session is connected to `packly_e2e` it refuses and changes nothing (no session is terminated, no `WITH (FORCE)`). Production, development and `packly_test` databases are outside its scope. The Redis e2e database (db 14) is not cleared: it holds only expiring limit counters |
| 1.3: "Staff membership is managed through the same organization endpoints on the staff organization; there, \"owner\" means staff owner." | Step 2.5 design (`docs/phase-2/design/phase-2.5-member-management.md`, Revision 4) U8, approved 2026-12-06 | Scheduling only; the rule itself is kept. Step 2.5 does not manage staff members: the member routes answer 404 for the staff organization. In Step 2.7, staff member management uses the same member paths (`/v1/organizations/{org_id}/members…`, `/ownership-transfers`) through the staff permission layer (`StaffAccess`), not separate admin endpoints |

## Content that could not be recovered

None of the plan's own text is missing. The plan refers to material that is
not reproduced here because it lived in earlier messages, not in the plan:

- The original Phase 2 discovery report that Part A asks to revise (its
  findings are summarized inside Part B where they matter, for example
  `service.py:273` and `:317`).
- The contrast calculations behind section 2.4 are given as results only.

---

---

# Part A. Phase 2 product decisions Q1–Q12 and review fixes A–H (user, 2026-12-05 11:57 UTC, verbatim)

Revise the Phase 2 discovery and design report before implementation.

I reviewed your report and approve the following product and architecture decisions as the working direction:

1. Q1 — Invitations:
   Use in-app organization invitations rather than directly adding registered users. Do not require email delivery in Phase 2. Users should be able to discover and accept pending invitations after authenticating with the matching verified email. Design this securely.

2. Q2 — Organization names:
   Organization names are NOT globally unique. Remove the proposed global case-insensitive unique constraint. Organization IDs are the identity. Names are display/search attributes.

3. Q3 — Non-members:
   Return 404 for organization resources when the caller is not a member.

4. Q4 — Multiple owners:
   Allow multiple owners. Ownership transfer must be atomic. Define whether the previous owner remains an owner or is demoted as an explicit operation choice.

5. Q5 — Member permissions:
   Members and viewers cannot edit organization settings or manage invitations/members. Only owners can do that.

6. Q6 — Staff:
   Keep platform staff permissions separate from tenant organization roles. Staff viewer is read-only; staff member can perform approved catalog and verification operations; staff owner manages staff membership. Any cross-tenant staff access must use explicit admin endpoints and be auditable.

7. Q7 — Deletion:
   Organization deletion is out of scope for Phase 2. Do not implement it. Consider archival separately in a later phase.

8. Q8 — Organization creation:
   Add appropriate abuse protection/rate limiting. Do not invent an arbitrary permanent organization limit without justification. Factory verification and its business consequences should be explicitly designed for Phase 4.

9. Q9 — JWT and /me:
   Never trust role claims in JWT for authorization. `/me` must reflect current database memberships. Add organization switching without requiring another OTP. Keep only token claims that have a clear purpose.

10. Q10 — PostgreSQL RLS:
    Defer RLS until tenant-owned operational data such as RFQs exists. Meanwhile, enforce explicit organization scoping in repository/service queries.

11. Q11 — Audit:
    Include a durable database audit trail for sensitive actions: membership changes, invitation lifecycle, ownership changes, and organization verification. Define actor, target, organization, action, timestamp, and safe metadata. Never store OTPs, secrets, or unnecessary personal data.

12. Q12 — Address:
    Organization address should be optional at creation. Do not force a buyer or factory to provide a full address before they can create an account.

IMPORTANT: Phase 2 MUST include both backend and frontend work.

Add a proper frontend workstream to the revised plan:

- First inspect whether a frontend already exists in the repository and identify its actual stack.
- If none exists, recommend a suitable stack and explain why before implementation.
- Establish the frontend foundation: application structure, TypeScript, routing, API client, authentication state, error handling, design system, and responsive Arabic RTL layout.
- Implement Login, Register, Email OTP verification, and authenticated application shell.
- Implement organization creation, organization switching, organization profile, member management, invitation management, and role-aware UI.
- Connect the frontend to real Phase 2 backend APIs incrementally. Do not build a disconnected mock frontend.
- Define frontend/backend API contracts before implementing each connected feature.
- Include frontend tests and end-to-end acceptance scenarios where appropriate.
- Define which screens are included in Phase 2 and which belong to later phases. Factory catalog management and buyer RFQ workflows are not part of this phase unless explicitly justified.

Also fix these issues in your original report:

A. Step 2.0 currently says Staff Viewer write-denial tests pass on existing code, but your own discovery says Staff Viewer currently has write access. Correct this contradiction. Distinguish characterization tests from tests expected to fail until a later implementation step.

B. Review whether every organization-scoped repository function can realistically require an explicit org_id. Identify exceptions rather than applying a blanket rule blindly.

C. Reconcile multiple owners with the ownership-transfer endpoint and last-owner protections.

D. Specify how pending invitations are discovered and accepted securely without email delivery.

E. Specify how revoked memberships invalidate existing access and refresh tokens immediately.

F. Define the staff bootstrap process without creating an unaudited privilege-escalation path.

G. Include database audit log schema, retention considerations, and tests.

H. Include the frontend workstream in the implementation steps, acceptance criteria, and final Phase 2 completion gate.

Deliver:
1. Revised backend architecture.
2. Revised frontend architecture and screen scope.
3. Updated permission matrix.
4. Updated data model and migration plan.
5. Updated security and test plan.
6. An integrated backend/frontend implementation sequence.
7. Explicit Phase 2 completion criteria.

This remains DESIGN ONLY.

Do not create or modify files.
Do not stage, commit, push, switch branches, delete branches, or modify databases.
Do not read `.env` or expose secrets.
Preserve the existing `packly/.gitignore` modification.
Do not begin Step 2.0 or any implementation.

Wait for my approval after presenting the revised design.




### UI Reference — Mandatory Design Input

There is an existing folder named `design` in the repository/project workspace.

This folder contains UI references that I created and want Packly's frontend to take visual inspiration from.

Before proposing or implementing the frontend:

1. Inspect the `design/` folder recursively and identify all relevant UI files, screenshots, components, pages, and assets.
2. Study the visual language and extract a reusable design direction:
   - Color palette and semantic colors.
   - Typography and font hierarchy.
   - Layout, spacing, and visual density.
   - Sidebar, navigation, headers, and page structure.
   - Cards, tables, forms, buttons, dialogs, and other components.
   - Borders, shadows, radii, and icon style.
   - Responsive behavior and RTL considerations.
3. Use these references as design inspiration, NOT as a pixel-perfect implementation target.
4. Do not blindly copy the reference UI or reproduce unrelated pages and features.
5. Adapt the visual language to Packly's actual B2B packaging-sourcing workflows, Arabic-first experience, and user roles.
6. Preserve the recognizable design direction while making appropriate improvements for usability, accessibility, responsiveness, and consistency.
7. Do not modify the `design/` folder or its source files.
8. Do not assume every asset in `design/` belongs in the production frontend. Reuse assets only when appropriate and permitted.

In the revised design report, include:
- What you found inside `design/`.
- The visual principles worth carrying into Packly.
- A proposed Packly design system based on those references.
- Any gaps between the reference UI and Packly's actual product requirements.

Do not start frontend implementation during this discovery stage.

---

# Part B. Approved Phase 2 revised design (assistant, 2026-12-05 12:03 UTC, verbatim)

# Phase 2 revised design: Organization & Authorization (backend + frontend)

This applies your 12 decisions (Q1–Q12) and fixes A–H from your review. It also covers the `design/` references and the new frontend workstream. Nothing was changed: no files, branches or databases were touched, `.env` wasn't read, and the only working-tree change is still your `packly/.gitignore`.

**Points to check first:**
- Your Q2 decision means **removing the existing unique rule on organization names** (`uq_organizations_name`), not only skipping a new one.
- The revocation design (fix E) drops the organization and role from tokens entirely, so organization switching needs no new tokens.
- Open decisions O1–O11 are at the end. **O1 (how the browser stores the refresh token) blocks the frontend authentication work.**

## 0. What I inspected

- **Frontend:** none exists. There is no `package.json` or frontend configuration anywhere. `packly/.gitignore` already has `frontend/dist/` and `node_modules/` entries, so a frontend was anticipated.
- **`design/`:** listed in the root `.gitignore` as "Local UI design references: never committed or pushed". It holds 16 files (about 360 KB):
  - `packly_design_system.md`;
  - 15 single-file HTML mockups, generated by Google Stitch. They use the Tailwind CDN, Cairo from Google Fonts and the Material Symbols icon font. They contain no image files.
- **Contrast:** I calculated the reference colours' contrast ratios (section 2.4).
- **RTL library support** (checked in the Radix and Tailwind docs):
  - Radix primitives need `Direction.Provider dir="rtl"` for right-to-left apps.
  - Tailwind has logical spacing utilities (`ms-`/`me-`/`ps-`/`pe-`) and defines design tokens with `@theme`.

---

## 1. Revised backend architecture

### 1.1 Authorization model
- **Two separate authority systems that never combine:**
  - **Organization roles** (`owner` / `member` / `viewer`): a membership in a `buyer` or `factory` organization. Checked by `OrgAccess(min_role)` on `/v1/organizations/{org_id}/…`.
  - **Staff roles** (staff `owner` / `member` / `viewer`): a membership in the single `staff` organization. Checked by `StaffAccess(min_role)` on `/v1/admin/…`.
- **The organization comes from the URL path.** Each request loads the caller's membership from the database, then gives the handler an `OrgContext(user_id, org_id, role)`. The token, the request body and any client state are never trusted for this.
- **Errors:**
  - not a member, or the target isn't in that organization → **404**;
  - member with too low a role → **403**;
  - staff access without the needed staff role → 403;
  - last owner → **409** with `code=last_owner`;
  - limit reached → 429 with `Retry-After`.
- **Stable error codes:** every Phase 2 error has a stable `code` in the existing `{code, message, details, request_id}` format. The frontend shows Arabic text by `code` and never displays the English `message` or the raw validation `details`; the latter echo back submitted input, a known issue.

### 1.2 Tokens and sessions (Q9, fix E)
- **Access token claims:** `sub`, `sid` (session id), `type`, `iat`, `exp`, `jti`. **`org` and `role` are removed:** with the organization in the URL, neither has a purpose any more.
- **`sid` check:** each authenticated request looks up its session by primary key and refuses it if revoked. Today logout or reuse detection leaves the access token working for up to 15 minutes; with this check, revocation takes effect on the next request.
- **Switching organization is a client-side navigation** (`/o/{orgId}/…`). It needs no OTP and no new token, because the token carries no organization authority.
- **`organization_id` is removed from OTP verify.** No client uses it, and the field rule would then return 422 for it. `sessions.organization_id` stops being written; the column is kept and can be dropped later.
- **`/me`** returns the user and their **memberships read from the database**: organization id, name, type, verified, role. It also returns a `staff_role` (or none). The frontend decides what to show from this.
- **Refresh token in the browser:** see **O1**. I recommend an HttpOnly, Secure, SameSite=Strict cookie limited to `/v1/auth`, with the access token kept only in memory, and the frontend served from the same site as the API. That avoids storing a long-lived token where page scripts can read it.

**Fix E, how revoking a membership invalidates access immediately:**
- Tokens carry no organization authority, so they have nothing to cancel. A removed member's very next request to that organization gets 404, whatever access token they hold, because the membership is re-read on every request. The same goes for a demotion: the new role applies on the next request.
- Their tokens stay valid only as proof of who they are: `/me`, their other organizations, their invitations. That's intended, since removal from one organization isn't removal from Packly.
- Logout and refresh-token reuse take effect immediately through the `sid` check.
- **Alternative not recommended:** revoking all of the removed user's sessions would also sign them out of their other organizations.
- **Tests:** the same token works before the removal and gets 404 right after; a demoted owner's token gets 403 right after; a logged-out session's access token gets 401 right after.

### 1.3 Endpoints, all new unless marked

| Endpoint | Access |
|---|---|
| `GET /v1/me` (changed) | authenticated |
| `POST /v1/organizations` (type `buyer` or `factory`, name, optional address) | authenticated, with limits (1.6) |
| `GET /v1/organizations` (my organizations, paginated) | authenticated, scoped to the caller |
| `GET /v1/organizations/{org_id}` | org viewer and above |
| `PATCH /v1/organizations/{org_id}` (name, address; type can't change) | org owner |
| `GET /v1/organizations/{org_id}/members` | org viewer and above |
| `PATCH /v1/organizations/{org_id}/members/{user_id}` (role) | org owner |
| `DELETE /v1/organizations/{org_id}/members/{user_id}` (yourself = leave) | owner, or yourself |
| `POST /v1/organizations/{org_id}/ownership-transfers` | org owner |
| `GET` and `POST /v1/organizations/{org_id}/invitations` | org owner |
| `DELETE /v1/organizations/{org_id}/invitations/{invitation_id}` (cancel) | org owner |
| `GET /v1/me/invitations` | authenticated, matched to the caller's verified email |
| `POST /v1/me/invitations/{id}/accept` and `/decline` | the invitee only |
| `GET /v1/admin/organizations` (filter by type and verified) | staff viewer and above |
| `GET /v1/admin/organizations/{id}` and `/members` | staff viewer and above, **recorded in the audit log** |
| `PUT /v1/admin/organizations/{id}/verification` (`{verified: bool}`) | staff member and above |
| `GET /v1/admin/audit-events?organization_id=` | staff viewer and above |
| Existing `/v1/admin` catalog endpoints | reads: staff viewer and above; writes: staff member and above |

All request schemas reject unknown fields. Staff membership is managed through the same organization endpoints on the staff organization; there, "owner" means staff owner.

### 1.4 Multiple owners, transfer, last owner (fix C)
- **One rule for everything:** an organization always has **at least one owner**. Every demotion, removal, leave and transfer checks it while holding the organization-row lock that already exists (`service.py:273`, `:317`).
- **Owners are peers:** with several owners, any owner may demote or remove another owner, as long as one remains. That's a trust risk you should confirm (**O5**).
- **Invitations grant only `member` or `viewer`.** Ownership is granted only to an existing member, either by a role change to `owner` or by a transfer.
- **Transfer:** `POST …/ownership-transfers {target_user_id, previous_owner: "keep_owner" | "member" | "viewer"}`, all in one transaction:
  1. lock the organization;
  2. check the caller is an owner and the target is a member (otherwise 404);
  3. promote the target to owner;
  4. then apply `previous_owner` to the caller.
  - Because the promotion comes first, the last-owner rule always holds; `keep_owner` simply makes a co-owner.
  - A target that is already owner with `keep_owner` returns 409 (`already_owner`).
  - One audit event is written.

### 1.5 Invitations without email (fix D)
- **Creating:** an owner submits `email` and `role` (`member` or `viewer`). The response is **the same whether or not a Packly account exists** for that address, so it reveals nothing.
  - An address that is already a member returns 409; owners can see the member list anyway.
  - A duplicate pending invitation returns 409.
  - Invitations expire after **7 days** (O3).
- **Security model:** there is **no secret link or token**. The proof is that the invitee signed in with an email OTP for that exact address. Every account has a verified email; one that changes its email becomes unverified and can no longer sign in.
- **Finding invitations:** `GET /v1/me/invitations` returns invitations that are pending, not expired, and addressed to the **caller's stored, verified email**. Each shows the organization name and type, the role, the inviter's name and the expiry date.
  - Someone without an account registers through the normal OTP flow and then sees their invitations. The owner tells them about it outside Packly; email notification can come later.
- **Accepting**, in one transaction:
  1. lock the invitation row;
  2. check it's pending and not expired;
  3. check `invitation.email == caller.email` and that the caller's email is verified;
  4. check the caller isn't already a member;
  5. create the membership with the invited role;
  6. mark the invitation accepted;
  7. write the audit event.
  - Any mismatch returns **404**, including someone else's invitation id. That makes ids useless to guess and reveals nothing.
- **Declining and cancelling:** the invitee can decline, and the owner can cancel. An expired pending invitation is marked expired automatically when someone re-invites the same address.
- **Abuse controls (O4):**
  - limits per user and per organization on creating invitations;
  - a maximum number of pending invitations per organization;
  - the invitee can always decline, and the organization name is shown with its verified status so unverified organizations can't pass themselves off as verified.

### 1.6 Organization creation abuse protection (Q8)
- **Limits:** the existing per-IP slowapi limit on the route, plus **a per-user limit enforced atomically in Redis** (the same pattern as the Phase 1 OTP limits). Proposed values in O4. There is no permanent cap on the number of organizations.
- **Name squatting** isn't possible now that names aren't unique.
- **Verification and its business effects** are left to Phase 4. Phase 2 only shows a verified / not verified badge.

### 1.7 Explicit `org_id` in queries, and the exceptions (fix B)
**Rule:** any read or write of **organization-owned rows** (memberships, invitations, organization audit events) goes through repository functions that take `org_id` as a required argument and filter on it.

**Exceptions, each with its own explicit scope:**

| Function or area | Why it can't take an `org_id` | Its scope |
|---|---|---|
| Organization by id | The organization is the tenant | `OrgAccess` has already checked membership |
| My organizations, my memberships, `user_is_platform_staff` | Spans organizations by design | `user_id` from the authenticated session |
| `GET /v1/me/invitations` | Spans organizations by design | The caller's verified email |
| Accepting or declining an invitation | The organization isn't known until the row is loaded | Invitation id **and** the caller's email in the same query; the organization comes from the row |
| Sessions and refresh | Belong to the user | `user_id` or token hash |
| Users table (member list) | Users exist across organizations | Only through a join on the membership with that `org_id` |
| Staff `/v1/admin` queries | Span tenants by design | `StaffAccess`, plus audit of reads of a single tenant |
| Catalog factories and capabilities | Platform data run by staff, not tenant data (until Phase 4) | `StaffAccess` |
| Idempotency keys | Belong to the user | `user_id` |

A test lists the repository functions and checks that every function on organization-owned tables either has a required `org_id` argument or is on this documented list of exceptions.

### 1.8 Staff setup without an unaudited back door (fix F)
- **The setup script:** `python -m packly.cli.bootstrap_staff --email <address>`. It's inside the package, so it can also run in the container. In one transaction it checks:
  1. the user exists and their email is verified (they registered through OTP);
  2. **no staff organization exists yet**: the database allows only one, and the script refuses otherwise;
  3. then it creates the staff organization and the staff owner membership, and writes an audit event marking the actor as `system`, with the operating-system user that ran it. Only a masked email is printed.
- **It works once.** Every later staff change goes through the staff organization's endpoints, which are audited. The script can't be re-run to add staff, and no HTTP route can create a staff organization.
- **It opens no new access path:** running it requires direct database credentials, which already allow anything.
- **Recovering if every staff owner is lost** (a documented, audited emergency command) is **O9**.

### 1.9 Audit (Q11, fix G): schema in 3.1, tests in 4.3
- **Same transaction as the change:** an action is never recorded without happening, or done without being recorded.
- **Metadata is fixed per action:** each action type has its own short list of allowed fields, so nothing else can be stored. No OTPs, tokens, secrets, invitee emails or IP addresses (O7).
- **Append-only:** a database trigger rejects any UPDATE or DELETE on the audit table. The application has no update or delete functions for it.
- **Denied attempts** go to structured logs, not the audit table.

---

## 2. Frontend architecture and screen scope

### 2.1 Recommended stack (none exists today)

| Concern | Choice | Why |
|---|---|---|
| App type | **React + TypeScript single-page app, built with Vite** | Everything sits behind sign-in, so no search-engine indexing is needed. There's no Node server to run or secure in production: the static files are served from the same site as the API, which allows the HttpOnly cookie (O1) and avoids CORS. CORS middleware doesn't exist yet and belongs to Phase 3. |
| Styling | **Tailwind CSS with design tokens** in `@theme` | The references are written in Tailwind with a full token set, so the tokens carry over directly; logical spacing utilities handle RTL. |
| Accessible components | **Radix primitives** wrapped in `Direction.Provider dir="rtl"` | Dialogs, menus and popovers with focus handling and RTL support. |
| Routing | React Router | Nested routes for `/o/:orgId/...`. |
| Server data | TanStack Query | Caching, invalidation after changes, one retry after refreshing the token. |
| Forms | react-hook-form + zod | Client-side checks that mirror the backend's; the backend is still the authority. |
| API contract | **`openapi-typescript`** types generated from FastAPI's OpenAPI schema | CI regenerates them from the app (no server needed) and **fails if the committed types are out of date**. |
| Icons | SVG icons, not the Material Symbols font | The font reads its icon names aloud to screen readers ("menu") and flashes while loading. |
| Fonts | Self-hosted Cairo and IBM Plex Mono (both under the OFL licence) | No Google Fonts or CDN at runtime. |
| Tests | Vitest + Testing Library + axe accessibility checks; **Playwright end-to-end tests against the real backend** | Section 4.4. |

**Location:** I recommend `frontend/` at the repository root, next to `packly/`, because it's a separate toolchain. `packly/.gitignore`'s `frontend/` entries suggest `packly/frontend/` was imagined at some point. **O2.**

### 2.2 Structure and behaviour

**Folder layout:**
- `src/app`: routes and providers (query cache, `Direction.Provider`, authentication).
- `src/api`: generated types, the HTTP client and error-code mapping.
- `src/features/{auth,organizations,members,invitations,admin}`.
- `src/ui`: the design system.
- `src/styles/tokens.css`.
- `src/i18n/ar.ts`: all Arabic text in one place.
- `e2e/`.

**Authentication state:**
- The access token stays in memory.
- On a 401, the app refreshes the token once (shared by all waiting requests), then retries the request. If that also fails, it clears its state and goes to `/login`.
- Logging out clears the query cache.

**Role-aware UI:**
- Built from `/me` (the database), never from the token. It hides actions the user can't perform, but **the backend still enforces everything**.
- On a 403 or 404 the app refetches `/me` and the page's data.

**Connection to the backend:**
- Every feature uses the real endpoints; no mock backend ships.
- Component tests may use small typed fixtures, but every flow is proven end to end against the real API.
- **Contract first:** each backend step merges with its OpenAPI schema, error codes and permission notes. The matching frontend step uses the generated types afterwards.

**Text direction:**
- `<html lang="ar" dir="rtl">`, logical CSS only (no `left`/`right`).
- Email addresses, ids and codes are wrapped in `dir="ltr"` / `<bdi>` so they display correctly.
- Numbers use Western digits with fixed-width figures, as the reference specifies.

### 2.3 Screens

**Phase 2 includes:**

| Screen | Route | Notes |
|---|---|---|
| Sign-in (email) | `/login` | Email address only. No password and no "who are you" tabs (gap G1). |
| Code verification | `/login/verify` | 6-digit input (left-to-right, paste and `one-time-code` autofill), resend countdown, Arabic messages for 401, 429 and 503 |
| Register | `/register` | Shown when verify returns `registration_required`. Name and optional phone, reusing the same code. |
| App shell | all signed-in pages | Sidebar on the right (drawer on small screens), header, organization switcher, user menu, logout |
| No organization yet | `/welcome` | Create an organization, or see pending invitations |
| Create organization | `/organizations/new` | Choose buyer or factory (selectable cards), name, optional address |
| Organization home | `/o/:orgId` | Organization card, verified badge, your role, member count. **No metrics.** |
| Organization profile | `/o/:orgId/settings` | Everyone can view; owners can edit |
| Members | `/o/:orgId/members` | Table on desktop, cards on mobile; owners see role change, remove and transfer. Leave for everyone. |
| Invitations (owner) | `/o/:orgId/invitations` | Create, list pending, cancel |
| My invitations | `/invitations` | Accept or decline; badge in the header |
| Account | `/account` | Read-only profile (there's no update endpoint) and sign-out |
| Staff workspace | `/admin/organizations`, `/admin/organizations/:id` | Shown only when `staff_role` is set. Directory, detail, members (each view audited), verification switch for staff member and above, recent audit events. Staff team management reuses the members and invitations screens on the staff organization. |
| System pages | — | Not found (also used for "not a member"), session expired, service unavailable, offline |

**Later phases, deliberately excluded:**
- dashboards with figures;
- matched factories, comparison, saved factories;
- RFQs, quotes, orders, invoices;
- factory capabilities and machines, production orders (Phase 4 and later);
- quality and disputes;
- staff overview and transaction-volume (GMV) dashboards, matching monitoring;
- notifications, matching preferences, account suspension, tax number.

### 2.4 Design system, based on `design/`

**What's in `design/`:**

| File | Screen | Relevant to Phase 2? |
|---|---|---|
| `packly_10` | Sign-in (email and password, with tabs for brand / factory or staff / platform admin) | Layout yes, flow no (G1) |
| `packly_2` | Buyer dashboard (figures, latest quotes, spend by category) | Shell only |
| `packly_1` | Matched factories (filters, comparison bar, factory profile panel, RFQ dialog) | No (Phase 5+) |
| `packly_3`, `packly_4`, `packly_5`, `packly_6` | My requests (RFQs), quotes, orders, saved factories | No |
| `packly_7` | Settings: business details (name, tax number, warehouse address), matching preferences, account suspension | Partly (organization profile) |
| `packly_8` | Admin dashboard (verification queue, figures, transaction volume) | Shell and verification list pattern |
| `_4`, `_5` | Admin: factory verification review; quality and disputes | Verification pattern only |
| `packly_9`, `_1`, `_3` | Factory portal: dashboard, capabilities and machines, production orders | No (Phase 4+) |
| `_2` | Factory "team and permissions" table (name and email, job role, permissions, status) | **Yes** (members table pattern) |
| `packly_design_system.md` | Tokens: colours, type, spacing, radius, motion, voice | Yes. It points to a `components/` folder that **doesn't exist**. |

**Visual principles worth keeping:**
- **Colour and surfaces:** royal purple `#6C2BD9` for primary actions and the active state, on a cool neutral page (`#F8F9FC`) with white cards.
- **Borders and shadows:** thin `#E2E8F0` card borders with an almost invisible shadow; no glass effects or heavy shadows.
- **Layout:** sidebar on the right (256 px), sticky header (64 px), content up to 1,440 px wide, 12-column grid, spacing on a 4 / 8 px scale.
- **Type:** Cairo throughout, with a strict size scale (11 to 32 px); IBM Plex Mono for codes and ids.
- **Corners:** cards 16 px, controls 10 px, round pill badges.
- **Motion:** 120 ms for state changes, 220 ms for panels opening; nothing decorative.
- **Voice:** direct, verb-led labels and Western digits.

**Proposed Packly design system:**
- **Tokens** in `@theme`, with the reference names as CSS variables (`--color-primary`, `--color-surface-container-lowest`, …). Plus:
  - a **focus ring** (2 px primary with an offset), which the references lack: no `focus-visible` anywhere;
  - a darker **input border** colour, because `outline` `#94A3B8` on white is **2.56:1**, below the 3:1 minimum for form-control borders;
  - motion turned off under `prefers-reduced-motion`.
- **Contrast I checked, all fine for text:**
  - primary on white 7.03;
  - secondary text 7.58;
  - error on white 4.83;
  - success and warning pairs 5.21 and 4.84.
  - **Restrictions:** the 11 px `label-sm` size is limited to non-essential captions, and `outline-variant` (1.23:1) only to decorative dividers.
- **Phase 2 components:** Button (primary, secondary, ghost, danger; loading state), IconButton (requires `aria-label`), TextField, OtpInput, Select, RadioCard, Badge (role, verified, pending, expired), Card, PageHeader, a data table that becomes a card list on mobile, Dialog and ConfirmDialog (removing, leaving, transferring, cancelling), Toast, EmptyState, Skeleton, Alert, Sidebar and Drawer, OrgSwitcher (searchable list with type and role badges), Avatar (initials), Pagination ("load more" with the cursor).
- **Terminology (O10):**

  | Concept | Proposed Arabic |
  |---|---|
  | organization | المنشأة |
  | buyer | علامة تجارية / مشترٍ |
  | factory | مصنع |
  | owner / member / viewer | مالك / عضو / مشاهد |
  | invitation | دعوة |
  | platform staff | فريق Packly |

**Gaps between the references and what Packly needs:**
- **G1, sign-in:** the reference uses a password and a choice of brand, factory or admin portal. Packly signs in by email code, and the portal follows from database memberships. Replace it with an email screen followed by a code screen.
- **G2, several organizations:** the references show three separate portals with no organization switcher. A Packly user can belong to several organizations of different types, so the shell must change its menu to match the active organization's type.
- **G3, member roles:** `_2` shows job titles and detailed permissions, and calls a factory's employees "ستاف" (staff). Phase 2 has only owner, member and viewer, and "staff" must mean only Packly's own team.
- **G4, settings fields:** `packly_7` has a tax number, matching preferences and suspension, none of which exist in the backend. Phase 2 shows only name, type and address.
- **G5, missing screens:** no reference exists for the code screen, registration, invitations, the no-organization state or system errors. These will be designed in the same visual language.
- **G6, accessibility and RTL in the mockups:**
  - left/right positioning (`border-l`, `right-0`) instead of logical properties;
  - a fixed `min-h-[1024px]`;
  - icon-font text that screen readers read aloud;
  - no visible focus styles;
  - mockup files built on CDNs.
- **G7, copying files:** `design/` is gitignored and must never be committed, so nothing in the frontend may import from it. The tokens are re-written in the frontend's own source. There are no images to reuse.

---

## 3. Updated data model and migration plan

### 3.1 Changes in one Phase 2 migration (on top of `5f1c2a9e7d40`)

**`organizations`:**
- **Remove `uq_organizations_name`** (Q2). Also remove the name pre-check and `OrganizationAlreadyExistsError` from the service.
- `address` becomes optional (Q12).
- CHECK `type IN ('buyer','factory','staff')`.
- Database default `false` for `verified`.
- **Unique index allowing only one `staff` organization:** `ON organizations ((type)) WHERE type = 'staff'`.

**`memberships`:**
- CHECK `role IN ('owner','member','viewer')`.
- No new index: the existing uniqueness rule on user and organization and the index on `organization_id` cover every query.

**New table `organization_invitations`:**

| Column | Definition |
|---|---|
| `id` | uuid7, primary key |
| `organization_id` | required; deleted with the organization |
| `email` | varchar(100), required; CHECK `email = lower(btrim(email))` |
| `role` | CHECK `IN ('member','viewer')` |
| `status` | CHECK `IN ('pending','accepted','declined','revoked','expired')`, default `pending` |
| `invited_by_user_id` | optional; set to NULL if that user is deleted |
| `accepted_user_id` | optional; set to NULL if that user is deleted |
| `expires_at` | required |
| `responded_at` | optional |
| `created_at`, `updated_at` | as on every table |

- **Consistency checks:**
  - `responded_at` is empty exactly when the status is `pending`;
  - `accepted_user_id` is empty unless the status is `accepted`.
- **Indexes:**
  - unique on `(organization_id, email)` for **pending** rows only;
  - on `(email)` for pending rows, for `/me/invitations`;
  - on `(organization_id, status)`.

**New table `audit_events`:**

| Column | Definition |
|---|---|
| `id` | uuid7, primary key |
| `occurred_at` | timestamptz, required, defaults to `now()` |
| `actor_type` | CHECK `IN ('user','system')` |
| `actor_user_id` | uuid, optional, **no foreign key** |
| `organization_id` | uuid, optional, **no foreign key** |
| `action` | varchar(64), CHECK against the list below |
| `target_type` | varchar(32) |
| `target_id` | uuid |
| `target_user_id` | uuid, optional |
| `request_id` | varchar(64), optional |
| `metadata` | jsonb, required, default `{}` |

- **No foreign keys:** the record must outlive the users and organizations it mentions.
- **Indexes:** `(organization_id, occurred_at DESC)`, `(actor_user_id, occurred_at DESC)`, `(target_id)`.
- **Trigger** rejecting UPDATE and DELETE.
- **Actions and the metadata each may store** (no other fields allowed):

  | Action | Metadata |
  |---|---|
  | `organization.created` | `{type}` |
  | `organization.updated` | `{fields}`: the names of the fields changed, not their values |
  | `organization.verification_changed` | `{verified}` |
  | `invitation.created`, `.revoked`, `.accepted`, `.declined` | `{invitation_id, role}` |
  | `membership.role_changed` | `{from_role, to_role}` |
  | `membership.removed`, `membership.left` | `{role}` |
  | `ownership.transferred` | `{previous_owner_role}` |
  | `staff.bootstrapped` | `{os_user}` |
  | `admin.organization.viewed`, `admin.organization.members_viewed` | `{}` |

- **Retention:** kept indefinitely in Phase 2. The volume is small, and there's no deletion path. A formal retention period and handling of erasure requests are **O7**.

**`sessions`:** unchanged. `organization_id` is simply no longer written.

### 3.2 Migration safety (the Phase 1 pattern)
- **Before upgrading,** the migration refuses to run, printing counts only and changing nothing, if there are:
  - `type` or `role` values outside the allowed lists;
  - more than one `staff` organization.
- **The downgrade refuses** if:
  - any organization has no address;
  - names are duplicated (the unique rule can't come back);
  - **any audit events or invitations exist**, because dropping them would destroy the audit trail.
- **Tests:** the real `upgrade()` and `downgrade()` run inside a rolled-back transaction, as in Phase 1.
- **Databases:** only the test database. The development database is migrated only with your approval, and it's still probably behind the Phase 1 head.

### 3.3 Compatibility with existing data and clients
- **Data:** no real users exist (the Phase 1 decision). Existing access tokens carrying `org` and `role` keep working for user-level calls until they expire (at most 15 minutes); those claims are ignored.
- **Breaking API changes, acceptable because no client exists:**
  - `/me` changes shape;
  - `organization_id` is removed from OTP verify;
  - `require_role` is removed, and with it `test_auth.py:123`, which is replaced by tests proving token claims aren't trusted.

---

## 4. Updated permission matrix, security risks and tests

### 4.1 Permission matrix

**Organization roles** (`/v1/organizations/{org_id}/…`; every non-member gets 404):

| Action | owner | member | viewer | non-member |
|---|---|---|---|---|
| View organization and its members | ✓ | ✓ | ✓ | 404 |
| Edit name and address | ✓ | 403 | 403 | 404 |
| Create, list and cancel invitations | ✓ | 403 | 403 | 404 |
| Change a role (including to `owner`) | ✓ (at least one owner must remain) | 403 | 403 | 404 |
| Remove a member (including another owner, O5) | ✓ (at least one owner must remain) | 403 | 403 | 404 |
| Leave | ✓ (not the last owner) | ✓ | ✓ | n/a |
| Transfer ownership | ✓ | 403 | 403 | 404 |
| Accept or decline my invitation | the invitee only, matched by verified email; anyone else gets 404 | | | |
| Create a buyer or factory organization | any signed-in user, within the limits | | | |

**Platform staff** (`/v1/admin/…`; non-staff get 403):

| Action | staff viewer | staff member | staff owner |
|---|---|---|---|
| Organization directory, reading the catalog | ✓ | ✓ | ✓ |
| View one organization or its members (audited) | ✓ | ✓ | ✓ |
| Read the audit log | ✓ | ✓ | ✓ |
| Write the catalog | 403 | ✓ | ✓ |
| Change an organization's verification | 403 | ✓ | ✓ |
| Manage staff membership (staff organization endpoints) | 403 | 403 | ✓ |

Staff rights never apply to an organization's own routes; being owner of a buyer organization gives nothing in `/admin`.

### 4.2 Security risks and how they're handled

| Risk | How it's handled |
|---|---|
| Cross-organization access or guessing another organization's ids | Organization taken from the path and checked in the database; `org_id` required in queries (1.7); 404 for non-members and for targets outside the organization |
| Trusting role or organization claims in the token | Those claims are removed; a test sends a token falsely claiming `owner` and is refused |
| Raising your own privileges | Owner-only role changes; invitations can't grant `owner`; unknown request fields rejected (including `type: staff` and `verified`); no HTTP route creates a staff organization |
| Ownership transfer or last-owner races | Organization-row lock, promote before demote, test with two simultaneous sessions |
| Revoked access still working | Database check per request plus `sid` check (fix E) |
| Discovering which emails are registered | Invitation creation always answers the same way; acceptance mismatches return 404 |
| Invitation spam or phishing | Limits, a pending maximum, decline, the verified badge (O4) |
| Staff reading tenant data | Only through `/admin` endpoints, each audited (O6) |
| Setup script as a back door | Works once, enforced by the database index, and audited (fix F) |
| Tampering with the audit trail | Trigger blocks changes; the schema limits what can be written |
| Browser theft of tokens | O1 cookie, access token only in memory, cleared on logout |
| Abuse of organization creation | Per-IP and per-user Redis limits |

### 4.3 Backend tests (written before the code in each step)

1. **One permission matrix drives the access tests.** The matrix in 4.1 is stored as data. A parametrized test calls every organization route as owner, member, viewer and non-member of organizations A and B, and as staff viewer, member and owner. It checks the status code, and **for every refused write, that the database is unchanged** (a before-and-after snapshot of the rows).
2. **Guessed ids:** A's owner tries B's `user_id` and B's `invitation_id` under A's path and gets 404; B is unchanged.
3. **Tokens:**
   - a forged role claim is ignored;
   - a removed member gets 404 at once, and a demoted owner 403 at once;
   - a logged-out access token gets 401 at once;
   - a refresh-token reuse still revokes all the user's sessions (existing behaviour).
4. **Owners:**
   - last-owner refusals for demote, remove and leave;
   - transfer with each `previous_owner` option, done in one step;
   - two simultaneous mutual demotions leave at least one owner.
5. **Invitations:**
   - the same response for registered and unregistered addresses;
   - accepting with a different email, expired, cancelled, already a member, or twice simultaneously (exactly one membership);
   - only verified addresses see invitations;
   - re-inviting after expiry.
6. **Staff:**
   - graded permissions on the catalog and verification;
   - the setup script works once, refuses an unverified user, writes its audit event, and no HTTP path creates a staff organization.
7. **Audit:**
   - each action writes exactly one event with the expected fields;
   - a refused or rolled-back action writes none;
   - a test scans metadata and finds no email addresses, codes or tokens;
   - UPDATE and DELETE are rejected by the trigger;
   - admin reads of a single organization are recorded.
8. **Inventories:**
   - every route has an access classification;
   - the repository `org_id` rule from 1.7 holds.
9. **Limits:** organization and invitation creation return 429 with `Retry-After` and never exceed the limit under concurrency.

**Fix A: characterization tests (step 2.0) vs. target tests.**
- **Characterization tests** record today's behaviour and must **pass on unchanged code**. That includes `test_characterization_staff_viewer_can_write_catalog`, which asserts the **current** result: 201, write allowed.
- **Target tests** are written at the step that implements them, fail first, then pass.
- When a step changes a recorded behaviour, it **inverts that characterization test in the same diff**. Step 2.7 turns the staff-viewer test into "staff viewer gets 403".
- No `xfail` or skip markers are used; the suite has none, and Phase 1 relied on that.

### 4.4 Frontend tests and end-to-end scenarios
- **Component tests (Vitest):**
  - design system states;
  - accessibility checks with axe;
  - OTP input (paste, RTL with left-to-right digits);
  - role-aware rendering using fixtures from the generated types;
  - Arabic messages for each error code.
- **End-to-end tests (Playwright),** run in CI against the real FastAPI on the test database and test Redis, at desktop and mobile sizes, with axe on each screen:
  1. **E1:** a new user registers by OTP, sees the welcome screen, creates a buyer organization and lands on its home page.
  2. **E2:** a user with two organizations switches between them with no new code; the address and menu update.
  3. **E3:** an owner invites an address; that user registers, sees the invitation, accepts it, and the owner sees the new member.
  4. **E4:** a member demoted to viewer loses owner controls, and calling the API directly from the page returns 403.
  5. **E5:** after a removal, the removed member's next action shows the not-found page and the organization disappears from their switcher.
  6. **E6:** ownership transfer with demotion; then the last-owner refusal message in Arabic.
  7. **E7:** someone from organization B opens `/o/{A}/members` and sees the not-found page with no data shown.
  8. **E8:** a staff viewer sees the organization directory but no verify control; a staff member verifies an organization and the audit event appears.
  9. **E9:** the access token expires and is silently refreshed; after logout, the back button shows no data.
- **Reading OTP codes in end-to-end tests (O8):** I recommend a test-only email sender that writes codes to a temporary file. Configuration would accept it **only when `APP_ENV=test`** and refuse it elsewhere, enforced by the existing email-provider check. The alternative is reading the console log, which is fragile because addresses are masked there.

---

## 5. Implementation sequence

Each step is its own branch, review and PR, with CI green. Frontend steps start after the backend step whose contract they use.

| Step | Side | Content | Acceptance criteria |
|---|---|---|---|
| **2.0** | Backend | Characterization tests: catalog (6 endpoints, idempotency, staff 403, **staff viewer can write**), identity behaviour (refresh with an organization, `require_role`, OTP `organization_id`), route list snapshot. **No production code change.** | All pass on current code; CI green; the diff contains only tests. |
| **2.1** | Backend | Tokens and authorization core: new claims plus `sid` check, `/me` from the database, `OrgAccess` and `StaffAccess`, `require_role` and OTP `organization_id` removed, O1 cookie mode, contract notes. | Token and revocation tests (4.3 item 3) pass; affected characterization tests inverted in the diff; OpenAPI committed. |
| **2.2** | Frontend | Foundation: Vite, TypeScript (strict), lint, tokens and design system basics, RTL shell, API client and error mapping, type generation with the CI drift check. **Sign-in, code, registration, logout and refresh connected to the real API**; system pages. | Frontend CI job runs typecheck, lint, unit tests, build and type drift; end-to-end test E9 plus the sign-in and registration part of E1 pass against the real backend; axe clean. |
| **2.3** | Backend | Migration (3.1), audit writer, limits infrastructure. | Upgrade, downgrade and refusal tests pass; drift check clean; audit tests (4.3 item 7: trigger, fixed metadata) pass. |
| **2.4** | Backend, then frontend | Organizations: create, mine, get, update, with limits and audit. Frontend: welcome screen, create, switcher, home, profile. | Matrix rows for organizations; E1 and E2; 429 shown in Arabic. |
| **2.5** | Backend, then frontend | Members: list, role change, remove or leave, transfer. Frontend: members table and cards, confirmation dialogs, transfer dialog. | 4.3 items 2 and 4 including the concurrency test; E4, E5, E6. |
| **2.6** | Backend, then frontend | Invitations: owner side and invitee side, limits, audit. Frontend: invitation management, my invitations, header badge, welcome-screen integration. | 4.3 item 5; E3. |
| **2.7** | Backend, then frontend | Staff: setup script, graded staff permissions on the catalog (**invert the staff-viewer characterization test**), admin organization endpoints with audited reads, verification, audit-event read endpoint. Frontend: minimal staff workspace. | 4.3 item 6; E8. |
| **2.8** | Both | Hardening: the full permission matrix over all routes, inventory tests, a security review, accessibility and responsive review of every screen, docs (`PROGRESS.md`, READMEs, frontend README), Phase 2 risk table. | Completion gate below. |

## 6. Phase 2 completion criteria
1. Every endpoint in 1.3 exists, matches the 4.1 matrix, and the matrix test covers every route with nothing unclassified.
2. Organization-owned tables are only ever accessed through `org_id`-scoped functions or the documented exceptions, enforced by test.
3. No authorization decision reads token claims. Membership removal, demotion and logout take effect on the next request, proven by tests.
4. The invitation lifecycle is complete without email, reveals nothing about which addresses are registered, and is safe under concurrency.
5. Multiple owners, transfer and the last-owner rule are proven, including under concurrency.
6. Staff permissions are graded. The setup script works once and is audited. There's no HTTP route that grants staff.
7. Every sensitive action leaves exactly one audit event with only the allowed fields. The audit table rejects changes.
8. The migration's upgrade and downgrade are tested with refusals, and the drift check is clean.
9. The frontend:
   - covers every Phase 2 screen in 2.3 against the real API;
   - is Arabic RTL and works at mobile sizes;
   - has no axe violations at level AA or above;
   - shows no raw backend error messages.
10. CI runs backend checks, frontend checks (including the type drift check) and the end-to-end scenarios E1–E9 against the real backend. Everything is green.
11. Docs are updated, the remaining risks are listed, and nothing claims production readiness. Real Resend delivery is still recorded as unverified.

## 7. Open decisions (needed before the step shown)

| # | Decision | My recommendation | Needed by |
|---|---|---|---|
| **O1** | How the browser keeps the refresh token | HttpOnly Secure SameSite=Strict cookie on `/v1/auth`, frontend served from the same site as the API | 2.1 |
| **O2** | Frontend location | `frontend/` at the repository root | 2.2 |
| **O3** | Invitation expiry | 7 days | 2.6 |
| **O4** | Abuse limits | Organization creation 5 per hour and 20 per day per user. Invitation creation 30 per hour per organization. At most 100 pending invitations per organization. | 2.4 / 2.6 |
| **O5** | May one owner remove or demote another owner? | Yes, owners are peers (audited) | 2.5 |
| **O6** | Audit staff reads | Audit single-organization detail and member views, not the directory list | 2.7 |
| **O7** | Audit retention, erasure requests, IP addresses | Keep everything for now with no IP addresses; set a policy before launch | 2.3 |
| **O8** | Reading OTP codes in end-to-end tests | File sender allowed only when `APP_ENV=test` | 2.2 |
| **O9** | Emergency recovery if every staff owner is lost | A separate audited command requiring an explicit flag; or documented as a manual database procedure for now | 2.7 |
| **O10** | Arabic terms for organization, buyer, roles and staff | The table in 2.4 | 2.2 |
| **O11** | Can every member see other members' email addresses? | Yes, within the organization; invitation emails are owner-only | 2.5 |

I'll wait for your approval of this design and the O1–O11 decisions before starting step 2.0.

---

# Part C. Final approval with decisions O1–O11 (user, 2026-12-05 12:06 UTC, verbatim)

The Phase 2 revised design is approved, subject to the following final decisions and implementation constraints.

## 1. Final decisions: O1–O11

- **O1 — Refresh token:** Approved. Use an HttpOnly, Secure, SameSite=Strict cookie scoped to `/v1/auth`. The access token stays in memory only. Before implementation, document and implement CSRF protection, Origin validation, cookie behavior in local development versus production, and credentialed requests. Do not weaken production cookie security for local convenience.
- **O2 — Frontend location:** Approved. Use `frontend/` at the repository root.
- **O3 — Invitation expiry:** Approved. Invitations expire after 7 days.
- **O4 — Abuse limits:** Approved:
  - Organization creation: 5/hour and 20/day per user.
  - Invitation creation: 30/hour per organization.
  - Maximum 100 pending invitations per organization.
  - Enforce limits atomically and test concurrent requests.
- **O5 — Multiple owners:** Approved with safeguards. Owners are peers, and an owner may demote or remove another owner, provided at least one owner remains. Every change must be transactional, audited, and concurrency-tested.
- **O6 — Staff read auditing:** Approved. Audit reads of individual organization details and member lists, but not the organization directory.
- **O7 — Audit retention:** Temporarily retain audit events indefinitely during Phase 2, without IP addresses or secrets. Clearly document that a formal retention and data-erasure policy is a mandatory pre-launch requirement. Do not claim this is a finalized compliance policy.
- **O8 — E2E OTP testing:** Approved. Implement a test-only email sender that exposes OTP codes to the test environment. Enforce `APP_ENV=test` in configuration and tests so it cannot be enabled in development or production.
- **O9 — Staff recovery:** For Phase 2, document a manual, controlled database recovery procedure. Do not create an unaudited HTTP endpoint or an unrestricted recovery command.
- **O10 — Arabic terminology:** Approved, with one wording adjustment:
  - Organization: منشأة
  - Buyer: مشتري / علامة تجارية
  - Factory: مصنع
  - Owner: مالك
  - Member: عضو
  - Viewer: مشاهدة فقط
  - Invitation: دعوة
  - Platform staff: فريق Packly
- **O11 — Member emails:** Approved. Members can see other members' email addresses within their organization. Invitation email addresses remain visible only to owners.

## 2. Important design/ folder clarification

The root `design/` folder is a visual reference library, NOT an implementation template.

You must:
1. Inspect all 15 HTML mockups and `packly_design_system.md`.
2. Understand and reuse the visual language: colors, typography, spacing, layout, component shapes, hierarchy, and overall product identity.
3. Build a new, production-quality implementation in `frontend/`, inspired by those references.
4. Adapt every screen to Packly's actual workflows, permissions, API contracts, and Arabic RTL requirements.
5. Design missing screens (OTP, registration, invitations, welcome, errors, etc.) in the same visual language.
6. Improve accessibility, responsive behavior, keyboard navigation, contrast, focus states, and RTL handling wherever the references are deficient.

Do NOT:
- Copy the HTML mockups as the final application.
- Import anything from `design/` at runtime or build time.
- Move, rename, modify, or commit the `design/` folder.
- Treat mockup content or interactions as authoritative when they conflict with the backend design.

The `design/` folder must remain local and Git-ignored. Recreate the required design tokens and components in the frontend's own source code.

## 3. Additional implementation safeguards

- Before implementing O1, document the complete authentication and CSRF flow.
- Never trust organization IDs, roles, or permissions supplied by the client or token claims.
- Backend authorization remains the source of truth; hiding frontend controls is not security.
- Preserve the Phase 1 security guarantees and existing tests.
- Do not read, print, expose, or modify `.env` or secrets.
- Preserve the existing uncommitted `packly/.gitignore` change exactly. Never stage or commit it.
- Do not run migrations against the development database without my explicit approval.
- Do not send real emails or use real external services without my explicit approval.
- Do not claim production readiness at the end of Phase 2.

## 4. Execution rules

Start with **Step 2.0 only**.

Step 2.0 is characterization tests and repository inspection. It must not change production code, database schema, frontend files, or application behavior.

Before any implementation:
- Report the exact files inspected.
- Report the current branch, commit, and working-tree state.
- Confirm the `design/` folder remains untouched and Git-ignored.
- Confirm the existing `packly/.gitignore` change is preserved.
- Run the characterization tests and report their results.

Each subsequent step must have its own scope, tests, acceptance criteria, and review checkpoint. Do not silently skip steps or combine unrelated steps.

Do not stage, commit, push, merge, delete branches, or modify the development database without my explicit approval.

After Step 2.0, STOP and present the results. Wait for my approval before starting Step 2.1.

The objective is a real, secure, maintainable Packly SaaS with a coherent frontend—not merely passing tests or producing a large amount of code.
