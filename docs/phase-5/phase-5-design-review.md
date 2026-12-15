# Phase 5A: design review report (revision 4, 2026-12-09)

Scope: the ten Phase 5 planning documents in `docs/phase-5/`. Planning only:
no application code, tests, migrations, dependencies or configuration were
changed. Revision 4 applies the founder decisions approved on 2026-12-09;
its correction (revision 4.1, same day) applies the second approval round:
PD5-53–PD5-57, the order-cancellation rights and the sources of truth
(section 2.0.6).
Phase 5 is **not implementation-ready** (section 6) and not production-ready.

## 1. Basis

| Item | Value |
|---|---|
| Base of the planning branch | `main` at `4569ae2`; revision 2 `c586e42`; revision 3 `3322ce6` |
| Phase 4 | PR #16 **open, draft, not merged**; CI re-checked read-only on 2026-12-09: head `a178c83`, the browser job fails (121 passed, 2 failed, both Firefox "Page crashed": `factory.spec.ts:80`, `organizations.spec.ts:85`), the other five checks pass, no newer run; branch inspected at `a178c83`; a hard prerequisite (gate G0: merged **and** CI green, PD5-38) and not production-ready even after merging (P1–P8, scanner benchmark not run) |
| PostgreSQL used for checks | **16.16** (Debian 16.16-1.pgdg12+1, the `pgvector/pgvector:pg16` image of CI and compose), on the local **test** database; every probe ran in a **minimal scratch schema** that was rolled back or dropped (0 left behind). The real Phase 5 migrations do not exist |
| Code read | `core/idempotency.py`; `modules/notifications/service.py`; `modules/identity/models.py`, `repository.py`, `service.py`, `invitation_service.py` (organization locks; memberships hard-deleted, removal audited); `modules/catalog/router.py` (keyed `POST /v1/factories`), `modules/catalog/service.py` (`_ensure_wa_phone_free`); **[P4]** `modules/catalog/models.py` (`factories.wa_phone` and `org_id` UNIQUE; no uniqueness on `capabilities`), `profile.py`, `capability_router.py` (keyed create, access before replay), `capabilities.py` (`ensure_below_limit`), `modules/catalog/deps.py` (`StaffAccess` roles), `modules/files/models.py`; `tests/test_openapi.py`, `tests/test_api_docs.py` |

## 2. Revision 4: founder decisions applied

### 2.0.1 Approved founder decisions (2026-12-09) and where they are applied

| Decision | Applied in |
|---|---|
| PD5-13 owner-only award, confirm, decline | workflows section 7; API actors; S-04, U-05 |
| PD5-02/40 opt-in, verified-only directory | unchanged design (FR-DIR, E12, E42) |
| PD5-21 no sealed bidding, factories never see competitors | product spec FR-AWD-01/02, FR-INV-07; workflows visibility; architecture 5.2; API E28–E32 (no `quotations_sealed`); U-08, I-QUO-13, I-AWD-09, F-05, B-A, B-B; TM-24 rewritten; sealed bidding in decisions section 3 as a post-launch experiment |
| PD5-22 award only after close, early close | A1 precondition 2 unchanged; race analysis architecture 4.3 and C-13 (section 3.10) |
| PD5-20 partial quotations | FR-QUO-03, FR-AWD-03/04/05; submit trigger (c), INV-11; `quotation_empty`; comparison coverage and `not_quoted`; `orders.excluded_items`; U-09, DB-11, I-QUO-04, I-AWD-01, I-AWD-11, TM-29 |
| PD5-41 withdrawn out of the comparison; superseded visible as history | FR-AWD-02, FR-AWD-08; E29, E30, E32; `is_current`; I-AWD-09, I-AWD-12, TM-30 |
| PD5-42 VAT stored separately, no tax claims, accountant review | product spec section 7 labels; data model section 3; F-04; TM-28 |
| PD5-51 `valid_until` ≥ the deadline's Cairo date | unchanged rule; extension handling PD5-58 |
| PD5-29 mandatory reason on every cancellation | revoke and withdraw reasons added (PD5-59): data model, workflows I5/Q5, API E15/E26, I-INV-07, I-QUO-08, DB-04, DB-06 |
| PD5-39 re-sourcing without reopening | R10 text, re-sourcing paragraph, FR-ORD-05, I-ORD-12 |
| PD5-30/50 buyer completes, one completion request, no auto-completion | unchanged design; I-ORD-11 asserts no automatic completion |
| PD5-35 current members only; former members an accepted residual risk | PD5-35, TM-15, product spec section 10 |
| PD5-14 staff read-only, audited | FR-STF-01–03; architecture 5.5; API E44–E48 (Step 5.5); M5.5 audit actions; permission matrix; TM-05, TM-31, RK-24; I-STF-01–05, S-05, S-14 |
| PD5-34 one reminder 24 h before the deadline to invited factories that have not submitted | Step 5.5; recipients widened to pending and accepted invitations (architecture section 6 and 7, OP-07); OP-07 no longer conditional |
| PD5-31 seven-day retention | decisions section 6 re-analysed against code; tombstone proposal PD5-55; OP-06, OP-08, TM-32, RK-23 |

### 2.0.2 Open founder decisions

None. PD5-53–PD5-57 and the order-cancellation rights were approved on
2026-12-09 in a second round (section 2.0.6; decisions section 2).

