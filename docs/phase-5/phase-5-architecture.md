# Phase 5: RFQ, quotations, award and orders — architecture (Phase 5A, revision 4)

Planning only. Paths are relative to `packly/src/packly/` unless they start
with `frontend/` or `docs/`. **[P4]** marks code that exists only on the
unmerged Phase 4 branch (`a178c83`); Phase 5 is implemented after it merges
(PD5-38).

## 1. Principles

1. Modular monolith, as today: new modules under `modules/`; no new service, queue, email provider or runtime dependency.
2. Business rules live in services and are re-proved by PostgreSQL wherever a race or a bug could break them.
3. One transaction per user action, committed by the router (`try … await db.commit() except BaseException: await db.rollback()`) or by `IdemContext.complete()` for keyed actions.
4. Audit events, order events, notifications and jobs are written **inside** the business transaction (`audit.record`, `notify`, `enqueue` only add rows and flush; `notify()` flushes and calls `queue_email` without committing — `modules/notifications/service.py`), so they exist if and only if the change commits.
5. Lower modules never import higher ones; reverse calls use hook lists, as Phase 4 does (`files_router.DELETE_HOOKS`, `verification.service.TRANSITION_HOOKS`).
6. Time: deadline checks use the database clock read **after** the locks (PD5-43); Cairo dates are computed in SQL (PD5-24).

## 2. Existing architecture reused

| Concern | Existing code | Phase 5 use |
|---|---|---|
| IDs, timestamps | `core/models.py` `IdMixin` (UUIDv7), `TimestampMixin`, naming convention | all new tables |
| Authentication | `modules/identity/deps.py` (bearer token, live session, verified user) | all routes |
| Tenant access | `OrgAccess(min_role)`: 404 non-member, 403 below role | `BuyerOrgAccess` (new, mirrors **[P4]** `FactoryOrgAccess`), `FactoryOrgAccess`, `OrgAccess` for orders |
| CSRF | `core/csrf.py` guards `/v1/auth` only; other routes use the bearer token | unchanged |
| Idempotency | `core/idempotency.py`: key required, scope = user ID, hash = method + path + body; the key row is inserted **in the business transaction** and completed by `complete()`, which commits; a duplicate waits on the unique index and then replays; failures roll the row back | keyed creates; `begin()` after access, before locks (PD5-48); retention (PD5-31). Existing keyed endpoints: `POST /v1/factories` (`modules/catalog/router.py`) and **[P4]** the capability create (`capability_router.py`) |
| Optimistic concurrency | `version` columns, `version_mismatch` 409 (**[P4]**) | every mutable aggregate |
| Row locks | **[P4]** `lock_org` (`SELECT … FOR UPDATE`, `populate_existing`); identity member changes lock the organization row `FOR UPDATE` (`identity/repository.py get_organization_for_update`, `invitation_service._lock_for_invitee`, `_lock_org`) | section 4 |
| Audit | `core/audit.py` append-only `audit_events`, metadata allowlist mirrored by a CHECK | section 8 |
| Errors | `core/errors.py` `AppError(code, message, status)` | API contracts section 1.5 |
| Pagination | `core/pagination.py` keyset cursor `(created_at, id)` | all lists |
| Rate limits | `core/protection.py` `require_quota`, `core/user_limits.py` | section 9 |
| Jobs | `runtime/jobs/enqueue.py` (transactional), unique `dedupe_key` per kind, retries, `runtime/jobs/schedule.py` slot-deduplicated schedules, `runtime/jobs/maintenance.py` | section 6 |
| Notifications | `notify()`: in-app row + `queue_email` in the same transaction; `KINDS` with UUID-only data keys (≤ 1 KiB); `CATEGORIES` with opt-out flags | section 7 |
| Email | `runtime/email/service.py` send job (8 attempts, 30 s–30 min backoff, provider idempotency key), `templates.py` | templates without prices |
| Files | `modules/files/router.py`, `core/storage.py`; **[P4]** `purpose`, scanning, `DELETE_HOOKS`, request-scoped download (`modules/verification/admin_router.py download_document`) | section 5.3 |
| Vocabulary, units | **[P4]** `vocabulary_values` with `(id, list)` and `(id, parent_id)` uniques; `modules/catalog/units.py` | item specifications |
| Factory profile | **[P4]** `modules/catalog/models.py` `factories`, `factory_values` (coverage, services), `capabilities` | directory (section 5.1) |
| Verification | **[P4]** `organizations.verified` ⇔ active grant | eligibility at invitation and award |
| Conflict-of-interest pattern | **[P4]** `modules/identity/conflicts.py` (staff vs. reviewed organization) | buyer–factory shared-member check |
| Metrics, logs | `core/metrics.py`, `structlog` with request and correlation IDs | section 10 |
| Migrations | Alembic; downgrades refuse with data (`MigrationBlockedError`, **[P4]** `d5e1a7c3f9b4`); append-only trigger function (`8c4f2d6e9a71`) | data model section 6 |
| OpenAPI drift | `tests/test_openapi.py` (regenerate with `PACKLY_WRITE_OPENAPI=1`), `npm run api:check` | every step |
| Frontend | React 19, react-router 8 lazy routes (`app/router.tsx`), TanStack Query (`features/*/queries.ts`), `api/http.ts` typed from `openapi.json`, react-hook-form + zod, Radix, `lib/messages.ts`, `app/nav.ts` per organization type | section 11 |

