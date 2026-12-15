# Phase 5: RFQ, quotations, award and orders — test plan (Phase 5A, revision 4)

Planning only; no test listed here exists yet. Rules carried over from
Phases 2–4:

- A test passes only with a recorded command, exit code and summary.
- Never weaken a test or change product behaviour to make a test pass; fix the cause or record a decision.
- Targeted tests during development; the full backend suite at each step's gate; **one** complete Chromium + Firefox + WebKit run at the final gate (CI runs it once per PR head; only the run on the final head counts).
- Tests that need real concurrency run against PostgreSQL in `packly_e2e` (`PACKLY_RUN_E2E_DB_TESTS=1`); no local browser suite runs while a backend suite uses `packly_e2e`.
- Local test services on `127.0.0.1` (not `localhost`).

## 1. Commands (from the repository's scripts and `.github/workflows/ci.yml`)

Environment (as CI): `APP_ENV=test`, `JWT_SECRET_KEY`, `OTP_SECRET_KEY`,
`TEST_DATABASE_URL=postgresql+asyncpg://…@127.0.0.1:5434/packly_test`,
`TEST_REDIS_URL=redis://127.0.0.1:6380/0`, `PACKLY_RUN_E2E_DB_TESTS=1` for the
`packly_e2e` suites.

| Purpose | Command (backend in `packly/`, frontend in `frontend/`) |
|---|---|
| Lint, format, types | `uv run ruff check src/ tests/` · `uv run ruff format --check src/ tests/` · `uv run mypy src/packly/ tests/` |
| Scripts (when `scripts/e2e_server.py` changes) | `uv run ruff check scripts/` · `uv run ruff format --check scripts/` · `uv run mypy scripts/e2e_server.py` (3 errors pre-exist on `main`; no new ones) |
| Migrations | `uv run python scripts/migrate_test_db.py upgrade head` → `downgrade base` → `upgrade head` → `check` |
| Offline SQL | `uv run alembic upgrade head --sql` (and in the image via `scripts/verify-image.ps1`) |
| OpenAPI drift | `uv run pytest -q tests/test_openapi.py` (regenerate: `PACKLY_WRITE_OPENAPI=1 uv run pytest tests/test_openapi.py`) |
| Targeted backend | `uv run pytest -q tests/phase5/test_<area>.py` |
| Full backend | `uv run pytest -q` |
| Concurrency (`packly_e2e`) | `uv run pytest -q tests/phase5/test_sourcing_concurrency.py` (5.2–5.3) · `uv run pytest -q tests/phase5/test_order_concurrency.py` (5.4) · existing `tests/test_e2e_lifecycle.py tests/test_e2e_seed.py` |
| Frontend | `npm run api:types` · `npm run api:check` · `npm run typecheck` · `npm run lint` · `npm test` · `npm run build` |
| Targeted frontend | `npx vitest run src/pages/rfq` (and the folder being changed) |
| Targeted browser | `node e2e/prepare.mjs` then `npx playwright test e2e/rfq.spec.ts --project=chromium` |
| Final browser gate | `npm run e2e` (CI job "Browser tests", three browsers) |
| Image | CI job "Production image and TLS integration"; locally `scripts/verify-image.ps1` |
| Dependencies | CI job "Dependency audit"; Phase 5 adds no dependency |

CI additions (in the step that adds the files): `packly_e2e` steps in "Code
Quality & Tests" for the two concurrency suites.

## 2. Unit tests (no I/O)

