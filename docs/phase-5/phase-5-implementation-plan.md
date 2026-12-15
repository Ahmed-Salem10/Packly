# Phase 5: RFQ, quotations, award and orders — implementation plan (Phase 5A, revision 4)

Status: **plan only, not approved, not started, not implementation-ready.**
The founder approved every decision of `phase-5-decisions.md` (sections 1
and 2) on 2026-12-09; none is open. Implementation begins only after explicit
approval of this plan and PR #16
(Phase 4) **merged with green CI** (gate G0, PD5-38). Merging PR #16 does not make Phase 4
production-ready. No dates or effort estimates: the repository has no
measured velocity for this kind of work.

## 1. Working rules (as in Phases 2–4)

- One branch and one PR for Phase 5, based on `main` after Phase 4 merges; one or more commits per step; never merged or deployed by the implementer.
- No new runtime dependency, queue or email provider.
- Each step ends with its gate (section 4); a failed gate is diagnosed from real output and fixed without weakening tests.
- Targeted tests while developing; the full backend suite at every step gate; the three-browser suite **once**, at the final gate (CI on the final PR head), never after every change.
- A step's API contract and migration are frozen and `openapi.json` regenerated before its frontend work starts; any later contract change goes into the API-changes table of `packly/README.md` in the same commit.
- If a founder decision changes after a step started, its "technical consequences" column (decision register) is applied as a recorded change, never silently.

## 2. Prerequisites (gate G0, before Step 5.1)

1. PR #16 (Phase 4) merged into `main` with its CI green; every **[P4]** reference in these documents re-checked against the merged code (vocabulary, `factories` and capabilities, files `purpose` and scanning, `organizations.verified` and `lock_org`, `FactoryOrgAccess`, `StrictIn`, the keyed capability create, migration head). Phase 4 remains **not production-ready** until its P1–P8 conditions and the scanner benchmark are satisfied; Phase 5 does not change that.
2. Explicit approval of this plan (every founder decision is already approved).
3. A new implementation branch and worktree from the merged `main`.

## 3. Steps and dependencies

```
G0 ─▶ 5.1 RFQ foundation ─▶ 5.2 Directory, invitations, quotations ─▶ 5.3 Comparison, award, order creation
                                                                                │
                                                                                ▼
                                                        5.4 Order lifecycle ─▶ 5.5 Notifications completion, E2E, hardening
```

| Step | Depends on | Founder decisions applied (all approved) | Contracts frozen first | Migration |
|---|---|---|---|---|
| 5.1 | G0 | PD5-13, PD5-29, PD5-53 | E01–E11, `RfqWrite`/`RfqRead`, 5.1 error codes | M5.1 |
| 5.2 | 5.1 | PD5-02/40, PD5-20, PD5-21, PD5-29, PD5-35, PD5-42, PD5-51, PD5-53 | E12–E27, E42, money representation | M5.2 |
| 5.3 | 5.2 | PD5-21, PD5-22, PD5-35, PD5-41, PD5-42, PD5-54, PD5-57 (b) | E28–E35, E41, `AgreedTerms`, order tables | M5.3 |
| 5.4 | 5.3 | PD5-29, PD5-30/50, PD5-39, PD5-53, PD5-57 (a) | E36–E40, E43, `actions` on E34–E35 | M5.4 |
| 5.5 | 5.1–5.4 | PD5-14, PD5-31, PD5-34, PD5-55, PD5-56 | E44–E48 (staff, read-only) | M5.5 |

No step uses anything from a later step (full matrix: section 9): 5.1
writes no notifications (invitations do not exist yet); 5.2 adds the
notification producers for extend, close and cancel together with the
invitations they notify, and the closing job; the order tables arrive in 5.3
with the award that creates them; the hooks that end awards arrive in 5.4 with
the transitions that call them; 5.5 adds jobs, the idempotency tombstone,
the read-only staff support routes (which only read the tables of 5.1–5.4),
the remaining notification checks, test support for browser deadlines, the
browser scenarios and hardening.