**Gaps Phase 5 handles:** no buyer-visible factory list (PD5-02, PD5-40); no
idempotency-key retention (PD5-31); no business timezone (PD5-24); downloads
are organization-only (scoped routes, section 5.3); `OrgAccess` has no
organization-type check on `main` (`BuyerOrgAccess`).

## 3. Modules

```
modules/sourcing/            # RFQs, directory, invitations, quotations, award (Steps 5.1–5.3)
  models.py                  # rfqs, rfq_items, rfq_item_finishes, rfq_item_attributes, rfq_attachments,
                             # rfq_invitations, quotations, quotation_revisions, quotation_items,
                             # quotation_charges, quotation_attachments, rfq_awards
  deps.py                    # BuyerOrgAccess; invitation-in-factory lookup
  clock.py                   # db_clock(session), cairo_today(session) — separate statements (PD5-43)
  locks.py                   # lock helpers in the global order (section 4)
  money.py                   # Decimal rounding and totals (pure)
  rfq_service.py             # draft, publish, extend, close, cancel, duplicate, record_due_close
  directory_service.py       # listing toggle, directory query (public fields only)
  invitation_service.py      # invite, view, accept, decline, revoke
  quotation_service.py       # draft, from-current, discard, submit, withdraw
  visibility.py              # buyer visibility: current + superseded; withdrawn revisions as history (PD5-21, PD5-41, PD5-57)
  award_service.py           # comparison read model, award; on_order_ended hook (5.4)
  closing.py                 # job: record due closes; reminders (5.5)
  notify.py                  # notification producers
  buyer_router.py            # /v1/organizations/{org_id}/rfqs…, /factory-directory
  factory_router.py          # /v1/organizations/{org_id}/rfq-invitations…, /factory/rfq-listing
  staff_router.py            # /v1/staff/sourcing… read-only, audited (Step 5.5, PD5-14)
modules/orders/              # order snapshot and lifecycle (Steps 5.3–5.4)
  models.py                  # orders, order_items, order_charges, order_documents, order_events
  snapshot.py                # AgreedTerms dataclass, canonical JSON, sha256
  service.py                 # create_from_award (5.3); confirm, decline, start, complete, cancel, request_completion (5.4)
  notify.py
  router.py                  # /v1/organizations/{org_id}/orders…
```

### 3.1 Dependency rules

- `sourcing` imports `identity`, `catalog` **[P4]** (vocabulary and the factory profile, read-only), `files`, `notifications`, `core`, and `orders.service.create_from_award` with `orders.snapshot.AgreedTerms`.
- `orders` imports `identity`, `files`, `notifications`, `core`; it **never imports `sourcing`**. When an order ends without completion, `orders.service` calls `ORDER_TRANSITION_HOOKS`; `sourcing` registers `on_order_ended`, which ends the award and returns the RFQ to `closed` (R10) in the same transaction (Step 5.4).
- `files` gains two purpose values; `sourcing` and `orders` register `DELETE_HOOKS` that refuse deleting referenced files.

## 4. Transactions, locks and time

### 4.1 Global lock order

**idempotency key (keyed actions) → organization rows (`FOR SHARE`, sorted by
ID) → RFQ → invitation → quotation → award → order.** Every transaction takes
the subset it needs in this order; IDs needed for later locks are read
without locks first and everything is re-read under the locks
(`populate_existing`). Then the database clock is read (PD5-43).