| ID | Subject |
|---|---|
| U-01 | `money.line_total` half-up rounding, `.005` boundaries, four-decimal prices, three-decimal quantities |
| U-02 | totals: subtotal, charges, total excluding VAT, VAT once on items plus charges, total; `no_vat` (rate 0) and `vat_added` (rates 0.01 and 100); no charges; the `amount_too_large` boundary (999,999,999,999.99 allowed, 10^12 refused) |
| U-03 | parity with PostgreSQL `round(numeric, 2)` for a generated table of 1,000 cases (against the test database) |
| U-04 | schema validation: field limits, list caps, decimal strings, `extra = forbid`, reason/note pairs, deadline without offset refused |
| U-05 | transition tables: every (state, action, role) cell of workflows sections 2–7 is allowed or refused as specified |
| U-06 | Cairo time (against the test database, since Cairo conversions are SQL-only): `cairo_today` at 21:59:59Z and 22:00:00Z; the 2026 spring change (2026-04-23 22:00Z → 01:00 local) and autumn change (2026-10-29 21:00Z → 23:00 local); `valid_until` on those dates; the frontend helper agrees with PostgreSQL for a fixture table, refuses 2026-04-24 00:30 and maps 2026-10-29 23:30 to 21:30Z |
| U-07 | snapshot canonical JSON is stable (key order, decimals, dates) and the hash matches a fixture |
| U-08 | buyer visibility rule (PD5-21 open quotations, PD5-41, PD5-57 b): current and superseded revisions of submitted quotations visible in every RFQ state after publication; previously submitted revisions of a withdrawn quotation visible as `offer_state = withdrawn` and excluded from comparison and award; drafts never; no dependency on close |
| U-09 | comparison model with partial quotations (PD5-20): an omitted item is `not_quoted` with no value, never 0; subtotals over quoted lines only; coverage counts; `like_for_like` false for partial or deviating quotations; sorting keeps the flags |

## 3. Database constraint and trigger tests (`tests/phase5/test_*_constraints.py`)

DB-01 to DB-21 prove INV-01 to INV-21 one-to-one. Each test writes the
forbidden row or update **directly with SQL**, expects the specific
constraint or trigger error, and includes one allowed case. Notable:

- DB-03: spec change on a published RFQ refused; deadline increase allowed, decrease refused; child insert refused; **deleting a draft with items, finishes, attributes and attachments succeeds** (the cascade case of PD5-49); deleting a published RFQ refused.
- DB-08: submitted revision and children immutable; only `submitted → superseded`; deleting a quotation with a submitted revision refused.
- DB-09: line CHECK; submit trigger refuses a wrong subtotal or charges total.
- DB-11: submit trigger refuses a revision with **no** line, a different quantity or unit without `deviates`, and a `shipping` charge on an `ex_works` revision; it **allows** a partial revision (lines for some items only); a second line for the same item is refused by the primary key.
- DB-04 also covers the revoke reason CHECK; DB-06 the withdraw reason CHECK (PD5-29).
- DB-15 also covers `excluded_items` and `rfq_item_count` immutability.
- DB-10 also covers the VAT-treatment and rate CHECK.
- DB-12: second active award refused; second award of the same quotation refused.
- DB-13: award on a `published` RFQ refused by the insert trigger.
- DB-15: agreed order columns immutable; status change outside O2–O8 refused.
- DB-16: events append-only; truncate refused; a `completion_requested` event with `from_status <> to_status` refused.
- DB-17: per-status order fields, including `completion_requested_at` set only once and only while `confirmed` or `in_progress`.
- DB-19: `awarded` without a pointer, a pointer to another RFQ's award or to an ended award refused; ending an award still pointed to refused; clear-then-end allowed.
- DB-21: a draft → submitted update on an RFQ whose deadline has passed (by `clock_timestamp()`) or that is not `published` refused; `submitted_at` set by the trigger, not the caller.

## 4. Integration (API) tests (`tests/phase5/`)