The actions the PD5-53 list did not name were then confirmed by the founder
as **member allowed**: RFQ drafts (create, edit, delete, duplicate), deadline
extension, directory search, accepting or declining an invitation, quotation
drafts (save, start from the current revision, discard). Viewers stay
read-only. No permission question remains open.

### 2.0.3 Accepted risks (founder)

Former and post-award members are not checked (PD5-35, TM-15); open bidding
allows price shopping during the round (PD5-21, TM-24); staff of every role
can read commercial data, detectable through the audit trail (PD5-14,
PD5-56); unilateral cancellation after confirmation, with no dispute or
mutual-consent workflow (PD5-29); owner-only binding actions depend on owner
availability (PD5-53); permanent tombstones keep user IDs, keys and request
hashes (PD5-55).

### 2.0.4 Sources of truth and unavailable sources

| # | Item | Resolution |
|---|---|---|
| 1 | `CLAUDE.md` | does not exist in this repository, its history or the other worktrees; every reference to it was removed. The root `README.md` "Sources of truth" section names the documents that do exist |
| 2 | External business-rule document (BR-nn IDs) and its "table 2.6" | not available in the repository; every BR-nn citation was replaced by the PD5 ID recording the rule (decision register header). No table 2.6 of cancellation rules exists in the repository; Phase 5 cancellation rules are PD5-29 and workflows sections 2–6 |
| 3 | Which member actions are binding | resolved by PD5-53 |

Authoritative for Phase 5: `phase-5-decisions.md` (business decisions) and
`phase-5-workflows.md` (permissions and state transitions).

### 2.0.5 Defects found while applying revision 4

| # | Defect | Fix |
|---|---|---|
| 1 | Revoke and withdraw had no reason, contrary to PD5-29 | reasons PD5-59 |
| 2 | Partial quotations made "one line per item" checks, `quotation_incomplete` and the comparison totals wrong | ≥ 1 line rule; `quotation_empty`; coverage and `not_quoted` |
| 3 | An award of a partial quotation had no defined order content | `excluded_items`; PD5-54 open |
| 4 | Revision 3 claimed "a submission after the deadline is impossible even through a lock wait" as a deliverable | restated as established only when C-03, C-11, C-13 and DB-21 pass |
| 5 | PD5-51 versus a later deadline extension: a submitted revision may then end before the new deadline | PD5-58: checked at submission and award; warning on extension |
| 6 | PD5-31: the claim that only drafts can repeat was incomplete — the **[P4]** capability create has no uniqueness and duplicates too; `POST /v1/factories` is protected by `wa_phone` UNIQUE | decisions section 6 corrected; tombstone PD5-55 |
| 7 | E32 served only the current revision, contradicting PD5-41 history | current and superseded |
| 8 | Staff section of every document said "no access" | replaced by audited read-only access |
| 9 | PD5-34: the reminder went to accepted invitations only; the approval says invited factories that have not submitted | pending and accepted invitations without a submitted quotation |
| 10 | Validity was described as "checked at award only" in the product spec and workflows while PD5-51 checks it at submission too | both places state the submission range check and the award expiry check (PD5-58) |
| 11 | `close_reason` still mentioned the rejected award-while-published alternative | removed (PD5-22 approved) |
| 12 | Revision 4 recorded order cancellation as owner-only, and the per-stage cancellation rights, as **approved**, although the first round approved only owner-only award, confirmation and decline (PD5-13) and the mandatory reason (PD5-29) | found in the founder review; the founder then approved the cancellation rights explicitly (second round, PD5-29) |

### 2.0.6 Second approval round (2026-12-09) and where it is applied

| Decision | Applied in |
|---|---|
| PD5-53 owner-only submit, revise, withdraw, complete, publish, close early, cancel RFQ; member start, completion request, invite, revoke | decisions section 2; workflows R4, R6, R9, Q4, Q5, O6, matrix and its note; API E06, E08, E09, E25, E26, E39; product spec actors, J1, J4–J7, FR-RFQ-07/10/11, FR-QUO-06/08, FR-ORD-03, UX action visibility, limitations; TM-04, RK-14; tests U-05, S-04, I-RFQ-12, I-QUO-14, I-ORD-08, F-02, F-04, F-06, B-A, B-C; implementation plan 5.1, 5.2, 5.4 |
| PD5-54 award only quoted items, immutable excluded items, listed in the award confirmation, no split awards | FR-AWD-06, FR-ORD-01, J5; workflows A1; data model `excluded_items` (in the snapshot hash); I-AWD-11, DB-15, F-05, B-A |
| PD5-55 permanent minimal tombstones | decisions section 6 (fields and privacy rationale); data model 2.5; architecture section 6; API 1.4; OP-06, OP-08; TM-32 |
| PD5-56 every staff role, reason required, drafts hidden, no writes, fail-closed audit, no per-read notification | FR-STF-01/02; architecture 5.3, 5.5; API 3.5 (`StaffAccess(viewer)`); matrix; TM-05, RK-24; I-STF-01, I-STF-02 |
| PD5-57 (a) re-sourcing after decline | R10, re-sourcing paragraph, FR-ORD-05; I-ORD-03 |
| PD5-57 (b) withdrawn history visible, marked withdrawn, excluded from comparison and award | workflows visibility paragraph, Q5 and the quotation rules; architecture 5.2, 5.3; API `offer_state`, E28, E30, E32; FR-AWD-02, FR-AWD-08, product spec UX labels; TM-07, TM-30; U-08, I-AWD-09, S-06, F-05 |
| Order cancellation rights | PD5-29 row; workflows O4, O7, O8 and the no-dispute paragraph; FR-ORD-04 (unchanged design, now approved) |
| Sources of truth | decision register header, workflows header, section 2.0.4, root `README.md` |