Why it is deadlock-free with existing code: identity member changes and
**[P4]** verification transitions lock an organization row `FOR UPDATE`
first and never touch Phase 5 rows; Phase 5 takes organization rows first
and only `FOR SHARE`. Share locks block those writers until commit (demonstrated in a scratch
schema on 16.16: `FOR SHARE` blocked both an `UPDATE … SET verified` and an
identity-style `SELECT … FOR UPDATE` of the same row, while `FOR KEY SHARE`
did **not** block the update, so `FOR KEY SHARE` must not be used). The real
lock paths are proved by C-09 and C-12. The closing job and order
transitions take no organization lock (a subset of the order). The
idempotency insert waits for a concurrent duplicate before any row lock is
held (PD5-48).

### 4.2 Transaction table

| Action | Locks in order | Writes in the same transaction |
|---|---|---|
| RFQ draft create, duplicate (keyed) | key | rfq + children; audit; key |
| Draft edit, delete | rfq | rfq, children |
| Publish, extend, early close | rfq | rfq; audit; notifications (extend, close) |
| Cancel | rfq (R7 first if due) | rfq; audit; notifications |
| Closing job (per RFQ) | rfq (`FOR UPDATE SKIP LOCKED` in the scan, then re-checked) | R7 effects |
| Listing toggle | factory organization (`FOR SHARE`), factory profile row | profile; audit |
| Invite (keyed) | key → buyer and factory organizations (share, sorted) → rfq (**exclusive**) | invitations; audit each; notifications |
| Accept, decline | rfq (share) → invitation | invitation; audit; notification |
| Revoke | rfq (share) → invitation → quotation (if any) | invitation, deleted draft; audit; notification |
| Draft save, from-current, discard | rfq (share) → invitation (share) → quotation | quotation, draft revision and children |
| Submit (keyed) | key → rfq (share) → invitation (share) → quotation | superseded and submitted revisions, pointer; audit; notification |
| Withdraw | rfq (share) → invitation (share) → quotation | quotation; audit; notification |
| Award (keyed) | key → buyer and factory organizations (share) → rfq → invitation (share) → quotation | R7 if due; award; rfq; order + snapshot + event; audit; notifications |
| Order transition (O2–O8) | rfq → award → order | order, event; audit; notifications; on an end before completion the hook writes rfq and award |
| Completion request (O10) | order | order, event; audit; notification |
| Staff support read or download (E44–E48) | none | audit event only (the read itself writes nothing else) |
| Deadline reminder send (job `sourcing.deadline_reminder`) | rfq (share) → invitation; then a fresh due check on the database clock | delivery ledger row (`rfq_reminder_deliveries`, insert-or-nothing); notification; email message and `email.send` job |

RFQ-level writes take the RFQ exclusively; factory-side writes take it
shared, so factories do not block each other but cannot interleave with a
close, cancel or award. **Invite is the exception on the buyer side that
matters for correctness:** it takes the RFQ exclusively (the code since
Step 5.2, test plan C-04). Under share locks two concurrent invites both
passed the duplicate check (the partial unique index then failed one with a
500) and could together exceed the cap of 30 active invitations, which no
constraint enforces. The order is still organizations (share) → RFQ, so no
new deadlock path.

### 4.3 Deadline rule (PD5-43)

After all locks, the service runs `SELECT clock_timestamp()` as its own
statement and uses that value for every deadline and Cairo-date check of the
transaction. Verified on PostgreSQL 16.16 with a submission transaction that
started before the deadline and waited on the RFQ lock until after it:

| Check | Lock released without change | Lock holder committed a close |
|---|---|---|
| `now() < quote_deadline` | **accepted** (wrong) | accepted (wrong) |
| `clock_timestamp()` inside the `SELECT … FOR SHARE` | **accepted** (wrong: the select list is computed before the lock wait and re-computed only when the row changed) | refused |
| separate `SELECT clock_timestamp()` after the lock | refused | refused (and the status is `closed`) |

**What is established and what is not.** The probe shows the PostgreSQL
behaviour in a scratch schema; it does not prove the real service. The race
is considered closed only when C-03, C-11, C-13 and DB-21 pass against the
real migrations and services (Step 5.2, award case Step 5.3). The remaining
analysed interleavings: (1) a submission whose clock read precedes the
deadline commits slightly after it — allowed, and any close or award waits
for it because both need the RFQ exclusive lock while the submission holds
it shared, so an award never misses such a submission (C-13); (2) a buyer
read between the deadline and that commit may not show the submission yet —
a stale read, not a wrong award; (3) a deadline extension and a submission
serialise on the RFQ lock. No application-server clock is ever used.