**Why order creation is in 5.3.** The award and the order must be one
transaction (PD5-08), so the order tables and snapshot ship with the award;
5.4 adds the lifecycle. This resolves the assignment's tension between Step
5.3 ("order creation tied to the award") and Step 5.4 ("create a basic
order").

### 3.1 Parallelization boundaries

- Within a step, backend and frontend run in parallel **only after** the step's contracts and migration are frozen and `openapi.json` is regenerated; the frontend develops against generated types and mocked API (vitest), then against the real API.
- DB-nn tests can be written from the data model in parallel with the services; concurrency suites in parallel once the lock helpers (`sourcing/locks.py`, `clock.py`) exist.
- Steps are sequential: each consumes the previous step's tables and endpoints.
- Never run a local browser suite while a backend suite uses `packly_e2e`.

## 4. Steps in detail

Tests per step: `phase-5-test-plan.md` section 12 (each test ID has exactly
one owning step).

### Step 5.1 — RFQ foundation

**Objective:** the buyer RFQ domain, data model, API and screens (FR-RFQ-01–13).

| Area | Work | Files |
|---|---|---|
| Migration | M5.1 (data model section 2.1): `organizations UNIQUE (id, type)` if absent, files purpose `rfq`, RFQ tables, `rfqs_freeze`, `rfq_children_freeze` (cascade-safe), `rfqs_delete_draft_only`, audit CHECK for the M5.1 actions, downgrade guard | `packly/migrations/versions/<rev>_rfqs.py` |
| Models, access | RFQ models; `BuyerOrgAccess` | `modules/sourcing/models.py`, `deps.py` |
| Time and locks | `db_clock`, `cairo_today` (separate SQL statements); lock helpers in the global order | `modules/sourcing/clock.py`, `locks.py` |
| Services | draft create, replace, delete, publish, extend, early close, cancel (with `record_due_close`), duplicate; owner-only publish, close and cancel (PD5-53); effective status; `server_time` in reads | `modules/sourcing/rfq_service.py` |
| API | E01–E11 | `modules/sourcing/buyer_router.py`, router registration |
| Files | purpose `rfq`; `DELETE_HOOKS` refusal | `modules/files/router.py` (Literal and CHECK), `modules/sourcing/…` |
| Audit, limits | M5.1 audit actions; `rfq_write` | `core/audit.py`, router |
| Frontend | API client, queries, RFQ list, editor, detail, publish/close/cancel/extend dialogs (publish, close and cancel for owners; "owner only" hint for members), duplicate, Cairo time helper, buyer navigation | `frontend/src/api/http.ts`, `features/rfq/`, `features/cairoTime.ts`, `pages/rfq/`, `app/router.tsx`, `app/nav.ts`, `lib/messages.ts` |
| Tests | step 5.1 row of the test plan section 12 | `tests/phase5/test_rfq.py`, `test_rfq_constraints.py`, `frontend/src/pages/rfq/*.test.tsx` |

**Deliverable / milestone:** a buyer can create, edit, delete, publish,
extend, close, cancel and duplicate an RFQ; the database enforces the
lifecycle, the freeze and draft-only deletion without the frontend; a passed
deadline is effective without any job. Independently testable: no other
step's tables needed.

**Gate 5.1:** lint/format/mypy; migrations up/down/up/check; OpenAPI drift;
full backend suite; frontend api:check, typecheck, lint, test, build;
targeted Playwright (RFQ part of `e2e/rfq.spec.ts`) in Chromium.

### Step 5.2 — Factory directory, invitations, quotations and revisions

**Objective:** opt-in directory; buyers invite eligible factories; factories
respond and submit immutable, revisable quotations (FR-DIR, FR-INV, FR-QUO).

| Area | Work | Files |
|---|---|---|
| Migration | M5.2 (data model section 2.2): files purpose `quotation`, `factories.rfq_listing`, invitation and quotation tables, immutability and submit triggers, audit CHECK for the M5.2 actions | `packly/migrations/versions/<rev>_quotations.py` |
| Services | listing toggle; directory query; invite (invitation eligibility, conflict of interest, caps, organization share locks); viewed; accept; decline; revoke; quotation draft save, from-current, discard, submit (clock rule), withdraw; reasons for revoke and withdraw (PD5-29); owner-only submit and withdraw (PD5-53); partial quotations (≥ 1 line); `money.py` (VAT treatment, amount cap) | `modules/sourcing/directory_service.py`, `invitation_service.py`, `quotation_service.py`, `money.py` |
| API | E12–E27, E42 | `buyer_router.py`, `factory_router.py` |
| Notifications | category `sourcing`; kinds of architecture section 7 marked 5.2, templates; producers for extend, close, cancel | `modules/notifications/service.py`, `runtime/email/templates.py`, `modules/sourcing/notify.py` |
| Jobs | `sourcing.close_due` every 5 minutes; gauge `rfqs_overdue_open` | `modules/sourcing/closing.py`, `runtime/jobs/kinds.py`, `schedule.py` |
| Limits | `rfq_invite`, `factory_directory`, `quotation_write`, `cross_org_download` | routers |
| Frontend | listing toggle on the factory profile; factory picker; invitation tracking (no contents); factory invitation list and detail; accept and decline; quotation editor (partial: items may be left unquoted; VAT treatment not prefilled; charges); revision history; submit and withdraw for owners ("owner only" hint for members); withdraw with reason; revoke with reason; factory navigation | `features/directory/`, `features/quotations/`, `pages/invitations-rfq/`, `pages/rfq/FactoryPickerDialog.tsx` |
| Test data | `seed-verified-factory` (guarded, lists the factory) and its refusal tests | `packly/scripts/e2e_server.py`, `tests/test_e2e_seed.py`, `frontend/e2e/helpers.ts` |
| Tests | step 5.2 row of the test plan section 12 | `tests/phase5/test_directory.py`, `test_invitations.py`, `test_quotations.py`, `test_closing_job.py`, `test_quotation_constraints.py`, `test_sourcing_concurrency.py` |
| CI | `test_sourcing_concurrency.py` step in "Code Quality & Tests" | `.github/workflows/ci.yml` |

**Deliverable / milestone:** an invited factory reviews the RFQ, responds,
prepares, submits (fully or partially) and revises a quotation; the buyer
sees it immediately; the deadline rule holds, which is **established only
when** C-03, C-11 and DB-21 pass against the real code; deadline closes are
recorded and notified. Testable without awards.

**Gate 5.2:** as Gate 5.1, plus the `packly_e2e` concurrency suite (C-11 and
C-12 included) and `tests/test_e2e_seed.py`; script lint and mypy (no new
errors); targeted Playwright for the invitation and quotation flow in
Chromium (with real one-hour deadlines; no deadline needs to pass).

### Step 5.3 — Comparison, award and atomic order creation

**Objective:** buyers compare quotations and their history as they arrive;
after close they award exactly one quotation;
the order and its snapshot are created in the same transaction (FR-AWD,
FR-ORD-01, 06 (creation event), 07, 08).

| Area | Work | Files |
|---|---|---|
| Migration | M5.3 (data model section 2.3): `rfq_awards`, `rfqs.active_award_id` + generated flag + pointer FK, order tables (with the 5.4 columns, unused until then) and triggers, audit CHECK for the M5.3 actions | `packly/migrations/versions/<rev>_awards_orders.py` |
| Services | buyer visibility rule (open; superseded and withdrawn revisions as labelled history, PD5-57 b); comparison read model (coverage, not-quoted cells, totals excluding and including VAT over quoted lines); award (partial: immutable excluded items, PD5-54) (workflows section 5, with `record_due_close`); `AgreedTerms`, canonical JSON, hash; `orders.service.create_from_award` | `modules/sourcing/visibility.py`, `award_service.py`, `modules/orders/models.py`, `snapshot.py`, `service.py` |
| API | E28–E35, E41 (orders read-only) | `buyer_router.py`, `modules/orders/router.py` |
| Notifications | category `orders`; `rfq.awarded` | as 5.2 |
| Limits | `award` | router |
| Frontend | quotation list, detail and revision history for buyers; comparison (table and cards, not-quoted cells, coverage); award dialog (only after close; lists excluded items); awarded state; read-only order page and lists for both | `pages/rfq/ComparisonPage.tsx`, `AwardDialog.tsx`, `pages/orders/`, `features/orders/` |
| Tests | step 5.3 row of the test plan section 12 | `tests/phase5/test_award.py`, `test_award_constraints.py`, `test_sourcing_concurrency.py` |

**Deliverable / milestone:** a buyer compares closed RFQ quotations and awards
one; the decision and the order are persisted atomically, audited and
impossible to duplicate; both parties can read the order and its documents.

**Acceptance:** C-01, C-06 and C-13 pass 20 iterations each in the gate run; every
award precondition has a refusal test; the snapshot equals the awarded
revision (I-AWD-07, U-07).

**Gate 5.3:** as Gate 5.2; targeted Playwright B-B in Chromium (manual early
close; no deadline needs to pass).

### Step 5.4 — Order lifecycle and history

**Objective:** a basic order lifecycle with completion request,
cancellation, re-sourcing and history (FR-ORD-02–06, FR-ORD-09).

| Area | Work | Files |
|---|---|---|
| Migration | M5.4: audit CHECK for the order transitions, `order.completion_requested` and `rfq.closed` reason `award_ended` | `packly/migrations/versions/<rev>_order_audit.py` |
| Services | confirm, decline, start, complete, cancel (per stage, reasons and notes), request completion; events; `ORDER_TRANSITION_HOOKS` and the sourcing `on_order_ended` handler (ends the award, R10); `rfq.not_selected` at confirmation, once per invitation; `actions` per caller | `modules/orders/service.py`, `modules/sourcing/award_service.py` |
| API | E36–E40, E43; `actions` on E34–E35 | `modules/orders/router.py` |
| Notifications | `order.*` kinds, `rfq.not_selected` | `modules/orders/notify.py` |
| Limits | `order_write` | router |
| Frontend | order actions by role (confirm, decline, complete, cancel owner only); decline and cancel dialogs with reasons and notes; completion request; complete; status timeline; re-award path on the RFQ page after an ended order | `pages/orders/`, `pages/rfq/RfqDetailPage.tsx` |
| Tests | step 5.4 row of the test plan section 12 | `tests/phase5/test_orders.py`, `test_order_concurrency.py` |
| CI | `test_order_concurrency.py` step | `.github/workflows/ci.yml` |

**Deliverable / milestone:** both parties perform their authorised order
transitions with a complete history; an order that ends without completion
returns the RFQ to `closed` without reopening it, and a second award of
another factory's existing quotation works with both histories intact (RK-19,
I-ORD-12).

