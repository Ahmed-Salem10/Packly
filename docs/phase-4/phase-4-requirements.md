# Phase 4: Factory self-service — product requirements

Stage: **4B (implementation authorized 2026-12-08).** Decisions PD-1–PD-25 are approved (implementation plan 9).
Base: `main` (Phase 3 merged as PR #15, merge commit `d49637a`). Date: 2026-12-08.

Companion documents (same folder, same terms and IDs):
[technical design](phase-4-technical-design.md) ·
[threat model](phase-4-threat-model.md) ·
[implementation plan](phase-4-implementation-plan.md).

Conventions:
- Requirement IDs `R-xxx` are used by every document.
- Product decisions (PD-n) were approved on 2026-12-08; the approved rule
  for each is in the implementation plan, section 9, and governs wherever
  this document mentions options.
- Technical decisions (TD-n) are settled by the engineering design and
  listed in the implementation plan, section 10.
- **[verified]** = checked against the code on `main`; **[assumption]** =
  not checked.

## 1. Why this scope

The approved roadmap deferred to Phase 4 [verified in `docs/phase-2/`]:

- factory verification and its business consequences (Phase 2 shipped a
  badge and a staff switch only);
- moving catalog factories and capabilities from staff-run data to data the
  factory maintains;
- the factory portal screens (`design/packly_9`, `_1`).

RFQs, quotes, orders, production orders, buyer search and matching stay in
Phase 5+; AI matching in Phase 6. Row-level security stays deferred (Phase 2
decision: introduced with RFQs).

## 2. What exists today [verified]

| Area | Today | Gap |
|---|---|---|
| Sign-up | Email OTP registration and sign-in | none |
| Factory organization | `POST /v1/organizations` with `type: factory`; `verified` cannot be set (`extra="forbid"`) | no factory profile is created or linked |
| Catalog | `factories` (`org_id` unique, nullable; `name`; `governorate` free text; `wa_phone` unique, required; `kind`; `active`; `response_rate`; `avg_reply_min`) and `capabilities` (`product_type` free text; `summary`; `moq`; `lead_days`; `materials[]`, `printing[]` free-text tags; unused `embedding vector(1024)`); staff-only routes, idempotent, **not audited**; the staff service already refuses to link a non-factory org | no factory self-service, free-text vocabulary, no UI |
| Verification | `organizations.verified` boolean; `PUT /v1/admin/organizations/{id}/verification` (staff member+) toggles it for **any tenant org, buyers included**, audited `organization.verification_changed`; the staff page shows the switch for every org | no workflow, documents, reasons or notifications; nothing ties the flag to a review |
| Files | Org-scoped uploads (PDF, PNG, JPEG; 10 MiB; 1 GiB per org), magic-byte and PDF active-content checks, attachment-only downloads, audit, purge job | no UI, no malware scanning, no staff access to tenant files |
| Notifications | In-app + email via jobs; kinds registry; categories | verification kinds |
| Frontend | React, Arabic RTL, org pages, staff organization pages | no factory pages |

## 3. Roles

| Actor | Phase 4 rights |
|---|---|
| Factory owner | everything a member can do; submit and withdraw verification, and make a locked-field edit that opens a re-review (T7) (all PD-18) |
| Factory member | edit unlocked profile fields, capabilities and gallery; upload and prepare documents; cannot submit (PD-18 recommendation; under PD-18 (b) also submit) |
| Factory viewer | read only |
| Staff viewer | read factory data, the verification queue, and request documents (each view audited) |
| Staff member | decide verification requests and revoke, unless in conflict of interest (8.7); catalog administration under the invariants of 8.7 |
| Staff owner | as staff member, plus the override (T11) and vocabulary management (PD-14) |
| Buyer member | nothing new in Phase 4 |
| Outsider | the same 404 as any org they do not belong to |

## 4. Scope

### In scope (requirements)

| ID | Requirement |
|---|---|
| R-ONB | Guided onboarding after creating a factory org: basics → products → documents → submit. Each step can be skipped and resumed. Progress is derived from data, not stored. |
| R-PROF | Factory profile: display name, governorate, city, address, WhatsApp phone, kind (factory or distributor), description, year established, workforce band, delivery coverage, services. Staff-only fields (`active`, `response_rate`, `avg_reply_min`) are never writable by the factory. |
| R-CAP | Products and capabilities: packaging type, optional product type, summary, MOQ with unit, lead time, materials, printing methods, finishes, optional size range (PD-1). |
| R-GAL | Gallery images, PNG and JPEG only (limit PD-15). |
| R-DOC | Verification documents uploaded through Phase 3 storage; the required set is PD-2. |
| R-DASH | Basic factory dashboard (section 6). |
| R-VOC | Controlled vocabulary for packaging types, product types, materials, printing methods, finishes, services and governorates, with MOQ and lead-time units (section 7). |
| R-VER | Verification workflow: request history plus a grant for the current status (section 8). |
| R-LOCK | Critical fields are locked while a request is open (section 8.4). |
| R-STAFF | Staff queue and review page in the staff workspace; staff catalog writes and staff verification actions meet the mandatory invariants of section 8.7. |
| R-LEGACY | Legacy switch: buyers keep it; factories get refused (section 8.6). |
| R-SCAN | Uploaded files are malware-scanned behind a scanner interface and fail closed; production release depends on the benchmark (section 9; PD-17). |
| R-MIG | Existing free text and existing verified factories are migrated without data loss (section 10). |
| R-NOTIF | In-app and email notifications for verification outcomes (section 8.5; PD-11). |
| R-AUD | Every write is audited; staff document views are audited. |
| R-ISO | Tenant isolation: no factory route exposes another org's data or staff-only information. |

### Out of scope

- RFQs, quotes, orders, production orders, buyer directory and search,
  response-rate calculation (Phase 5+).
- Embedding generation, LLM calls, OCR, document extraction (Phase 6).
- Row-level security; payments; government registry checks; org deletion;
  public factory pages.
- A separate machines inventory (PD-20).
- A formal appeal workflow (PD-6).

## 5. User journeys

- **J1 Onboarding.** Sign up → create a factory org → setup page while
  required items are missing → basics (creates the profile) → at least one
  capability → documents → review the checklist → submit (owner, PD-18). The
  submit button is enabled only when the server reports
  `ready_to_submit = true`.
- **J2 Editing.** Members edit any section from the dashboard. Every save
  carries the row `version`. A stale version gets 409 `version_mismatch`
  and the UI reloads.
- **J3 Staff review.** Staff open the queue (oldest first) → the request page
  → download each document (audited) → mark each document accepted or
  needing changes → approve, request changes, or reject with reason codes
  (PD-5).
- **J4 Correction.** After "changes requested" the factory replaces the
  flagged documents and edits unlocked fields, then submits a new request.
  Earlier requests stay read-only in the history.
- **J5 Revocation.** Staff revoke a grant with a reason. The badge
  disappears; the factory may submit again (PD-4).
- **J6 Change after verification.** A verified factory edits a locked
  field. The behaviour is PD-7 (re-review policy).

## 6. Basic factory dashboard (R-DASH)

Built only from Phase 4 data. Every card links to the screen that resolves
it.

| Card | Shows | Source (technical design 4.1) | Who sees it |
|---|---|---|---|
| Verification | Display state (8.2), date, the latest reason codes, the factory-visible staff note (PD-9), and the single next action | `GET .../verification` | all factory roles; actions only for the roles allowed to do them |
| Completeness | Required and recommended items, each done or missing; "x of y required items done" | `GET .../factory/overview` | all factory roles |
| Capabilities summary | count, packaging types covered, MOQ range per unit, lead-time range, entries using deactivated values | same | all factory roles |
| Missing documents | per required document type: missing, uploaded, accepted, or needs replacement (with reason) | same | all factory roles |
| Required actions | ordered list derived from the cards above | same | all factory roles; viewers without buttons |
| Team | member count; pending invitations (owners only, because the existing API is owner-only [verified]) | existing members and invitations APIs | as today |

Required completeness items: basics (name, governorate, WhatsApp phone,
kind), at least one capability, delivery coverage, every required document
type (PD-2). Recommended: description, a gallery image, city and address,
services.

Excluded: RFQ, quote and order figures, response rate, revenue, capacity,
time series.

States: skeleton while loading; per-card error with retry; an empty state
that explains the next step.

## 7. Controlled vocabulary (R-VOC)

| List | Values managed by | Changes |
|---|---|---|
| packaging_type, product_type (each product type belongs to one packaging type), material, printing_method, finish, service | staff with vocabulary permission (PD-14) | add, rename labels, reorder, deactivate, reactivate |
| governorate | seeded with the 27 Egyptian governorates; read-only in the app | migration only |
| MOQ unit, lead-time unit | code-level lists (TD-3); values PD-12 | code change |

Rules:
- Every value has a stable code (immutable), a required Arabic label, an
  optional English label and a sort order.
- **No deletion.** A deactivated value cannot be newly selected. It stays on
  existing entries, shown as "no longer offered", and the dashboard asks the
  factory to choose a replacement.
- All management changes are audited.
- Seed values PD-12, factory suggestions PD-13, governance PD-14.

## 8. Verification (R-VER, R-LOCK, R-LEGACY)

### 8.1 Two separate records

- **Requests are history.** Each submission is a request. Status is one of
  `submitted`, `approved`, `changes_requested`, `rejected` or `withdrawn`.
  Kind is `review` (the factory has no active grant) or `re_review` (it
  does), fixed when the request is created.
- **The grant is the current status.** A factory is verified exactly when
  it has an **active grant**. Grant kinds: `review` (created by an
  approval), `override` (staff owner), `migrated` (factories verified before
  Phase 4). Grants are never deleted; revocation marks one inactive.
- `organizations.verified` stays for reads. For factory orgs the database
  forces it to equal "has an active grant" (technical design 3.3).
- No separate organization status is stored; the display state is derived.

### 8.2 Display state (derived) and badge

Evaluated in this order; the first match wins:

| Display state | Derived from | Badge | Factory can |
|---|---|---|---|
| under_review | (1) open `review` request | "Under review" (not a verification badge) | edit unlocked fields; withdraw (owner) |
| verified_re_review | (2) active grant + open `re_review` request | **Verified** (kept) + "change under review" shown to the factory only | edit unlocked fields |
| verified | (3) active grant, no open request | **Verified** + date | edit; locked-field edits follow PD-7 |
| revoked | (4) no active grant; the latest verification event is a T10 revocation | none; history shows the revocation and its reason | edit; submit (cool-down PD-4) |
| action_needed | (5) the latest verification event is a `changes_requested` decision (withdrawals are not events) | "Action needed" | edit; replace documents; submit (cool-down PD-4) |
| rejected | (6) the latest verification event is a rejection: T6, or T9 together with the revocation it causes | none | edit; submit after cool-down (PD-4) |
| unverified | (7) no verification event yet | none | edit; submit |

**Verification events, not timestamps.** Each decision (T4, T5, T6, T8, T9),
each T10 revocation and each grant creation (T4, T11, M4) takes the next
value of a per-organization counter, under the organization lock (technical
design 3.3). Values never repeat within an org, so "latest" has no ties. T9
is **one** event: its revocation is recorded against the rejecting request
and does not take its own value, so a rejected re-review shows `rejected`;
(the full allocation design is technical design 3.6)
a separate T10 revocation shows `revoked`. Withdrawals (T2, and the system
withdrawal inside T10) are not events.

Who sees the badge: every factory role sees its own org's state; staff see
every org's; buyers see nothing in Phase 4 (PD-8 defines Phase 5 effects).
Only `verified` and `verified_re_review` have `organizations.verified = true`.

### 8.3 Transitions

Actors: **O** factory owner (PD-18 recommendation; under PD-18 (b) also
M for T1, T2 and T7), **M** factory member, **S** staff member
or owner without a conflict of interest (8.7; definition PD-10), **SO** staff
owner, also subject to the conflict-of-interest check.

| # | Action | Actor | From | Guard | Effect (one transaction) | Audit | Notified (PD-11) |
|---|---|---|---|---|---|---|---|
| T1 | submit | O | no open request | required items complete; documents clean (R-SCAN); cool-down (PD-4); quota | new request `submitted`: kind `review` without an active grant; kind `re_review` with one (used by a verified factory to replace documents, PD-7) | `verification.submitted` | staff (in-app) |
| T2 | withdraw | O | `submitted`, kind `review` | — | `withdrawn`; locks released | `verification.withdrawn` | — |
| T3 | review a document | S | `submitted` | document belongs to the request | document `accepted` or `needs_changes` | `verification.document_reviewed` | — |
| T4 | approve (review) | S | `submitted` `review` | every required document accepted; no active grant | `approved`; grant `review` created; org verified | `verification.approved` | O, M (in-app + email) |
| T5 | request changes | S | `submitted` `review` | ≥1 reason (PD-5) and ≥1 flagged item | `changes_requested` | `verification.changes_requested` | O, M |
| T6 | reject (review) | S | `submitted` `review` | ≥1 reason | `rejected` | `verification.rejected` | O, M |
| T7 | locked-field edit by a verified factory | O (PD-18) | active grant, no open request | PD-7; limits PD-23; evidence PD-22 | if PD-7 = (a): the edit is saved and a `re_review` request is created by the system, carrying the documents of the latest approved request (status `pending`). A `migrated` or `override` grant has no approved request: what evidence such a re-review needs is PD-22 (approved, implementation plan 9) | `factory.profile_updated` + `verification.submitted` | staff (in-app); O, M (in-app) |
| T8 | approve (re-review) | S | `submitted` `re_review` | active grant; every document **attached to this request** accepted (a re-review checks the change, not the full set again); whether a re-review with no attached documents can be approved is PD-22 | `approved`; grant unchanged | `verification.approved` | O, M |
| T9 | reject (re-review) | S | `submitted` `re_review` | ≥1 reason | `rejected`; under PD-7 (a) the grant is also revoked in the same transaction, recorded against this request (one event, 8.2); under (b) it is kept | `verification.rejected` (+ `verification.revoked`) | O, M |
| T10 | revoke | S | active grant | ≥1 revocation reason | grant revoked; an open `re_review` is set to `withdrawn` by the system | `verification.revoked` | O, M |
| T11 | override grant | SO | no active grant, no open request | reason `staff_override` + a required note | grant `override` created | `verification.override_granted` | O, M |

Under the PD-7 recommendation (a), `changes_requested` is not allowed for a
`re_review` (a CHECK if adopted) and a factory cannot withdraw a
`re_review`. If PD-7 chooses another option, T1, T7, T9 and this paragraph
are updated together.

**Re-review initiation and limits.** Only T1 and T7 open a `re_review`,
both by the actor PD-18 allows (recommended: the owner; a member's
locked-field edit on a verified factory is then refused with 403
`verification_owner_required`, and members keep editing unlocked fields and
preparing documents). Fixed, not a policy: while any request is open, T1 is
refused (409 `verification_already_open`) and a locked-field edit is refused
(409 `verification_field_locked`). Whether re-reviews have a quota or a
cool-down, and whether locked profile edits (T7) and document replacement
(T1 `re_review`) have different limits, is PD-23 (approved, implementation plan 9).
Every other combination is refused: 403 for a wrong role, 409
`verification_state_changed` for a wrong state.

**Concurrency.** Every transition locks the organization row first, then
changes the request with a guarded update
(`WHERE id = :id AND status = 'submitted'`). Two staff deciding → one wins,
the other gets 409. Two submissions → one wins (the one-open-request index is
the final guard). Withdraw vs decision → serialized by the org lock.
Revoke vs re-review approval → serialized; the later one gets 409.
Submit vs a locked-field edit → serialized; the edit sees the new open
request and is refused.

### 8.4 Critical-field locking (R-LOCK)

While a request is open (`submitted`):

| Field | Why it matters to verification | Locked |
|---|---|---|
| `organizations.name` (factory orgs) and `factories.name` | the legal name staff compare with the commercial register and tax card | **yes** |
| `factories.kind` | decides what is verified: manufacturer or trader | **yes** |
| `governorate` | registration location shown on the register | **yes** |
| `address`, `city` | the registered address is on the commercial register | PD-3 (approved, implementation plan 9) (recommended: lock) |
| documents attached to the request | the evidence; files are immutable | **yes** (cannot be detached or deleted) |
| WhatsApp phone, description, year, workforce, coverage, services, capabilities, gallery, uploads not attached to the request | not on the documents | editable |

A locked-field edit while a request is open gets 409
`verification_field_locked` and names the fields.

- **Withdraw** (T2): allowed while the `review` request is `submitted`;
  locks are released at once.
- **Resubmission**: a new request with a fresh snapshot. Documents marked
  `accepted` may be reused (the same immutable files). Documents marked
  `needs_changes` must be replaced; the server refuses otherwise.
- **Verified factory**: locked-field edits follow PD-7, by the actor PD-18
  allows, within the limits of PD-23; the evidence for `migrated` and
  `override` grants is PD-22.
- **Staff edits**: section 8.7.

### 8.5 Reasons, notes and notifications

- Reason codes per decision type: decided (implementation plan 9) PD-5.
- Staff note visible to the factory, and an internal note: PD-9.
- Conflict of interest: enforced server-side on every staff verification
  action (mandatory, 8.7); what counts as a conflict is PD-10; whether it
  also applies to staff catalog writes is PD-25.
- Emails for T4–T6 and T8–T11: whether they are mandatory or opt-out is
  PD-11. Templates contain no factory-supplied text and no notes.
- Appeal: PD-6.

### 8.6 Legacy switch (R-LEGACY)

Buyers keep the legacy verification flag (owner decision). Factory
verification is always backed by a grant.

| Org type | `PUT /v1/admin/organizations/{id}/verification` from Step 4.4 |
|---|---|
| buyer | unchanged: staff member+, audited `organization.verification_changed`; marked `deprecated` in OpenAPI |
| factory | refused: 409 `verification_workflow_required`; factory verification changes only through T1–T11 |
| staff | 404 (unchanged) |

The staff UI shows the switch only on buyer orgs, and the workflow on factory
orgs. The endpoint is removed when buyer verification gets its own design
(later phase).

### 8.7 Staff catalog and staff verification security (mandatory)

These invariants are requirements, not options. Only the items marked PD
are policy.

| # | Invariant |
|---|---|
| S1 | Every staff catalog write (create factory, update factory, add capability, update capability) records exactly one audit event per effect, in the same transaction as the write. |
| S2 | Audit metadata uses the registered action list and its exact key set (`core/audit.py` [verified]); no free text, names, phones or notes. |
| S3 | A verified factory never stays verified after a change to `name`, `kind`, `governorate` (and `address`/`city` if PD-3 locks them) or to its organization link, unless the policy chosen in PD-24 explicitly permits it. |
| S4 | `name`, `kind`, `governorate` and `org_id` are handled by the table below, identically on factory and staff routes. |
| S5 | Link, unlink and relink validate: the target org exists, is of type `factory`, is not linked to another factory; neither the old nor the new org has an open request; the actor is staff member or higher and passes S6–S7 (PD-25). Linking an existing staff-created row is PD-19. |
| S6 | A staff actor in conflict of interest (definition PD-10) cannot review a document, decide, revoke or override that factory's verification (T3–T6, T8–T11). Whether the same applies to staff catalog writes is PD-25. |
| S7 | Conflict-of-interest checks run on the server inside the action's transaction, after the organization lock; the UI only hides buttons. |
| S8 | A failed or refused write leaves no audit event, no sequence value, no grant or request change and no notification (one transaction, rolled back as a whole). |

| Change | Open request on the org | Active grant, no open request | Neither |
|---|---|---|---|
| `name`, `kind`, `governorate` (+ `address`, `city` per PD-3) — factory route | 409 `verification_field_locked` (fixed) | T7 per PD-7 / PD-18 / PD-22 / PD-23 | allowed, audited |
| the same fields — staff route | 409 `verification_field_locked` (fixed) | PD-24 | allowed, audited |
| `org_id` link, unlink or relink — staff route only | 409 on the old or the new org (fixed) | PD-24 (old or new org) | allowed per PD-19, audited |

## 9. File scanning (R-SCAN)

- Every upload is scanned through a `Scanner` interface. The candidate
  design scans synchronously, before the file is stored; the PD-17 fallback
  may make it asynchronous (a pending state in which the file cannot be
  used). If the scanner is unavailable or times out, the upload is
  refused with 503 `scanner_unavailable` and nothing is stored (fail
  closed).
- Production refuses to start without a configured scanner.
- **Production release depends on the benchmark** in the implementation
  plan, Step 4.B. No benchmark has been run; the synchronous design is
  **not production-ready until measured**. If the benchmark fails, PD-17
  decides the alternative.
- Whether the scanning infrastructure and its resources are acceptable for
  the first release is decided (implementation plan 9) PD-17.

## 10. Data migration (R-MIG)

- Free-text governorates, product types, materials and printing values are
  mapped to vocabulary codes by exact (case- and whitespace-insensitive) or
  alias matches only. There is no fuzzy matching.
- Unmatched or partly matched values are kept verbatim in an archive and
  flagged. Staff map them later by hand; every mapping is audited.
- Factories verified before Phase 4 receive a `migrated` grant. Verified
  buyers are unchanged.
- The migration is forward-only. Rollback means restoring the pre-migration
  backup (technical design 9).

## 11. Permission matrix

`R` read, `W` write, `—` refused (404 for outsiders, 403 for insiders without
the role).

| Resource / action | F owner | F member | F viewer | Buyer / other org | Staff viewer | Staff member | Staff owner |
|---|---|---|---|---|---|---|---|
| Profile read | R | R | R | — | R | R | R |
| Profile write (unlocked fields) | W | W | — | — | — | W (admin route, staff member+ [verified]) | W |
| Locked fields while a request is open (factory and staff routes alike) | — | — | — | — | — | — | — |
| Locked-field edit on a verified factory, no open request (opens a re-review, T7) | W (PD-18) | — (W if PD-18 = b) | — | — | — | per PD-24 | per PD-24 |
| Link or unlink a factory row to an org (S5; PD-19; verified factories PD-24; conflict PD-25) | — | — | — | — | — | W | W |
| Staff catalog writes: create/update factory, add/update capability (audited, S1–S8; conflict PD-25) | — | — | — | — | — | W | W |
| Staff-only fields | — | — | — | — | R | W | W |
| Capabilities | W | W | R | — | R | W | W |
| Gallery (delete: owner any, member own uploads [verified rule]) | W | W | R | — | — (no staff route in Phase 4) | — | — |
| Request documents | W (upload) | W (upload) | R | — | R (request-scoped, audited) | R (request-scoped, audited) | R (request-scoped, audited) |
| Dashboard / overview | R | R | R (no actions) | — | — (staff use the request page) | — | — |
| Submit verification, `review` or `re_review` (PD-18) | W | — (W if PD-18 = b) | — | — | — | — | — |
| Withdraw `review` request (PD-18) | W | — (W if PD-18 = b) | — | — | — | — | — |
| Review documents / decide / revoke (conflict of interest refused server-side, 8.7; definition PD-10) | — | — | — | — | — | W | W |
| Override grant (conflict-of-interest check, 8.7) | — | — | — | — | — | — | W |
| Verification history (factory view: no internal note, no staff identities) | R | R | R | — | R (full) | R (full) | R (full) |
| Vocabulary read | R | R | R | R | R | R | R |
| Vocabulary manage (PD-14) | — | — | — | — | — | per PD-14 | W |
| Legacy switch, buyer orgs | — | — | — | — | — | W | W |
| Legacy switch, factory orgs | 409 for everyone | | | | | | |

## 12. UX requirements

- Arabic first, RTL, existing design tokens; works at 360 px; tables become
  cards on mobile.
- Loading, empty, error (code-based message) and success states on every
  list and form. Upload errors are shown with their server codes, including
  `scanner_unavailable`.
- axe passes on every page; onboarding can be completed with the keyboard
  only.
- Factory orgs get these navigation entries: Dashboard, Profile, Products,
  Gallery, Documents and verification, Team, Settings. Buyer navigation is
  unchanged.
- Staff navigation adds: Verification queue (with count), Vocabulary,
  Unmapped legacy values.

| Screen | Route |
|---|---|
| Factory dashboard | `/o/:orgId` (factory orgs) |
| Setup | `/o/:orgId/factory/setup` |
| Profile | `/o/:orgId/factory/profile` |
| Products and capabilities | `/o/:orgId/factory/products` |
| Gallery | `/o/:orgId/factory/gallery` |
| Documents and verification | `/o/:orgId/factory/verification` |
| Staff queue / review | `/admin/verification`, `/admin/verification/:requestId` |
| Staff vocabulary / unmapped values | `/admin/vocabulary`, `/admin/vocabulary/unmapped` |

## 13. Assumptions

- Arabic-only UI; Egypt-only governorates [assumption].
- One factory profile per factory org (`factories.org_id` unique) [verified].
- Packly has never been deployed, so no production data or files exist
  [assumption: based on the owner's statements; the repository cannot prove
  it].
- External consumers of the staff catalog API: **unknown**. Only the
  repository was checked, where nothing outside the tests calls these
  routes [verified]; see PD-16.