### 2.1 Found in revision 2 by this review (fixed in revision 3)

| # | Defect | Fix | Where |
|---|---|---|---|
| 1 | The factory had no way in Packly to signal that work was done; buyer-only completion could leave orders open with no record | founder decision PD5-50 (recommended: one completion request, no status change); E43, O10, `completion_requested_at`, `order.completion_requested` | decisions; workflows O10; data model `orders`; API E43 |
| 2 | Cancellation reasons missed common causes (deposit not paid, delivery late) | `payment_not_received`, `delivery_delayed` | PD5-29; data model `orders.end_reason` |
| 3 | A quotation could not say whether VAT applies; a non-registered factory was indistinguishable from an omission; the comparison showed only one total | `vat_treatment` (`vat_added` / `no_vat`) with a rate CHECK; totals excluding and including VAT side by side; no prefilled rate; professional tax validation before production (PD5-42) | product spec FR-QUO-02, FR-AWD-04; data model; API |
| 4 | Charges: per-unit or one-time unclear; no setup kind; shipping charge with `ex_works` possible | one-time, excluding VAT; kind `setup`; `charge_not_applicable` | FR-QUO-04; data model; submit trigger (e) |
| 5 | MOQ meaning unclear when the offered quantity must be ≥ MOQ | MOQ is informational | FR-QUO-03; data model section 3 |
| 6 | Amount overflow behaviour undefined | `amount_too_large` before writing (overflow verified, 3.7) | PD5-25; API |
| 7 | Idempotency retention not analysed per endpoint; existing keyed endpoints not named | per-endpoint table separating request-level idempotency from permanent business uniqueness; `POST /v1/factories` and the **[P4]** capability create named | decisions section 6; PD5-31 |
| 8 | Submit without a draft and "revise" while a draft exists had no refusal codes | `quotation_no_draft`, `quotation_draft_exists` | API 1.5, E23, E25; workflows Q4 |
| 9 | Conflict of interest: the former-member gap was stated without its cause, and C-12 said "logged" without defining any log | precise rule (current members, invite and award, re-award included; joins after the award ignored; memberships are hard-deleted, so former membership exists only in audit); C-12 rewritten | PD5-35; TM-15; C-12 |
| 10 | "Verified", "listed" and eligibility were used inconsistently | four definitions in product spec section 3, referenced everywhere | product spec; workflows; FR-INV-01; FR-AWD-06 |
| 11 | O2 notified "every other factory" while the re-sourcing text said "not notified again" | `rfq_invitations.not_selected_at`, at most once (PD5-52) | workflows O2; data model; I-ORD-02 |
| 12 | Reminder deduplication ignored deadline extensions | dedupe key includes the deadline value | architecture section 6; PD5-34; OP-07 |
| 13 | `order.document_viewed` and `quotation.attachment_viewed` were written in 5.3 but their audit allowlist was planned for M5.4 or not at all (a back-reference to a later step) | allowlist per migration | data model section 6; architecture section 8 |
| 14 | Category `orders` used in 5.3 without an owning step | owned by 5.3 | architecture section 7; implementation plan |
| 15 | Several test IDs were listed under more than one step | one owner per test ID; later steps extend sweep tests | test plan section 12 |
| 16 | I-ORD-06 cited "matrix section 6"; the matrix is workflows section 7 | fixed | test plan |
| 17 | FR-RFQ-11 and J7 omitted factories with a withdrawn quotation from cancel notifications (R9 had them) | aligned | product spec |
| 18 | Declining an accepted invitation was undefined | refused; the factory simply does not submit (PD5-04) | workflows section 3; FR-INV-03 |
| 19 | Attachment access was described per route but not per state; inactive files and a revocation between downloads unspecified | state table per path | architecture section 5.3; S-06 |
| 20 | Time-zone data source undocumented; a browser/database disagreement would be invisible; countdowns used the client clock | tz data source recorded (`--with-system-tzdata`); server-computed Cairo time shown after saving; `server_time` in reads; runbook check | architecture section 10; API 1.3; product spec section 7 |
| 21 | Revision 2 said database techniques were "checked" without saying the checks used scratch schemas, not the real tables | wording corrected; verification matrix (3.13) | data model; this review |
| 22 | FR-RFQ-12 "any RFQ the caller can see" was ambiguous | the caller's organization's RFQs | product spec |
| 23 | PD5-42 mixed VAT and validity rules | validity split into PD5-51 | decisions |
| 24 | The register gave "delta" but not business and technical consequences separately, and no exact questions for some rows | consolidated register with all required columns | decisions section 1 |
| 25 | Limitations were scattered | product spec section 10 | product spec |
| 26 | Workflows said every order transition locks RFQ, award and order, while the architecture locked only the order for O10 | O10 locks only the order (a suffix of the global order) | workflows section 6 |
| 27 | OP-03 (owned by 5.2) included the "award recorded the close first" case, which needs 5.3 | marked as a 5.3 extension | test plan section 12 |
| 28 | `validity_invalid` and Q4 still cited PD5-42 after validity moved to PD5-51 | fixed | API 1.5; workflows Q4 |