**Gate 5.4:** as Gate 5.3 with the order concurrency suite; targeted
Playwright for orders in Chromium.

### Step 5.5 — Notifications, end-to-end integration, security hardening and final gates

**Objective:** complete, reliable end-to-end workflows; no new business
workflow.

| Area | Work |
|---|---|
| Jobs | `sourcing.deadline_reminders` (PD5-34); `maintenance.idempotency_cleanup` (PD5-31, tombstone PD5-55); schedules and kinds |
| Migration | M5.5: audit CHECK for `staff.sourcing_*`; `idempotency_keys.response_purged_at` |
| Idempotency | `core/idempotency.py`: a purged key answers 409 `idempotency_key_expired` (PD5-55); README API change |
| Staff support | E44–E48 in `modules/sourcing/staff_router.py` (read-only, `StaffAccess(viewer)` for every staff role (PD5-56), `X-Support-Reason`, audit per read that fails closed, `staff_support_read` quota); a read-only staff support page in the existing staff area (search by number, RFQ, quotation and order views) |
| Notifications | `rfq.deadline_reminder`; review of every kind against architecture section 7; email templates without prices; `sourcing` preferences |
| Test support | test-only setting `rfq_min_deadline_seconds` and the `--rfq-min-deadline-seconds` flag of `e2e_server.py serve`, refused outside `APP_ENV=test`, with a settings test (test plan section 9) |
| Frontend | polish of buyer and factory flows; empty, loading and error states; 360 px layouts; keyboard and focus review; notification links |
| Hardening | review of TM-01–TM-32 against the code; audit completeness against workflows section 8; logs for sensitive data; rate limits; API-changes table; runbook `docs/operations/sourcing.md` (closing job, gauge, stuck pending orders, completion requests without completion, email failures, `Africa/Cairo` tz check after image updates) |
| Tests | step 5.5 row of the test plan section 12 |
| Docs | PROGRESS and README status; final adversarial review notes |