| File | IDs | Step |
|---|---|---|
| `test_rfq.py` | I-RFQ-01 create, read, list, pagination; 02 validation and limits; 03 draft edit with versions; 04 delete (and no cancel of drafts); 05 publish completeness and deadline range; 06 frozen after publish, extension later only; 07 effective status after the deadline without the job; 08 early close (reason `manual`); 09 cancel from published and closed with reasons; refused from draft and awarded; 10 duplicate; 11 attachments (purpose, owner, scan at publish); 12 role limits (PD5-53): viewers read only; a member may create, edit, delete, duplicate and extend, and is refused publish, close and cancel (`owner_required`); 13 cancel of a due RFQ records the deadline close first (one `rfq.closed` audit) | 5.1 |
| `test_directory.py` | I-DIR-01 listing toggle (owner only, verified only, audited); 02 search filters, listed and verified only, ordering, quota; 03 response field set equals the public list exactly | 5.2 |
| `test_invitations.py` | I-INV-01 invite eligibility (unknown, unverified, unlisted, buyer, staff → `factory_not_eligible` with reasons); 02 duplicates; 03 caps; 04 invite quota; 05 accept and decline (member allowed, viewer refused, reason); 06 conflict of interest (current shared member refused); 07 revoke rules, reason required (`reason_required`), reason stored and audited, not sent to the factory; 08 `viewed_at` once; 09 derived expired; 10 factory views never show other invitees; 11 buyer invitation list shows statuses, never prices; 12 closing and cancel notifications reach pending and accepted invitees once | 5.2 |
| `test_quotations.py` | I-QUO-01 draft after acceptance only; 02 validation, MOQ, currency, limits; 03 server totals ignore client values; 04 partial quotations: one line accepted, zero lines refused (`quotation_empty`), a duplicate item line refused, `deviation_required`; 05 deadline refusal (clock passed, close not yet recorded); 06 revision 2 supersedes 1; 07 factory reads old revisions unchanged; 08 withdraw (reason required) and resubmit, refused after close; 09 expired derived; 10 draft from current (refused while a draft exists: `quotation_draft_exists`); 11 buyer never sees drafts; 12 price semantics: VAT treatment and rate rules (`vat_rate_invalid`), charge kinds and `charge_not_applicable`, `amount_too_large`, submit without a draft (`quotation_no_draft`); 13 open visibility: the buyer reads a quotation immediately after submission while the RFQ is published (no sealing), another factory never (404); 14 roles (PD5-53): a factory member saves, starts from current and discards drafts but is refused submit, revise and withdraw (`owner_required`); the factory owner submits and withdraws | 5.2 |
| `test_closing_job.py` | (OP-03) | 5.2 |
| `test_award.py` | I-AWD-01 comparison values and flags (quantity or unit differs, **not quoted** cells for omitted items, coverage, not like-for-like, expired, expiring soon, zero price, withdrawn quotations absent, totals excluding and including VAT over quoted lines with the treatment label, default invitation order); 02 no ranking fields; 03 stale revision refused; 04 each precondition of workflows section 5 refused with its code (including `rfq_not_closed` and `conflict_of_interest`); 05 award on a due RFQ records the deadline close first; 06 idempotent replay returns the same order; 07 snapshot equals the revision; 08 pointer and state; 09 visibility: E28–E32 serve submitted quotations while published and after close, award or cancel; superseded revisions with contents and labelled; a withdrawn quotation's previously submitted revisions served by E29, E30 and E32 with `offer_state = withdrawn`, absent from the comparison and refused for award (`quotation_not_submitted`); drafts never; 10 order reads E34, E35, E41 by both parties; 11 award of a partial quotation: order items are the quoted lines, `excluded_items` lists the others, the dialog data lists them; 12 a superseded revision is never `is_current`, is absent from the comparison and cannot be awarded (`revision_superseded`) | 5.3 |
| `test_orders.py` | I-ORD-01 one order per award; 02 confirm sends `not_selected` to the others, and after a cancelled confirmed order and a re-award the second confirmation does not notify them again (PD5-52); 03 decline returns the RFQ to `closed`, another award allowed, the declined quotation refused; 04 buyer cancel before confirmation; 05 snapshot unchanged after vocabulary rename, factory rename and a new RFQ; 06 transitions by role and state (permission matrix, workflows section 7); 07 event chain; 08 complete from `confirmed` and from `in_progress` by the buyer owner, refused for a buyer member (`owner_required`); 09 cancel after confirmation and after start by either owner requires reason and note, ends the award and allows re-sourcing; 10 no cancellation after completion; 11 completion request: factory member or owner, once, only from `confirmed` or `in_progress`, status unchanged, event and buyer notification, refused for viewers, twice (`completion_already_requested`) and after an end; no automatic completion exists; 12 re-sourcing without reopening (PD5-39): after a cancellation the RFQ is `closed`, invitations, submissions, revisions and withdrawals are refused, another factory's existing quotation can be awarded, the cancelled order's quotation cannot (`quotation_already_awarded`), and the ended award and order are unchanged | 5.4 |
| `test_staff_support.py` | I-STF-01 staff owner, member and viewer read E44–E48; non-staff 403; a missing or unknown reason 422; 02 each read writes exactly one audit event with the target, `view` and `reason`, identifiers only; if the audit write fails the read fails and returns nothing; no customer notification is written; 03 drafts are never returned (404); 04 no staff write: every non-GET method on staff paths 405, every organization route 404 for staff; 05 rate limit `staff_support_read` | 5.5 |
| `test_sourcing_notifications.py` | I-NTF-01 each kind once to owners and members, not viewers; 02 data keys IDs only; 03 email only where the table says; 04 opt-out for `sourcing`, none for `orders`; 05 no prices or terms in rendered emails | each step adds its kinds; complete in 5.5 |