### 2.2 Found in revision 1 (fixed in revision 2, kept for the record)

| # | Defect | Fix |
|---|---|---|
| 1 | FR-RFQ-10 allowed cancelling drafts; R9 did not | drafts are deleted, never cancelled (PD5-45) |
| 2 | Deadline semantics undefined; an award could bypass the deadline close | effective close at the deadline; first writer records it (PD5-44) |
| 3 | Award while published conflicted with sealed bidding | award only after close (PD5-22) |
| 4 | Deadline check used `now()` | locks, then `clock_timestamp()` in a separate statement (PD5-43) |
| 5 | Lock order missed the idempotency wait | global order with the key first (PD5-48) |
| 6 | A cancelled confirmed order left the RFQ awarded with no path forward | every end before completion returns the RFQ to `closed` (PD5-39) |
| 7 | Completion reachable only after a factory-only transition | buyer completes from `confirmed` or `in_progress` (PD5-30) |
| 8 | Cancellation not separated by stage | per-stage rules (PD5-29) |
| 9 | Withdrawn and superseded visibility undefined | PD5-41 |
| 10 | Quotation completeness, partial quantities and units unclear | PD5-20 |
| 11 | MOQ unit, lead and delivery days overlapped | defined |
| 12 | Open vs. sealed treated as technical | founder decision PD5-21 |
| 13 | Directory without consent or field list | PD5-40, FR-DIR-03 |
| 14 | Owner-only for everything | PD5-13 |
| 15 | Conflict of interest only at invitation | also at award (PD5-35) |
| 16 | Cascade claim false | PD5-49 |
| 17 | Deferred trigger unnecessary | PD5-46 |
| 18 | B-D impossible under the one-hour minimum | test-only setting (Step 5.5) |
| 19 | Transitions not mapped to tests | test plan section 10 |
| 20–30 | Wrong section references, wrong test file, wrong status code, notifications before invitations existed, hook and E41 step placement, `zoneinfo` dependency, deadline input format, version check vs. due close, cancel recipients | fixed in place |

## 3. Technical adversarial review

Each item: constraint, design, failure modes, tests.

### 3.1 Factory directory visibility

*Constraint:* no buyer-visible factory data exists; the **[P4]** profile
holds contact data (`wa_phone`, `address`) and legacy metrics
(`response_rate`, `avg_reply_min`) that must not leak. *Design:* opt-in flag
on `factories` (PD5-40), verified only, a response schema with exactly the
public fields (FR-DIR-03), member-or-owner buyers only, quota. Verification
and listing are separate (product spec section 3); unlisting and losing
verification never touch existing records. *Failure modes:* a new profile
column exposed by a generic serializer (prevented by an explicit schema; S-09
asserts the field set); scraping (quota, opt-in; residual). *Tests:*
I-DIR-01–03, S-09.

### 3.2 Roles and permissions

*Constraint:* three roles exist (`owner`, `member`, `viewer`); no
per-permission model. *Design:* owner-only for every binding action:
award, confirm, decline (PD5-13), order cancellation (PD5-29), quotation
submission, revision and withdrawal, order completion, RFQ publication, early
close and cancellation (PD5-53); members prepare. Staff have no write route
at all (PD5-14). *Failure modes:* a route using the
wrong minimum role (S-04 matrix sweep, U-05). *Tests:* S-04, U-05, I-INV-05,
I-ORD-06.

### 3.3 Conflict of interest

*Constraint:* identity adds members after locking the organization row `FOR
UPDATE` (`get_organization_for_update`, `_lock_for_invitee`) and removes them
with a hard `DELETE` (audited). *Design:* invite and award take both
organization rows `FOR SHARE` before checking shared current members, so a
concurrent membership addition is serialised (scratch probe: a `FOR SHARE`
lock blocked an identity-style `SELECT … FOR UPDATE` of the same row until
release). *Failure modes:* member joins after the invitation → refused at
award; member joins after the award → ignored (residual); member leaves just
before → not caught (former membership exists only in `audit_events`;
**accepted residual risk**, PD5-35). *Tests:* I-INV-06,
I-AWD-04, C-12.

### 3.4 Cross-organization attachments

*Constraint:* files are organization-scoped; **[P4]** `files` has
`UNIQUE (id, organization_id)`. *Design:* four scoped download routes, each
resolving the business relationship and its state in one query
(architecture 5.3); composite FKs ensure a party attaches only its own files;
buyer downloads only of submitted or superseded revisions of submitted or
withdrawn quotations; staff downloads audited; inactive and unscanned files refused;
delete refusal. *Failure modes:* a draft's file reachable by ID (404), an unscanned file (409), a
factory revoked between two downloads (404 on the second). *Tests:* S-03,
S-06, S-07, DB-18.

### 3.5 Verification revocation races

*Constraint:* **[P4]** verification transitions take `lock_org` (`FOR
UPDATE`) first. *Design:* invite and award take the factory row `FOR SHARE`
and read `verified` under it; `FOR KEY SHARE` must not be used (it did not
block `UPDATE … SET verified` in the scratch probe). *Failure modes:*
revocation commits first → refused; invitation or award first → valid, a
later revocation does not touch it (PD5-23). *Tests:* C-09.

### 3.6 Generated-column foreign key (award pointer) and the cascade trigger

Scratch probe on 16.16 (`rfqs.active_award_flag` generated,
`rfq_awards.active` generated, FK `(active_award_id, id, active_award_flag)
→ (id, rfq_id, active)`):