**Deliverable / milestone:** the buyer-to-factory workflow works end to end
in three browsers; notifications are recoverable and exactly once (in-app notification rows;
email is at most one message each, not exactly-once delivery: architecture
sections 6 and 7);
isolation is proven by automated tests; staff can only read, and every read
is audited.

**Final gate (each with command, summary and exit code recorded):** full
backend suite; all `packly_e2e` suites; migrations up/down/up/check and
offline SQL; OpenAPI drift; frontend api:check, typecheck, lint, vitest,
build; CI on the final PR head green, including the three-browser job (run
once, on that head) and the production image job; dependency audit.

## 5. Acceptance criteria (phase)

As `phase-5-product-spec.md` section 8, plus: every endpoint E01–E48 is
implemented as specified or the deviation is recorded with a reason; every
founder decision is settled and recorded.

## 6. Risks (delivery and operations)

| Risk | Mitigation | Rollback |
|---|---|---|
| Phase 4 changes before its merge affect Phase 5 | G0 re-checks every [P4] reference | none (planning) |
| Scratch-schema evidence does not hold in the real migrations | DB-nn and C-nn tests prove the real tables in each step (design review section 3.13) | forward-fix migration |
| A deadline check written with `now()` or inside the locking statement | `clock.py` is the only clock source; review rule; C-11 and DB-21 | code fix |
| Deadlocks from inconsistent lock order | `locks.py` is the only lock path; concurrency suites | code fix |
| Trigger logic blocking legitimate writes | DB-nn include allowed cases (for example the draft-deletion cascade) | forward-fix migration; downgrade only on empty data |
| Founder decision changed mid-phase | technical-consequence columns; recorded change | per decision |
| Scope creep (ERP, payments, chat, matching, disputes) | PD5-11; design review checks | — |
| Notification volume | revisions in-app only; quotas | adjust kinds |
| Comparison performance (30 × 50 lines) | caps; one query set | add indexes |
| Open bidding increases price-shopping risk (accepted, PD5-21) | factories never see each other; history kept | sealed experiment after launch |
| Release blocked by Phase 4 P1–P8, tax validation (PD5-42) | Phase 5 adds no infrastructure; tax validation is a release condition, not a code task | — |