A submission that waits on a lock until after the deadline is therefore
refused with `deadline_passed` (or `rfq_not_published` when the close
committed first). The submit trigger sets `submitted_at` from
`clock_timestamp()` and refuses a value at or after the deadline (INV-21), so
the rule holds even if a service path forgets it. Decision time is the clock
read; the commit follows within the same transaction, and a close that wants
the RFQ lock waits for that commit, so every submitted revision has
`submitted_at < quote_deadline ≤ closed_at`.

### 4.4 Recording a due close (PD5-44)

`record_due_close(rfq)` runs under the RFQ's exclusive lock: if the status is
`published` and the clock ≥ `quote_deadline`, it sets `closed`,
`closed_at = quote_deadline`, `close_reason = deadline`, `closed_by` NULL,
writes audit `rfq.closed` (actor system) and the `rfq.closed` notifications.
Callers: the closing job, award (A1) and cancel (R9). Whoever runs it first
writes the notifications; the others find `closed` and do nothing. Reads never
write: they compute the effective status.

## 5. Read models and cross-organization access

### 5.1 Directory (PD5-02, PD5-40)

Query: factory organizations with `verified = true`, a **[P4]** profile with
`rfq_listing = true`, filtered by packaging type (capabilities), governorate
(profile governorate or coverage) and name; ordered by name then ID; keyset
pagination. Returned fields are exactly the public list of FR-DIR-03; the
response schema has no other fields, so a later profile column cannot leak by
accident (S-09 checks the field set).

### 5.2 Visibility (PD5-21 open quotations, PD5-41, PD5-57)

No sealed period in v1. Buyer routes E28–E32 and the comparison show, at any
RFQ state after publication: the **current** revision of each `submitted`
quotation; its **superseded** revisions with contents, marked as history; for
a `withdrawn` quotation its previously submitted revisions with contents,
marked withdrawn (PD5-57 b); never a draft. The comparison and the award
contain only `submitted` quotations. Factory routes
always show the factory's own data and nothing of others (TM-02).

### 5.3 Downloads

| Route | Who | Resolution (all inside one query) | Extra checks |
|---|---|---|---|
| E10 | buyer organization of the RFQ | `rfq_attachments` of an RFQ of the path organization; file owned by it | — |
| E20 | factory with a pending, accepted or declined invitation | `rfq_attachments` of the invitation's RFQ, invitation of the path organization, not revoked | quota; audit `rfq.attachment_viewed` |
| E32 | buyer organization of the RFQ | `quotation_attachments` of a `submitted` or `superseded` revision of a `submitted` or `withdrawn` quotation on the path organization's RFQ | never drafts; quota; audit `quotation.attachment_viewed` |
| E41 | the order's buyer or factory | `order_documents` of an order naming the path organization | quota; audit `order.document_viewed` |

Access follows the business relationship and its current state, checked on
every request (possessing a URL or file ID grants nothing):