| Case | Result |
|---|---|
| FK with `ON UPDATE CASCADE` on the generated column | `ERROR: invalid ON UPDATE action for foreign key constraint containing generated column` |
| pointer to own active award | OK |
| pointer of RFQ 2 to RFQ 1's award | `violates foreign key constraint "ptr"` |
| ending an award still pointed to | `update or delete on table "awards" violates foreign key constraint "ptr"` |
| clear pointer, then end the award | OK, OK |
| pointer to an ended award | `violates foreign key constraint "ptr"` |
| second active award for one RFQ | `duplicate key value violates unique constraint "one_active"` |

Cascade: a naive child `BEFORE DELETE` trigger reading the parent during
`DELETE FROM rfqs` found no parent row and raised (revision 1's claim was
wrong). The fixed trigger (allow when the parent is not visible) was probed
in revision 3:

| Case | Result |
|---|---|
| delete a draft RFQ with two children (cascade) | OK |
| delete a child of a published RFQ directly | `rfq 2 is published, children frozen` |
| insert a child into a published RFQ | `rfq 2 is published, children frozen` |
| delete a published RFQ | `only drafts can be deleted` |

*Tests:* DB-19, DB-03.

### 3.7 Quotation totals, triggers, rounding and overflow

Scratch probes: a deferred constraint trigger and an immediate `BEFORE
UPDATE OF status` trigger both refused an inconsistent subtotal (`totals
mismatch on revision 2`); the immediate one fails at the statement, so it is
used (PD5-46). Revision 3 probe of the deadline part of the submit trigger:
a caller-supplied `submitted_at = 2000-01-01` was overwritten with
`clock_timestamp()`; a submission 0.5 s after the deadline was refused while
the stored status was still `published`. Rounding: `round(2.345,2)=2.35`,
`round(0.125,2)=0.13`, `round(1.005,2)=1.01`,
`round(1000.000*0.0035,2)=3.50`. Overflow:
`round(99999999.999 * 99999.9999, 2)::numeric(14,2)` →
`numeric field overflow … must round to an absolute value less than 10^12`.
**Not probed:** the completeness, deviation and shipping checks of the
trigger (plain SQL, proved by DB-09 and DB-11). *Tests:* DB-09, DB-11, DB-21,
U-01–U-03.

### 3.8 Idempotency scope, retention and cleanup

*Constraint (code reading, not executed):* `begin()` inserts the key row with
`ON CONFLICT DO NOTHING` inside the business transaction; `complete()` stores
the response and commits; a failure rolls the row back; a concurrent
duplicate waits on the unique index, then replays; replay happens after the
route's access dependency. Existing keyed endpoints: `POST /v1/factories`
(main) and the **[P4]** capability create. *Design:* `begin()` before any row
lock (PD5-48); one 7-day retention for every keyed endpoint (PD5-31, founder);
permanent business uniqueness per endpoint (decisions section 6) prevents
duplicate invitations, revisions and awards after a key is gone; only drafts
can repeat — **corrected in revision 4**: the **[P4]** capability create
also repeats (no uniqueness, only a count limit), while `POST /v1/factories`
is protected by `factories.wa_phone` UNIQUE (checked in code). The founder
approved a permanent minimal tombstone (PD5-55): the body is purged, the key row stays, and
`begin()` answers 409 `idempotency_key_expired`; this needs a change to
`core/idempotency.py` (today a row with a NULL body and a status would be
replayed as a NULL body). *Failure modes:* an in-flight key deleted (impossible: only rows
with a stored response are deleted, and uncommitted rows are invisible to the
job); a removed member replaying (404 from access first, S-13); a retry after
7 days (decisions section 6). *Tests:* C-06, OP-06, S-13.

### 3.9 Cairo time and daylight saving

Scratch probe (`AT TIME ZONE 'Africa/Cairo'` on 16.16): `2026-04-23
21:59:59Z → 23:59:59`, `22:00:00Z → 2026-04-24 01:00:00` (spring forward);
`2026-10-29 20:59:59Z → 23:59:59`, `21:00:00Z → 23:00:00` (fall back);
`2026-12-09 12:00Z → 14:00`. Local to instant: nonexistent `2026-04-24 00:30`
→ `2026-04-23 22:30Z`; ambiguous `2026-10-29 23:30` → `21:30Z` (the second,
standard-time occurrence). Revision 3: `pg_timezone_names` lists
`Africa/Cairo` (offset +02:00 on 2026-12-09) and `pg_config` shows
`--with-system-tzdata=/usr/share/zoneinfo`, so rules come from the image's
tz data. Policy: instants stored as `timestamptz`; deadlines accepted only
with an offset; the UI converts Cairo wall time (refusing nonexistent times,
second occurrence for ambiguous ones) and shows the server-computed Cairo
time after saving; the 1-hour and 60-day rules, the closing job, the
24-hour reminder window and B-D all compare instants, so DST never shifts
them; only Cairo dates (`valid_until`, target date, "today") use the
conversion. *Tests:* U-06, F-01, F-08, OP-07.

### 3.10 Lock ordering, deadline race and transaction boundaries

Scratch probe with two connections (asyncpg), deadline 1.5 s ahead, the
submitter's transaction started before it and waited on `FOR SHARE` while
another session held `FOR UPDATE` until after it:

| Check | Lock released unchanged | Holder committed `closed` |
|---|---|---|
| `now() < deadline` | ACCEPT (wrong) | ACCEPT (wrong) |
| `clock_timestamp() < deadline` in the locking `SELECT` | ACCEPT (wrong) | refuse |
| separate `SELECT clock_timestamp()` after the lock | refuse | refuse (status `closed`) |

Also: `FOR SHARE` on an organization row blocked `UPDATE … SET verified` and
`SELECT … FOR UPDATE` (lock timeout); `FOR KEY SHARE` did not block the
update. Deadlock analysis (reasoning, proved by the C-nn suites): Phase 5
takes organization rows first and only shared; identity and verification take
an organization row first and no Phase 5 rows; order transitions, the
completion request and the job take subsets of the global order; the
idempotency wait precedes all row locks. Award after the deadline (PD5-22):
the award's due-close step needs the RFQ exclusive lock and therefore waits
for any submission holding it shared, so a submission whose clock read
preceded the deadline is committed before the award reads the quotations
(reasoning; to be proved by C-13). A buyer read between the deadline and
that commit can be stale; that is not a wrong award. The race is **not**
claimed eliminated until C-03, C-11, C-13 and DB-21 pass on the real code.
*Tests:* C-01–C-13, DB-21.

### 3.11 Atomic business change, audit and notifications

*Constraint (code reading):* `notify()` flushes the in-app row and calls
`queue_email`, which adds the `email.send` job row, without committing;
`audit.record` and `enqueue` add rows to the session. *Design:* every
transition's audit event, order event and notifications are listed in
workflows section 8 and written in its transaction (the job table is the
outbox); email delivery is a separate retried job that writes no business
table; close notifications are written only by whoever records the close;
`rfq.not_selected` at most once per invitation. *Failure modes:* duplicate
close notification (re-check under the exclusive lock); duplicate
not-selected after a re-award (PD5-52); email failure (business record
intact). Payloads are UUIDs; templates carry no prices, terms or
attachments. *Tests:* I-NTF-01–05, I-ORD-02, OP-01–OP-03, S-08.

### 3.12 Five-step boundaries

Every requirement, endpoint, table, job, event, notification kind,
authorization rule and test has one owning step (implementation plan
section 9, test plan section 12); no step uses a later step's work (5.1 has
no notifications; the `orders` category, `order.document_viewed` and
`quotation.attachment_viewed` arrive with 5.3; hooks, the completion request
and re-sourcing with 5.4; the staff support reads (over earlier tables), the
idempotency tombstone, the browser deadline setting and the final sweeps
with 5.5). Each step ends with an independently testable milestone and a gate;
the three-browser suite runs only at the final gate.

### 3.13 Verification matrix

| Claim | Evidence class | Evidence | Still required at implementation |
|---|---|---|---|
| Generated-column FK pointer refuses wrong, ended and cross-RFQ pointers; `ON UPDATE CASCADE` rejected | engine behaviour, **scratch schema** | 3.6 | DB-19 on M5.3 (5.3) |
| Draft deletion cascades through the fixed child trigger; published children frozen | **scratch schema** | 3.6 (revision 3) | DB-03 on M5.1 (5.1) |
| Immediate submit trigger: totals refusal; `submitted_at` from `clock_timestamp()`; refusal after the deadline while stored `published` | **scratch schema** | 3.7 | DB-09, DB-21 on M5.2 (5.2) |
| Submit trigger completeness, deviation and shipping checks | **design only, not probed** | — | DB-11 (5.2) |
| Deferred constraint trigger works | **scratch schema** (not used) | 3.7 | — |
| `round(numeric, 2)` half-up for non-negative values; `NUMERIC(14,2)` overflow at 10^12 | engine behaviour, **scratch** | 3.7 | U-01–U-03 (5.2) |
| Cairo DST conversions; tz data from the image | engine behaviour and build configuration | 3.9 | U-06 (5.1); frontend helper F-01 (5.1) |
| Lock-wait deadline race: only a separate `clock_timestamp()` after the locks refuses | **scratch schema**, two real connections | 3.10 | C-11 on the real service (5.2) |
| `FOR SHARE` blocks `UPDATE` and `SELECT … FOR UPDATE`; `FOR KEY SHARE` does not block `UPDATE` | engine behaviour, **scratch** | 3.10 | C-09, C-12 against the real identity and verification code (5.2, 5.3) |
| `begin()` before locks prevents duplicate-request deadlocks | **code reading and reasoning, not executed** | 3.8 | C-06 (5.3) |
| Conflict-of-interest check serialises with membership additions | reasoning from the verified lock conflict and **code reading** of identity locks | 3.3 | C-12 (5.2, award case 5.3) |
| Award, RFQ state, order, snapshot, audit and notifications commit atomically | standard single-transaction semantics and **code reading** (`notify`, `audit`, `enqueue` never commit); **not executed** | 3.11 | I-AWD-06, I-AWD-07, C-06, OP-01 (5.3, 5.5) |
| Email failure never changes business state | **code reading** of the send job | 3.11 | OP-01, OP-02 (5.5) |
| Due close recorded exactly once by job, award or cancel | **design only** | — | OP-03, I-RFQ-13, I-AWD-05 (5.1–5.3) |
| Migration downgrades refuse with data | **design only** | — | OP-05 per migration |
| An award waits for a pre-deadline submission still committing | **reasoning** from the lock design | 3.10 | C-13 (5.3) |
| Partial-quotation submit rule (≥ 1 line) and comparison totals | **design only** | — | DB-11 (5.2), U-09, I-AWD-01 (5.3) |
| Idempotency tombstone prevents late duplicates | **design only**, from code reading of `begin()` | 3.8 | OP-06, OP-08 (5.5) |
| Every staff read is audited and fails without its audit row | **design only** | — | I-STF-02, S-14 (5.5) |
| `POST /v1/factories` refuses a late duplicate by `wa_phone`; the capability create does not | **code reading** | 3.8 | OP-08 (5.5) |