Production readiness is **not** implied by this plan or by passing tests.

## 7. Traceability

| Requirement | Step | Endpoints | Tests |
|---|---|---|---|
| FR-RFQ-01–13 | 5.1 | E01–E11 | I-RFQ-01–13, DB-01–03, DB-05, DB-18, DB-20 |
| FR-DIR-01–03 | 5.2 | E12, E42 | I-DIR-01–03, S-09, F-10 |
| FR-INV-01–07 | 5.2 | E13–E20 | I-INV-01–12, C-04, C-08, C-09, C-12, S-02, S-03 |
| FR-QUO-01–09 | 5.2 | E21–E27 | I-QUO-01–14, DB-06–11, DB-21, C-03, C-05, C-11, U-01–U-03 |
| FR-AWD-01–08 | 5.3 | E28–E33 | I-AWD-01–09, I-AWD-11, I-AWD-12, DB-12, DB-13, DB-19, C-01, C-02, C-06, C-13, U-08, U-09 |
| FR-ORD-01, 06 (creation), 07, 08 | 5.3 | E33–E35, E41 | I-AWD-07, I-AWD-10, DB-14, DB-15, U-07 |
| FR-ORD-02–06, FR-ORD-09 | 5.4 | E34–E40, E43 | I-ORD-01–12, DB-16, DB-17, C-07 |
| FR-STF-01–03 | 5.5 | E44–E48 | I-STF-01–05, S-05, S-14 |
| FR-NTF | 5.2–5.5 | — | I-NTF-01–05, OP-01, OP-02, OP-07 |

## 8. Execution readiness