| Path | Allowed while | Refused (404) when |
|---|---|---|
| RFQ attachments, buyer (E10) | always, for the buyer organization | another organization |
| RFQ attachments, factory (E20) | the invitation is `pending`, `accepted` or `declined`, in any RFQ state (PD5-01) | the invitation is revoked (immediately, including files viewed before), or never existed |
| Quotation attachments, buyer (E32) | the file belongs to a submitted or superseded revision of a `submitted` or `withdrawn` quotation (PD5-57 b) | draft |
| Staff (E48) | any staff role (PD5-56), with a support reason, for a file attached to the named RFQ, one of its submitted or superseded revisions (withdrawn included) or its orders | drafts; files of other RFQs |
| Quotation attachments, factory | through the existing `/files` routes (own organization's files) | — |
| Order documents (E41) | the path organization is the order's buyer or factory, in any order state, for the life of the order | any other organization |

Common to all: `files.status = 'active'` (otherwise 404); scanned clean when
a scanner is required (existing `scanner_required()`; pending or failed scan
409 `file_not_scanned`; a file later found infected is no longer `active`); `Content-Disposition: attachment`
with the existing safe filename encoding, `X-Content-Type-Options: nosniff`,
`Cache-Control: no-store`; any mismatch returns 404 with the not-found body.
Attaching uses composite FKs to `files(id, organization_id)` (a party can
attach only its own organization's files) and a purpose check; referenced
files cannot be deleted (FK RESTRICT and `DELETE_HOOKS`, 409 `file_in_use`).
A factory downloads its own quotation files and a buyer its own RFQ files
through the existing `/files` routes.

### 5.4 Other read models

- Effective RFQ status: stored `published` with clock ≥ deadline is shown and treated as `closed`.
- Order view: the order row and its typed snapshot only; it never reads the RFQ or the quotation.
- Comparison: one query set per RFQ (current revisions of submitted quotations, items, charges, invitations, verification badges) in `award_service.comparison()`; no stored scores. Partial quotations (PD5-20): a cell without a line is `not_quoted` (no value); per column `quoted_items`, `rfq_items` and `like_for_like` (false when an item is not quoted or a quantity or unit differs); subtotals cover quoted lines only.

### 5.5 Staff support access (PD5-14, PD5-56; Step 5.5)

Routes `GET /v1/staff/sourcing/…` (E44–E48) behind `StaffAccess(viewer)`:
staff owners, members and viewers (PD5-56, as the audited staff reads of
Phases 2.7 and 4); no staff write route exists (FR-STF-03). Every request
carries `X-Support-Reason` (`customer_request`, `incident`, `abuse_review`,
`other`; else 422 `support_reason_required`) and writes, in its own
transaction, audit `staff.sourcing_viewed` (`view`: `search`, `rfq`,
`quotation`, `order`; `reason`) or `staff.sourcing_file_downloaded`
(`reason`) with the target type and ID — no query text, no amounts, names or
notes. **Scope of audited reads:** search by exact RFQ or order number (one
event, target = the match or none); RFQ detail with items, invitations and
quotation statuses; quotation revisions (submitted, superseded, withdrawn;
never drafts); order detail with events and snapshot; attachment downloads.
If the audit write fails, the read fails and returns nothing (fails closed).
Customers are not notified of individual reads. Rate limit
`staff_support_read`.

## 6. Jobs

| Job kind | Trigger | Dedupe | Effect | Step |
|---|---|---|---|---|
| `sourcing.close_due` | schedule every 5 minutes | `schedule:close_due:<slot>` | for each published RFQ past its deadline (partial index): own transaction, `record_due_close`; sets the gauge | 5.2 |
| `sourcing.deadline_reminders` (scan) | hourly (PD5-34) | slot | finds pending and accepted invitations without a submitted quotation, of RFQs still effectively published, whose deadline is 24 hours or less after the database clock and that have **no delivery ledger row** for that deadline value; queues one `sourcing.deadline_reminder` each | 5.5 |
| `sourcing.deadline_reminder` (send) | queued by the scan | `reminder:<invitation_id>:<deadline as epoch seconds>:<scan window>` (window = epoch hours) | locks the RFQ (share) then the invitation, reads the database clock and re-checks every condition with a fresh statement; inserts the ledger row `(invitation_id, deadline)` and, only if that insert succeeded, the notification and email messages, in one transaction | 5.5 |
| `maintenance.idempotency_cleanup` | daily (PD5-31) | slot | for `idempotency_keys` with `status_code IS NOT NULL`, `response_purged_at IS NULL` and `created_at` older than 7 days: sets `response_body = NULL` and `response_purged_at` (permanent minimal tombstone, PD5-55; rows are never deleted), 1,000 rows per transaction | 5.5 |
| `email.send` | existing | `email:<message_id>` | unchanged | — |

Idempotency cleanup is safe: a key row without a stored response exists only
inside an uncommitted business transaction (it is inserted and completed in
that transaction, or rolled back with it), so the job can never touch an
in-flight key. With the tombstone, `begin()` answers a purged key with 409
`idempotency_key_expired` and never re-executes (a small change to
`core/idempotency.py`, Step 5.5). The tombstone is needed because permanent
business uniqueness does **not** prevent a late duplicate for E02, E11 and
the **[P4]** capability create (`phase-5-decisions.md` section 6). Replays are served only after the access
dependency, so a removed member never receives a stored body.

**Reminder correctness is the ledger, not the job dedupe** (reminder fix,
migration `d6a4c8e2f5b1`). A job's `dedupe_key` is unique only while that job
row exists and a retry runs the same row again: the runtime delivers at least
once (a crash, a lost lease or a failed completion after the business commit
re-runs the job), so the dedupe key alone never prevented a second reminder.
`rfq_reminder_deliveries` (primary key `(invitation_id, deadline)`) is
written in the same transaction as the notification and email messages, so
a re-run finds the row and creates nothing. The scan-window component of the
key exists so a later scan can queue an invitation again while it is still
due and not yet reminded (for example after a withdrawal re-opened it); an
extension to a new deadline value allows one new reminder. Database side,
this is at most one notification and one email message per recipient,
invitation and deadline value. It is **not** exactly-once email delivery:
`email.send` sends with the provider idempotency key `email:<message id>`,
which the provider honours for 24 hours only, and inbox delivery is never
guaranteed.

Closing is not needed for correctness: if the worker is down, reads show
`closed`, writes refuse, and the first award or cancel records the close.

## 7. Notifications

New categories: `sourcing` (email opt-out allowed, in-app always; added in
5.2) and `orders` (transactional, no opt-out, like `verification`; added in
5.3 with `rfq.awarded`). Outbox: `notify()` writes the in-app row and
`queue_email` writes the `email.send` job row in the business transaction, so
both exist if and only if the change commits; delivery runs later in the
worker, retries with backoff, carries the message ID as the provider
idempotency key, and never writes business tables, so a failed email never
rolls back or changes a committed action. Recipients:
current owners and members (PD5-37). Data keys are UUIDs only. No kind
carries prices; `rfq.quotation_*` say only that a quotation arrived.

| Kind | To | Data keys | Email | Step |
|---|---|---|---|---|
| `rfq.invited` | factory | `rfq_id`, `invitation_id` | yes | 5.2 |
| `rfq.invitation_accepted` / `rfq.invitation_declined` | buyer | `rfq_id`, `invitation_id` | no | 5.2 |
| `rfq.invitation_revoked` | factory | `invitation_id` | yes | 5.2 |
| `rfq.quotation_submitted` / `rfq.quotation_revised` / `rfq.quotation_withdrawn` | buyer | `rfq_id`, `quotation_id` | first submission only | 5.2 |
| `rfq.deadline_extended` | factory (pending, accepted) | `invitation_id` | yes | 5.2 |
| `rfq.closed` | factory (pending, accepted) | `invitation_id` | no | 5.2 |
| `rfq.cancelled` | factory (pending, accepted, or with a submitted or withdrawn quotation) | `invitation_id` | yes | 5.2 |
| `rfq.awarded` | winning factory | `order_id` | yes (category `orders`) | 5.3 |
| `rfq.not_selected` | other factories with a submitted quotation, at most once per invitation (PD5-52) | `invitation_id` | yes, at order confirmation (O2); category `sourcing` | 5.4 |
| `order.completion_requested` | buyer | `order_id` | yes | 5.4 |
| `order.confirmed`, `order.declined`, `order.started`, `order.completed`, `order.cancelled` | the other party | `order_id` | yes | 5.4 |
| `rfq.deadline_reminder` | factory (pending or accepted, no submitted quotation) | `invitation_id` | yes | 5.5 |

Once per change, database side: notifications are written in the
transaction that makes the change, and that transaction commits once per
change (versions, keys, uniques, `record_due_close` re-checking under the
lock, and the reminder ledger of section 6). Email jobs are deduplicated per
message and carry the message ID as the provider key; that makes at most one
email message per notification, **not** exactly-once email delivery (the
provider honours the key for 24 hours; inbox delivery is not guaranteed).

## 8. Audit actions (added to `AuditAction` and `ALLOWED_METADATA`)

`rfq.created`, `rfq.published`, `rfq.deadline_extended`, `rfq.closed`
(`reason`: `manual`, `deadline`, `award_ended`), `rfq.cancelled` (`reason`),
`factory.rfq_listing_changed` (`listed`), `rfq.invitation_created`,
`rfq.invitation_accepted`, `rfq.invitation_declined` (`reason`),
`rfq.invitation_revoked`, `rfq.attachment_viewed`, `quotation.submitted`
(`revision_no` as text), `quotation.withdrawn`, `quotation.attachment_viewed`,
`award.created` (`quotation_id`, `revision_id`, `order_id`),
`order.confirmed`, `order.declined` (`reason`), `order.started`,
`order.completed`, `order.cancelled` (`reason`, `from`),
`order.completion_requested`, `order.document_viewed`, `staff.sourcing_viewed`
(`view`, `reason`), `staff.sourcing_file_downloaded` (`reason`);
`rfq.invitation_revoked` and `quotation.withdrawn` carry `reason`. Each action's allowlist
entry is added by the migration of the step that first writes it (data model
section 6). Target types `rfq`, `rfq_invitation`, `quotation`,
`order`, `organization`. Draft edits and view marks are not audited; amounts
and notes are never audit metadata.

## 9. Rate limits (per user, `require_quota`; starting values, not measured)

| Action key | Window |
|---|---|
| `rfq_write` (create, edit, publish, extend, close, cancel, duplicate) | 60/hour |
| `rfq_invite` (counts invitations) | 100/day |
| `factory_directory` | 120/hour |
| `quotation_write` (draft save, submit, withdraw) | 60/hour |
| `award` | 10/hour |
| `order_write` (E36–E40, E43) | 30/hour |
| `cross_org_download` (E20, E32, E41) | 200/hour |
| `staff_support_read` (E44–E48) | 300/hour |

## 10. Observability

Counters `packly_rfq_transitions_total{transition}`,
`packly_invitations_total{outcome}`, `packly_quotation_revisions_total`,
`packly_submissions_refused_total{reason}` (`deadline_passed`,
`rfq_not_published`), `packly_awards_total{result}`,
`packly_order_transitions_total{to}`; gauge `packly_rfqs_overdue_open`
(published past the deadline, set by the closing job; alert when > 0 for 30
minutes). Logs carry IDs only, never prices, notes or file names.

**Time-zone data.** The project's PostgreSQL build uses the image's system tz
data (`--with-system-tzdata=/usr/share/zoneinfo`, read from `pg_config`), so
Egypt's DST rules come from the Debian `tzdata` package of the image. If
Egypt changes its rules, the database image (and browsers, for the deadline
form) must be updated; the runbook (Step 5.5) includes a check of
`pg_timezone_names` for `Africa/Cairo` after image updates. Stored instants
are unaffected; only Cairo dates and displayed wall times change.

## 11. Frontend architecture

| Area | Files (new unless noted) |
|---|---|
| API | `frontend/src/api/http.ts` (extended), `schema.d.ts` regenerated by `npm run api:types` |
| Queries | `features/rfq/queries.ts`, `features/directory/queries.ts`, `features/quotations/queries.ts`, `features/orders/queries.ts`; mutation results set the detail cache and invalidate the lists |
| Money and time | `features/money.ts` (format decimal strings; previews labelled); `features/cairoTime.ts` (Cairo wall time ↔ instant with `Intl.DateTimeFormat` offset lookup for `Africa/Cairo`; refuses nonexistent times; second occurrence for ambiguous ones) |
| Buyer pages | `pages/rfq/RfqListPage`, `RfqEditorPage`, `RfqDetailPage` (status, deadline, invitations, "award after close" notice), `FactoryPickerDialog`, `ComparisonPage`, `AwardDialog` |
| Factory pages | `pages/invitations-rfq/InvitationListPage`, `InvitationDetailPage`, `QuotationEditorPage`, `QuotationHistory`; listing toggle on the **[P4]** factory profile page |
| Orders | `pages/orders/OrderListPage`, `OrderDetailPage` (actions by organization type and role, completion request), reusing `components/StatusTimeline` |
| Navigation | `app/nav.ts`: buyer "طلبات التسعير" and "الطلبات"; factory "دعوات التسعير" and "الطلبات"; lazy routes under `o/:orgId/` guarded by organization type |
| Errors | new codes in `lib/messages.ts` |

## 12. Compatibility

Additive only: new routes, tables and values. Existing tables change by
additive constraints and columns (`organizations UNIQUE (id, type)`,
`files.purpose` CHECK widened, **[P4]** `factories.rfq_listing`). Existing
behaviour changes only through PD5-31/PD5-55 (after 7 days a stored response
is no longer replayed and the key answers 409 `idempotency_key_expired`; this
also affects `POST /v1/factories` and the **[P4]** capability create) and
`DELETE /files` returning 409 `file_in_use` for referenced files. `openapi.json` and the
generated types change per step; the API-changes table in `packly/README.md`
is updated in the same commit.