No claim about the real schema is verified: the real migrations do not
exist. The scratch probes show that the PostgreSQL techniques work as the
design uses them.

## 4. Reading log and validation

### 4.1 Revision 4

Before editing, all ten documents were read completely from disk at
`3322ce6` (`git status` clean). A `CLAUDE.md` was searched for in this
repository, its history and the other worktrees and does not exist
(section 2.0.4). After the edits every document was read completely again
and contradictions found in that reread were fixed (section 2.0.5, defects
9–11) before the final automated checks.

| Document | Lines at `3322ce6` | Lines after revision 4 | Main revision-4 changes |
|---|---|---|---|
| `phase-5-product-spec.md` | 236 | 256 | staff actor; partial quotations; open visibility; history (FR-AWD-08); reasons; re-sourcing; FR-STF; limitations |
| `phase-5-architecture.md` | 343 | 380 | open visibility; race analysis "what is established"; staff routes (5.5); tombstone; reminder recipients |
| `phase-5-data-model.md` | 395 | 410 | revoke and withdraw reasons; ≥ 1 line rule; `excluded_items`, `rfq_item_count`; M5.5 |
| `phase-5-workflows.md` | 250 | 268 | I5, Q4, Q5; partial award; re-sourcing without reopening; matrix with staff and PD5-53 |
| `phase-5-api-contracts.md` | 257 | 278 | codes (`quotation_empty`, `idempotency_key_expired`, `support_reason_required`; sealed and incomplete removed); E15, E26, E28–E32; E44–E48 |
| `phase-5-security-threat-model.md` | 100 | 110 | TM-05, TM-24 rewritten; TM-29–32; RK-23–25 |
| `phase-5-test-plan.md` | 233 | 241 | U-08, U-09; I-QUO-13, I-AWD-11/12, I-ORD-12, I-STF-01–05; C-13; S-14; OP-08 |
| `phase-5-implementation-plan.md` | 271 | 292 | not implementation-ready; decisions per step; 5.5 staff routes, M5.5, tombstone |
| `phase-5-decisions.md` | 140 | 148 | approved (section 1) vs open (PD5-53–57); sealed experiment; PD5-58, PD5-59; idempotency table |
| `phase-5-design-review.md` | 337 | this file | sections 2.0.1–2.0.5, 3.x updates, 4.1, 5, 6 |

Content checks done by reading (not by script):

- **No sealed behaviour in v1**: no `quotations_sealed`, no sealed check, no `sealed` field; "sealed" appears only as the post-launch experiment, an out-of-scope entry and history.
- **Partial quotations end to end**: rule (FR-QUO-03, PD5-20) → submit trigger (c), INV-11, `quotation_empty` → comparison `not_quoted`, coverage, `like_for_like`, totals over quoted lines (FR-AWD-03/04, API `Comparison`) → award and `excluded_items` (PD5-54) → tests U-09, DB-11, I-QUO-04, I-AWD-01, I-AWD-11, F-04, F-05, B-A. An omitted item is never a zero line anywhere.
- **Re-sourcing without reopening**: R10, FR-ORD-05, the re-sourcing paragraph, `UNIQUE (quotation_id)` and `UNIQUE (award_id)` keep ended awards and orders as history; I-ORD-12.
- **Staff read-only and audited**: FR-STF-01–03, architecture 5.5, E44–E48 (GET only, 405 otherwise), matrix rows, M5.5, TM-05, TM-31, RK-24, I-STF-01–05, S-05, S-14. Staff order cancellation appears nowhere as a capability.
- **Idempotency against real constraints**: decisions section 6 re-checked against code: E02, E11 and the **[P4]** capability create have no permanent uniqueness; E14, E25, E33 and `POST /v1/factories` (`wa_phone` UNIQUE) refuse a late duplicate. Protection after 7 days is claimed only through the approved tombstone (PD5-55) and is not in place until OP-06 and OP-08 pass.
- **Every approved decision** is reflected where it applies (section 2.0.1).

Automated checks (scratch script, not in the repository) on the final text:
59 decisions with no missing number; 48 endpoints, each in exactly one step
(5.1: E01–E11; 5.2: E12–E27, E42; 5.3: E28–E35, E41; 5.4: E36–E40, E43;
5.5: E44–E48); 21 invariants; 52 functional requirements; 50 error codes;
all 44 workflow transitions have a coverage row; every referenced test,
threat, risk and decision ID is defined; E33, E36 and E37 require the owner;
every test ID has exactly one owning step.