Not started and **not implementation-ready**: G0 does not hold (PR #16 is a
draft, not merged, and its browser CI job fails with two Firefox "Page
crashed" failures at `a178c83`), and this plan is not approved. Every founder
decision is approved. Step 5.1 may start when G0 holds and the plan is
approved.

## 9. Ownership and dependency matrix

Every item has exactly one owning step; "needs" lists only earlier steps;
"alone" says whether the owning step's gate can test it without any later
step.

| Item | Owning step | Needs | Alone |
|---|---|---|---|
| Tables `rfqs`, `rfq_items`, `rfq_item_finishes`, `rfq_item_attributes`, `rfq_attachments`; RFQ triggers; `organizations UNIQUE (id, type)`; purpose `rfq` | 5.1 | G0 | yes |
| `factories.rfq_listing`; tables `rfq_invitations`, `quotations`, `quotation_revisions`, `quotation_items`, `quotation_charges`, `quotation_attachments`; quotation triggers; purpose `quotation` | 5.2 | 5.1 | yes |
| Tables `rfq_awards`, `orders`, `order_items`, `order_charges`, `order_documents`, `order_events`; `rfqs.active_award_id` and pointer; order triggers | 5.3 | 5.2 | yes |
| Audit actions and their allowlist entries | the step whose migration adds them (data model section 6) | — | yes |
| `BuyerOrgAccess`, `clock.py`, `locks.py`, effective status, `record_due_close` | 5.1 | G0 | yes |
| Deadline rule (PD5-43) for publish, extend, close, cancel | 5.1 | — | yes |
| Deadline rule for submit, withdraw, accept, decline, invite; submit trigger (INV-21) | 5.2 | 5.1 | yes (C-11) |
| Deadline rule for award (R7 first) | 5.3 | 5.1 | yes |
| Job `sourcing.close_due` and gauge | 5.2 | 5.1 | yes (the close itself is effective without it from 5.1) |
| Jobs `sourcing.deadline_reminders`, `maintenance.idempotency_cleanup` | 5.5 | 5.2 | yes |
| Notification categories: `sourcing` / `orders` | 5.2 / 5.3 | — | yes |
| Notification kinds | as architecture section 7, column "Step" | the step that creates the event | yes |
| Order events: creation (event 1) | 5.3 | — | yes |
| Order events: transitions O2–O8, completion request O10 | 5.4 | 5.3 | yes |
| Downloads E10 / E20 / E32, E41 | 5.1 / 5.2 / 5.3 | the step that creates the relationship | yes |
| Authorization: RFQ actions (publish, close, cancel owner only); invitation and quotation actions (submit, revise, withdraw owner only); award (owner only); order confirm, decline, complete and cancel (owner only), start and completion request (factory member) | 5.1; 5.2; 5.3; 5.4 | — | yes (S-04 cases per step) |
| Conflict-of-interest check at invitation / at award | 5.2 / 5.3 | — | yes (C-12 invite case / award case) |
| Endpoints | API contracts section 3: E01–E11 (5.1); E12–E27, E42 (5.2); E28–E35, E41 (5.3); E36–E40, E43 (5.4); E44–E48 (5.5) | earlier steps only | yes |
| Test-only browser deadline setting | 5.5 | 5.1 | yes |
| Staff support routes E44–E48, M5.5 staff audit actions, staff authorization (read-only) | 5.5 | 5.1–5.4 (reads their tables) | yes |
| Idempotency tombstone (`response_purged_at`, `idempotency_key_expired`) | 5.5 | G0 | yes (OP-06, OP-08) |
| Revoke and withdraw reasons | 5.2 | 5.1 | yes |
| Partial quotations: submit rule / comparison and `excluded_items` | 5.2 / 5.3 | 5.1 / 5.2 | yes |
| Re-sourcing without reopening (R10 and re-award) | 5.4 | 5.3 | yes (I-ORD-12) |
| Browser scenarios B-A–B-E; final security sweep (S-08, S-11); three-browser run | 5.5 | 5.1–5.4 | final gate |

Checked for back-references: 5.1 uses no invitation, notification, award or
order; 5.2 uses no award; 5.3's order tables include the 5.4 columns (unused,
null) but no 5.4 behaviour; 5.4 uses only 5.3 tables; 5.5 adds no table, one
column (`idempotency_keys.response_purged_at`) and the read-only staff
endpoints over earlier tables.