## 5. Concurrency tests (real PostgreSQL, `packly_e2e`)

Separate connections with barriers, as in
`tests/phase4/test_verification_concurrency.py`. Fixtures insert published
RFQs with near deadlines directly (the one-hour minimum is a service rule).

| ID | Race | Expected |
|---|---|---|
| C-01 | two awards of different quotations on one RFQ | one 201; the other 409 `award_exists`; one order |
| C-02 | award of revision n while the factory submits revision n+1 (RFQ closed by the award's due-close step or still published) | under PD5-22 the award needs `closed`, so the submit is refused once the close is recorded; never an award of a superseded revision |
| C-03 | submission at the deadline while the closing job runs | submission accepted only if its clock read precedes the deadline; otherwise 409; the RFQ ends `closed`; every `submitted_at` < deadline |
| C-04 | two invite requests for the same factory | one invitation |
| C-05 | two submits of the same draft | one new revision |
| C-06 | award retried with the same key in parallel | one award and one order; the other replays (or `idempotency_in_progress`); no deadlock |
| C-07 | factory confirms while the buyer cancels | one wins; the other 409; event chain consistent |
| C-08 | buyer revokes while the factory submits | one wins |
| C-09 | staff revoke verification while the buyer invites or awards | serialised on the organization row: refused after revocation, or committed before it |
| C-10 | two draft saves with the same version | one succeeds, the other `version_mismatch` |
| C-11 | **deadline through a lock wait** (deterministic): session A holds the RFQ `FOR UPDATE`; the submission request starts with the deadline 1.5 s ahead and blocks; the test waits until 0.5 s after the deadline; (a) A rolls back without change → 409 `deadline_passed`; (b) A commits a deadline close → 409 `rfq_not_published` | no revision submitted in either case; mirrors the PostgreSQL probe in the design review section 3.10 |
| C-12 | a user who is a member of the buyer joins the factory organization (identity invitation acceptance) while the buyer invites, or awards, that factory | serialised on the organization rows, never a deadlock: if the membership commits first the invite or award is refused `conflict_of_interest`; if the invite commits first it stands, and a later award is refused; if the award commits first it stands (residual, TM-15) |
| C-13 | award immediately after the deadline while a submission whose clock read preceded the deadline is still committing | the award's due-close step waits for the submission's RFQ share lock; the award sees the new revision (it can award it or another); never an award that misses a valid submission |

## 6. Security tests

| ID | Check |
|---|---|
| S-01 | route sweep: every Phase 5 route called by a member of another organization of each type returns 404 with the not-found body |
| S-02 | factory B cannot reach factory A's invitation, quotation, revisions, attachments or orders by any ID combination |
| S-03 | a non-invited and a revoked factory get 404 for the RFQ and its attachments |
| S-04 | role sweep of the permission matrix (workflows section 7), including every owner-only action of PD5-13, PD5-29 and PD5-53 called by a member (403 `owner_required`) and a viewer |
| S-05 | staff users (every staff role) get 404 on every Phase 5 organization route, and no staff route accepts a write |
| S-06 | downloads: unscanned refused when required, a file no longer `active` 404, another organization's file 404, draft files 404, superseded revision files of a submitted quotation and submitted revision files of a withdrawn quotation served, a factory whose invitation is revoked between two downloads gets 404 on the second, headers set |
| S-07 | deleting a file attached to a draft RFQ, a published RFQ, a revision or an order returns 409 `file_in_use` |
| S-08 | notification data, email bodies and structured logs of a full scenario contain no amount, price or note text |
| S-09 | quotas return 429 with `Retry-After` for each action key; the directory response contains only public fields |
| S-10 | parent mixing: quotation of RFQ A under RFQ B, item of RFQ A in a line for RFQ B, order of another party → 404 or 422 |
| S-11 | audit metadata of every new action passes the allowlist and contains identifiers only |
| S-12 | a request with cookies but no bearer token is unauthenticated (401) on Phase 5 writes |
| S-13 | a removed member replaying their own award key gets 404, not the stored body |
| S-14 | staff audit events of a full support session contain identifiers and enums only (no amounts, names, notes or search text) |

## 7. Operational tests

| ID | Check |
|---|---|
| OP-01 | the email provider fails after an award: award, order and in-app notification committed; the send job retries and succeeds or dies visibly; the order is untouched |
| OP-02 | the send job runs twice for one message: one provider call |
| OP-03 | the closing job: records each due close once (also when an award or cancel recorded it first), skips non-due RFQs, gauge `rfqs_overdue_open`, correctness with a stopped worker |
| OP-04 | migrations up, down, up and `check`; offline SQL renders |
| OP-05 | each downgrade refuses with data present and leaves data intact |
| OP-06 | idempotency cleanup purges the response body of completed keys older than 7 days, in batches, and keeps the tombstone with only the minimal fields (PD5-55); rows are never deleted; an in-flight key is never touched |
| OP-07 | reminders (PD5-34, approved): one per invitation per deadline value at 24 hours or less, a new one after an extension, none after submission or close; pending and accepted invitations reminded, none for declined or revoked ones |
| OP-08 | a retry with a purged key gets 409 `idempotency_key_expired` and creates nothing, for E02, E11, `POST /v1/factories` and the capability create |

## 8. Frontend tests (vitest, Testing Library, axe)

| ID | Subject |
|---|---|
| F-01 | RFQ editor: validation, items add, remove and reorder, attachments, save with version, conflict reload; Cairo deadline input (nonexistent time refused) |
| F-02 | publish, close and cancel dialogs: owner only (disabled with an "owner only" hint for members, absent for viewers), text, reason required for cancel, one request on double click, error mapping |
| F-03 | factory picker: filters, selection cap, eligibility errors per factory |
| F-04 | quotation editor: previews labelled, server totals after save, items may be left unquoted, deviation required for different quantity or unit, VAT treatment not prefilled and labelled as the factory's statement, no tax-status text, submit and withdraw owner only ("owner only" hint for members), withdraw reason required, submit once |
| F-05 | comparison: available while published; "not quoted" cells, coverage and not-like-for-like flags; withdrawn quotations absent, their revisions labelled withdrawn; superseded history separate and labelled; the award dialog lists excluded items; award only offered after close; no ranking; cards on narrow screens |
| F-06 | award and order actions (including the completion request): one request per click; actions shown by role (award, confirm, decline, complete, cancel owner only); cache updates |
| F-07 | free text renders as text (no HTML) |
| F-08 | money and date formatting (`ar-EG`, two and four decimals, Cairo dates and times with offsets) |
| F-09 | axe: no serious violations on each new page |
| F-10 | factory listing toggle on the profile page (owner only) |

## 9. Browser end-to-end (Playwright, `frontend/e2e/rfq.spec.ts`, `orders.spec.ts`)

Test data: users sign up through the UI as today; verified factories come
from a new guarded seed command `scripts/e2e_server.py seed-verified-factory
--org-id <uuid>` that runs the real Phase 4 approval path with a seeded staff
reviewer and lists the factory (same guards as the existing seeds:
`packly_e2e` only, migration head, refusal tests in `tests/test_e2e_seed.py`).

**Short deadlines in the browser (B-D):** the one-hour minimum makes a real
deadline impossible to reach in a browser test, and the freeze trigger
forbids moving a deadline earlier. The plan adds a test-only setting
`rfq_min_deadline_seconds` (default 3600; any other value refused at start-up
unless `APP_ENV=test`, mirroring the existing `--access-ttl` flag of
`e2e_server.py serve`), passed as `--rfq-min-deadline-seconds 60` by the
Playwright web server. Production behaviour is unchanged; a settings test
proves the refusal outside test mode.

| ID | Scenario |
|---|---|
| B-A | Successful transaction: a buyer member creates an RFQ with several items; the buyer owner publishes; the member invites two factories; factory members accept and prepare drafts, and each factory owner submits; one quotes only some items; the buyer reads both as they arrive and sees "not quoted" for the missing items; the buyer owner closes early, compares and awards one (the dialog lists the excluded items); the factory owner confirms; both see identical order details; the other factory sees "not selected"; the buyer owner completes the order |
| B-B | Revision: a factory submits; the buyer reads revision 1; the factory revises; the buyer sees revision 2 as current and revision 1 under history, labelled superseded; after close the award uses revision 2 (the `revision_superseded` guard for a stale page is also proved at the API level, I-AWD-03) |
| B-C | Unauthorized access: a non-invited factory, another buyer, another factory on a quotation URL, a factory viewer on order actions, a buyer member on award and publish, a factory member on submit; each sees not-found or no action, with no data. (Staff support reads are API-tested, I-STF) |
| B-D | Deadline and concurrency (with `--rfq-min-deadline-seconds 60`): the buyer publishes with a deadline about 90 s ahead; factory A submits before it; the test waits until the RFQ page shows closed (polling, up to 150 s); factory B's submit is refused with the deadline message; two buyer owner tabs award different quotations (one success, one conflict message); the factory owner confirms in one tab while the buyer owner cancels in another (one wins, the other reloads with a message). Notification failures are OP-01/OP-02, not browser tests |
| B-E | Accessibility and layout: axe on each new page; comparison at 360 px; keyboard-only award flow |

## 10. Transition coverage

Every transition has an allowed-actor test and refusal tests (U-05 for the
full table; integration tests below for behaviour).

| Transition | Tests |
|---|---|
| R1, R2, R3 | I-RFQ-01, 03, 04 |
| R4 | I-RFQ-05, 11 |
| R5 | I-RFQ-06 |
| R6 | I-RFQ-08 |
| R7 | I-RFQ-07, I-RFQ-13, I-AWD-05, OP-03, C-03 |
| R8 | I-AWD-04–08 |
| R9 | I-RFQ-09, 13 |
| R10 | I-ORD-03, 04, 09, 12 |
| R11 | I-RFQ-10 |
| I1 | I-INV-01–04, 06, C-04, C-09, C-12 |
| I2 | I-INV-08 |
| I3, I4 | I-INV-05 |
| I5 | I-INV-07, C-08 |
| Q1, Q2, Q3 | I-QUO-01–03, 10, C-10 |
| Q4 | I-QUO-04–07, I-QUO-13, I-QUO-14, C-03, C-05, C-11, DB-11, DB-21 |
| Q5 | I-QUO-08, I-QUO-14 |
| A1 | I-AWD-03–08, I-AWD-11, I-AWD-12, C-01, C-02, C-06, C-09, C-13 |
| O1 | I-AWD-07, I-ORD-01 |
| O2 | I-ORD-02, C-07 |
| O3 | I-ORD-03 |
| O4 | I-ORD-04, C-07 |
| O5 | I-ORD-06 |
| O6 | I-ORD-08 |
| O7, O8 | I-ORD-09 |
| O9 | I-ORD-10, DB-15 |
| O10 | I-ORD-11, DB-16, DB-17 |
| Listing (E42) | I-DIR-01, F-10 |
| Staff reads (E44–E48) | I-STF-01–05, S-05, S-14 |

## 11. Traceability

Every INV-nn has DB-nn; every RK-nn has the tests in the threat model
section 4; every endpoint E01–E48 appears in an integration test file
(implementation plan section 7).

## 12. Test ownership

Each test ID is **owned** by the step that creates it, and that step's gate
runs it; later steps add cases for their own routes to sweep tests (marked +)
and never change the owner's existing cases. Dependencies point only to
earlier steps.

| Step | Owns |
|---|---|
| 5.1 | U-04, U-05 (+ each step adds its transitions), U-06; DB-01–DB-03, DB-05 (+), DB-18 (+), DB-20 (+); I-RFQ-01–13; S-01 (+), S-04 (+), S-05 (+), S-07 (+), S-12 (+); OP-04 (+), OP-05 (+: each migration's downgrade guard); F-01, F-02, F-09 (+) |
| 5.2 | U-01–U-03; DB-04, DB-06–DB-11, DB-21; I-DIR-01–03; I-INV-01–12; I-QUO-01–14; C-03, C-04, C-05, C-08, C-09 (+: award case in 5.3), C-10, C-11, C-12 (+: award case in 5.3); S-02, S-03, S-06 (+), S-09, S-10 (+); OP-03 (+: award case in 5.3); F-03, F-04, F-07, F-08, F-10 |
| 5.3 | U-07, U-08, U-09; DB-12–DB-17 (+), DB-19; I-AWD-01–12; C-01, C-02, C-06, C-13; S-13; F-05, F-06 (+) |
| 5.4 | I-ORD-01–12; C-07 |
| 5.5 | I-NTF-01–05 (each step asserts its own kinds inside its integration tests; 5.5 adds the cross-cutting checks); OP-01, OP-02, OP-06, OP-07, OP-08; S-08, S-11, S-14; I-STF-01–05; B-A–B-E |

Extensions by later steps (owner unchanged): the 5.3 database tests for orders
gain the transition and completion-request cases in 5.4; the sweep tests
marked (+) gain each later step's routes.