**Revision 4.1 (second approval round).** Every changed passage was reread
in full, and the documents were searched for wording that contradicts the
new decisions (member submission, publication, closing, cancellation or
completion; staff viewers refused; withdrawn quotations shown by status only;
tombstone alternatives; BR-nn citations; `CLAUDE.md` as a source): none
remains outside the historical defect tables. The actor of every transition
in the workflows (R1–R11, I1–I5, Q1–Q5, O1–O10) was compared with the API
endpoint actors and the matrix: consistent. Line counts after revision 4.1:
product spec 258, architecture 382, data model 414, workflows 281, API
contracts 277, threat model 112, test plan 241, implementation plan 292,
decisions 160; root `README.md` 270 (one new section). The script, rerun on
the final text: 59 decisions; 48 endpoints, each in exactly one step; 21
invariants; 52 functional requirements; 50 error codes; 44 transitions, all
covered; every referenced ID defined (I-QUO-01–14); the ten binding endpoints
E06, E08, E09, E25, E26, E33, E36, E37, E39, E40 require the owner; every
test ID has one owning step.

False positives, inspected by hand: `unknown`, `not_verified`, `not_listed`
(detail reasons of `factory_not_eligible`); `reason`, `view` (audit metadata
keys) and `staff_support_read` (a quota name) next to status codes;
F-01–F-05 reported as also owned by 5.5 (the script reads "I-NTF-01–05"). A
passing script proves identifier consistency only.

### 4.2 Revision 3 (kept for the record)

| Document | Lines before | Lines after | Dependencies checked | Findings |
|---|---|---|---|---|
| `phase-5-product-spec.md` | 215 | 236 | FR IDs vs. workflows, API, test plan, implementation plan traceability; eligibility vs. workflows I1, A1 | defects 10, 17, 22, 25 |
| `phase-5-architecture.md` | 309 | 343 | lock order vs. workflows; jobs, notifications vs. implementation plan; downloads vs. API | defects 12, 13, 14, 19, 20 |
| `phase-5-data-model.md` | 384 | 395 | INV vs. DB tests; columns vs. API schemas; migrations vs. steps | defects 11, 13, 21 |
| `phase-5-workflows.md` | 236 | 250 | transitions vs. API endpoints, error codes, test plan section 10, permission matrix | defects 1, 8, 11, 18 |
| `phase-5-api-contracts.md` | 242 | 257 | endpoints vs. workflows and steps; codes vs. workflows | defects 6, 8 |
| `phase-5-security-threat-model.md` | 93 | 100 | TM/RK tests vs. test plan | defect 9 |
| `phase-5-test-plan.md` | 211 | 233 | test IDs vs. implementation plan; transition coverage | defects 15, 16 |
| `phase-5-implementation-plan.md` | 233 | 271 | step ownership; decision timing vs. register | defects 13, 14 |
| `phase-5-decisions.md` | 120 | 140 | founder rows vs. every document's defaults | defects 7, 23, 24 |
| `phase-5-design-review.md` | 236 | this file (count in the session report) | evidence claims vs. probes | defect 21 |

Automated checks (a scratch script, not part of the repository), run after
the final edits: 52 decisions with no missing number; 43 endpoints, each in
exactly one step section (5.1: E01–E11; 5.2: E12–E27, E42; 5.3: E28–E35,
E41; 5.4: E36–E40, E43); 21 invariants; 48 functional requirements; 49 error
codes; all 44 workflow transitions have a coverage row; every referenced
test, threat, risk and decision ID is defined; E33, E36 and E37 require the
owner; every test ID has exactly one owning step. False positives, inspected
by hand: `unknown`, `not_verified`, `not_listed` (detail reasons of
`factory_not_eligible`, not codes); `submitted_at` (a column named next to a
status in C-03); F-01–F-05 reported as also owned by 5.5, because the
script matches "F-01–05" inside "I-NTF-01–05" (each F-nn has one owner).
A passing script proves only identifier consistency; semantic consistency
was checked by the full reads.

## 5. Remaining technical risks

- All database evidence comes from scratch schemas on 16.16; the real migrations are proved only when built (3.13). A PostgreSQL major upgrade must re-run DB-03, DB-19 and DB-21.
- The deadline race (submission versus close and award) is analysed and probed in a scratch schema, not established: it holds only when C-03, C-11, C-13 and DB-21 pass on the real code.
- Idempotency: until the approved tombstone (PD5-55) is built, a retry after 7 days re-executes E02, E11 and the **[P4]** capability create (duplicate draft or capability); the tombstone needs a change to `core/idempotency.py`, which also changes existing endpoints.
- Staff support access is detectable misuse, not prevented misuse; its value depends on someone reviewing `staff.sourcing_*` audit events (runbook, Step 5.5).
- Accepted by the founder: former and post-award members are not checked (TM-15); open bidding allows price shopping (TM-24).
- Tax treatment is unvalidated (PD5-42); only VAT is modelled; the accountant review is a release condition.
- Rate limits are starting values, not measurements.
- B-D waits for a real deadline (about 90 s per browser); acceptable at the final gate only.
- Phase 4 is unmerged and its CI is not green; every **[P4]** reference must be re-checked at G0.
- The external business-rule document is unavailable; Phase 5 relies only on the PD5 register and the workflows (section 2.0.4).
- Owner-only binding actions (PD5-53) may slow organizations with one owner; the frontend explains the "owner only" refusal.

## 6. Verdict

Revisions 4 and 4.1 apply every founder decision approved on 2026-12-09
(sections 2.0.1 and 2.0.6); no founder decision is open. Phase 5 is still
**not implementation-ready**:

1. Gate G0 does not hold: PR #16 is a draft, not merged, and its browser CI job fails with two Firefox "Page crashed" failures at `a178c83`.
2. This plan is not approved.

Phase 4 and Phase 5 are not production-ready.
