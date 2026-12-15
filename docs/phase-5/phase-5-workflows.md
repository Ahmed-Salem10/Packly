# Phase 5: RFQ, quotations, award and orders — workflows and state machines (Phase 5A, revision 4)

Planning only. **This document is authoritative for Phase 5 permissions and
state transitions**; business decisions are in `phase-5-decisions.md`. Written
to the founder decisions approved on 2026-12-09 (PD5-13 and PD5-53 roles,
PD5-21 open quotations, PD5-22 award after close, PD5-20 and PD5-54 partial
quotations, PD5-41 and PD5-57 history and re-sourcing, PD5-29 reasons and
cancellation rights, PD5-30/50 completion, PD5-39 re-sourcing, PD5-14 and
PD5-56 staff read-only); none is open. Eligibility terms
(verified, listed, invitation eligibility, award eligibility) are defined in
`phase-5-product-spec.md` section 3.

Actors: **BO** buyer owner, **BM** buyer member, **BV** buyer viewer, **FO**
factory owner, **FM** factory member, **FV** factory viewer, **SYS** scheduler
or worker. "B≥M" means buyer member or owner; "F≥M" likewise.

Rules for every transition:

1. One transaction with the locks of `phase-5-architecture.md` section 4, taken in the global lock order; `IdemContext.begin()` first for keyed actions (PD5-48).
2. After the locks, the **database clock** is read in a separate statement (`SELECT clock_timestamp()`), and every deadline or "today in Cairo" check uses that value (PD5-43).
3. If the RFQ is stored `published` and its deadline has passed, the deadline close (R7) is recorded first in the same transaction (PD5-44); the action then sees `closed`.
4. Writes that take a `version` refuse `409 version_mismatch` when it differs.
5. The audit event, order event (orders) and notifications are written in the same transaction; a refused transition writes nothing.

A caller outside the organization always gets **404**, as `OrgAccess` does;
a member below the required role gets **403** (`owner_required` or
`forbidden`). Refusal codes: `phase-5-api-contracts.md` section 1.5.

## 1. Overview

```
RFQ:        draft ─publish─▶ published ─close (BO) / deadline (SYS or first writer)──▶ closed ─award (BO)─▶ awarded
              │                 │                                                       │   ▲              │
              └─delete          └─cancel (BO)──▶ cancelled ◀─cancel (BO)────────────────┘   └─award ended──┘
                                                                                     (order declined or cancelled
                                                                                      before completion, R10)
Invitation: pending ─accept / decline (F≥M)─▶ accepted / declined ;  pending or accepted ─revoke (B≥M)─▶ revoked
Quotation:  draft ─submit─▶ submitted ─withdraw─▶ withdrawn ─submit─▶ submitted        (FO; all while published)
Revision:   draft ─submit─▶ submitted ─(next submit)─▶ superseded
Award:      active ─▶ declined (order declined) | withdrawn (buyer cancels before confirmation) | cancelled (order cancelled after confirmation)
Order:      pending_confirmation ─confirm (FO)─▶ confirmed ─start (F≥M)─▶ in_progress
                 │  │                              │   └──────complete (BO)────┐      │ complete (BO)
                 │  └─decline (FO)─▶ declined      └─cancel (BO, FO)─▶ cancelled ◀─cancel (BO, FO)
                 └─cancel (BO)─▶ cancelled                                    completed (terminal)
            confirmed or in_progress ─request completion (F≥M, once, no status change)─▶ same state (O10)
```

## 2. RFQ

| # | From → to | Actor | Preconditions | Effects | Refusals |
|---|---|---|---|---|---|
| R1 | (none) → draft | B≥M | buyer organization | rfq and children; audit `rfq.created` | 403 viewer; 422 validation |
| R2 | draft → draft (edit) | B≥M | status `draft`; version | full replacement; version + 1 | 409 `rfq_not_editable`, `version_mismatch` |
| R3 | draft → (deleted) | B≥M | status `draft`; version | row and children removed (files stay); no audit (as draft edits) | 409 `rfq_not_editable`, `version_mismatch` |
| R4 | draft → published | BO | FR-RFQ-07 (deadline 1 h–60 days after the database clock); attachments scanned when required; version | `published_at/by`; audit `rfq.published` | 409 `rfq_incomplete` (details: fields), `deadline_invalid`, `file_not_scanned`, `version_mismatch`; 403 `owner_required` |
| R5 | published → published (extend) | B≥M | stored `published` and clock < deadline; new deadline > current and ≤ clock + 60 days; version | `quote_deadline`; audit; notify pending and accepted invitees (`rfq.deadline_extended`) | 409 `deadline_invalid`, `rfq_not_published` |
| R6 | published → closed (early) | BO | stored `published` and clock < deadline; version | `closed_at` = clock, `closed_by`, `close_reason = manual`; audit `rfq.closed`; notify pending and accepted invitees (`rfq.closed`) | 409 `rfq_not_published` (also when the deadline has passed: that close is R7); 403 `owner_required` |
| R7 | published → closed (deadline) | SYS, or the first writer (PD5-44) | stored `published` and clock ≥ deadline, re-checked under the RFQ's exclusive lock | `closed_at = quote_deadline`, `closed_by` NULL, `close_reason = deadline`; audit `rfq.closed` (actor system); notify pending and accepted invitees | none: if already closed, nothing happens |
| R8 | closed → awarded | BO | section 5 (A1) | award, order | section 5 |
| R9 | published or closed → cancelled | BO | no active award (so never from `awarded`); reason (note for `other`); version; R7 first if due | `cancelled_*`; audit `rfq.cancelled`; notify pending and accepted invitees and every factory with a submitted or withdrawn quotation (`rfq.cancelled`) | 409 `rfq_not_cancellable`; 422 `reason_required`; 403 `owner_required` |
| R10 | awarded → closed | SYS via the order hook | the active award ended (O3, O4, O7, O8; PD5-39, PD5-57 a) | pointer cleared first, then the award's status set; `awarded_at` kept until the next award; audit `rfq.closed` reason `award_ended`; no notification to other factories; the RFQ is **not reopened**: no invitation, submission, revision or withdrawal is possible afterwards | — |
| R11 | any → new draft (duplicate) | B≥M | source RFQ of the caller's organization | new draft with copied header, items, finishes, attributes, attachment references; audit `rfq.created` | 403 viewer; 404 |

`close_reason` keeps the value of the first close (`manual` or `deadline`);
R10's reason `award_ended` exists only in the audit event. After R10 the RFQ
can be awarded again (A1, PD5-39) or cancelled (R9).

**Quotation visibility to the buyer (PD5-21, PD5-41, PD5-57 b):** no sealed
period. From the moment a revision is submitted, the buyer reads it (as the
current revision) and, later, as a superseded revision with its contents;
drafts never; a withdrawn quotation keeps its previously submitted
revisions visible, marked withdrawn, outside the comparison and the award. The
visibility does not depend on the RFQ state after publication (published,
closed, awarded, cancelled). Factories see only their own data.

**Invalid (always refused):** any change to a published RFQ other than R5
(trigger-backed, INV-03); `published → draft`; cancelling a draft (delete it);
anything from `cancelled`; `awarded → cancelled` (end the order first);
shortening a deadline; reopening a closed RFQ; any action on another
organization's RFQ (404).

## 3. Invitation

| # | From → to | Actor | Preconditions | Effects | Refusals |
|---|---|---|---|---|---|
| I1 | (none) → pending | B≥M | RFQ effectively `published`; each factory meets invitation eligibility (verified, listed, with a profile, no shared current member with the buyer (PD5-35), no pending or accepted invitation); ≤ 20 per request, ≤ 30 active per RFQ | invitations; audit `rfq.invitation_created` each; notify each factory (`rfq.invited`) | 409 `rfq_not_published`, `factory_not_eligible` (details: IDs with reason `unknown`, `not_verified`, `not_listed`), `conflict_of_interest` (details: IDs), `invitation_exists`, `invitation_limit` |
| I2 | pending → pending (viewed) | FV, FM, FO | first open | `viewed_at` set once (guarded update, no version change, no audit) | — |
| I3 | pending → accepted | F≥M | RFQ effectively `published`; version | `responded_at/by`; audit; notify buyer (`rfq.invitation_accepted`) | 409 `rfq_not_published`, `invitation_not_pending`, `version_mismatch`; 403 viewer |
| I4 | pending → declined | F≥M | as I3; reason (note for `other`) | as I3 with reason; notify `rfq.invitation_declined` | as I3; 422 `reason_required` |
| I5 | pending or accepted → revoked | B≥M | RFQ effectively `published`; no submitted or withdrawn quotation (PD5-33); **reason** (note for `other`, PD5-29, PD5-59); version | `revoked_at/by`, `revoke_reason`, `revoke_note`; a quotation draft, if any, is deleted; audit (`reason`); notify factory (`rfq.invitation_revoked`, without the reason) | 409 `invitation_has_quotation`, `invitation_not_active`, `rfq_not_published`; 422 `reason_required` |

Derived **expired**: status `pending` and the RFQ not effectively published.
Re-inviting after `declined` or `revoked` creates a new invitation (the
partial unique index allows it). Unlisting or losing verification later does
not change existing invitations.

**Invalid:** responding after the deadline or close; declining an accepted
invitation (the factory simply does not submit, PD5-04); any response by a
viewer; any action on another factory's invitation (404); revoking after a
submission; inviting a buyer or staff organization (`factory_not_eligible`,
backed by the typed foreign key).

## 4. Quotation and revisions

| # | From → to | Actor | Preconditions | Effects | Refusals |
|---|---|---|---|---|---|
| Q1 | (none) → draft thread + draft revision | F≥M | invitation `accepted`; RFQ effectively `published` | quotation (`draft`), revision 1 (`draft`) | 409 `invitation_not_accepted`, `rfq_not_published` |
| Q2 | draft revision saved | F≥M | as Q1; quotation version | replace revision fields, lines, charges, attachments; server totals; version + 1 | 409 `version_mismatch`; 422 `moq_exceeds_quantity`, `currency_mismatch`, `unknown_item`, `deviation_required`, `vat_rate_invalid`, `charge_not_applicable`, `amount_too_large`, `file_purpose` |
| Q3 | draft revision discarded | F≥M | a draft exists; version | draft deleted; a thread with no submitted revision is deleted too | 409 `version_mismatch` |
| Q4 | draft → submitted (first) / submitted or withdrawn → submitted (new revision) | FO | invitation `accepted`; RFQ stored `published` **and** clock < deadline (read after the locks); draft has **at least one line**, at most one per RFQ item (partial quotations, PD5-20); deviations consistent; `valid_until` rule (PD5-51); attachments scanned when required; version | previous submitted revision → `superseded`; draft → `submitted` with `revision_no` = previous + 1 and `submitted_at` = database clock (set by the trigger); thread `submitted`, pointer updated; audit `quotation.submitted`; notify buyer (`rfq.quotation_submitted` first time, `rfq.quotation_revised` after) with no prices | 409 `deadline_passed`, `rfq_not_published`, `invitation_not_accepted`, `quotation_no_draft`, `quotation_empty`, `validity_invalid`, `file_not_scanned`, `version_mismatch`; 422 `deviation_required`; 403 `owner_required` |
| Q5 | submitted → withdrawn | FO | RFQ stored `published` and clock < deadline; **reason** (note for `other`, PD5-29, PD5-59); version | thread `withdrawn` with `withdraw_reason`, `withdraw_note` (pointer kept for history); audit (`reason`); notify buyer (`rfq.quotation_withdrawn`); the quotation leaves the comparison and award eligibility, and its submitted revisions stay visible to the buyer marked withdrawn (PD5-57 b) | 409 `rfq_not_published`, `deadline_passed`, `quotation_not_submitted`; 422 `reason_required`; 403 `owner_required` |

Rules: a revision draft may be started from the current submitted revision
("revise", copying its values) whenever Q1's preconditions hold and no draft
exists (else 409 `quotation_draft_exists`); members prepare drafts, only the
owner submits (PD5-53). Revisions are
numbered without gaps among submitted ones. After the RFQ leaves `published`
every revision is final. **Expired** is derived: `valid_until` < today in
Cairo. The buyer never sees drafts; it sees the current revision of each
submitted quotation and every superseded revision with its contents, labelled
as history (PD5-21, PD5-41); for a withdrawn quotation it sees every
previously submitted revision, labelled withdrawn, never as an active offer
(PD5-57 b). An RFQ item without a line is "not quoted" (never zero).

**Invalid:** editing a submitted or superseded revision (trigger, INV-08);
submitting at or after the deadline even if the close is not yet recorded
(trigger, INV-21); submitting for a revoked or declined invitation;
withdrawing after close; a factory reading or writing another factory's
quotation (404).

## 5. Award

**A1: award** (BO). Input: `quotation_id`, `revision_id`, RFQ `version`,
optional note, `Idempotency-Key`.

Order of work: access dependency → `IdemContext.begin()` → read (unlocked)
the quotation's factory → lock buyer and factory organization rows `FOR
SHARE` (sorted by ID) → lock the RFQ `FOR UPDATE` → lock the invitation `FOR
SHARE` → lock the quotation `FOR UPDATE` → read the database clock → R7 if
due → preconditions, in this order:

1. RFQ belongs to the caller's organization (else 404); the caller is the owner (else 403 `owner_required`).
2. RFQ status `closed` (else 409 `rfq_not_closed` when published and not due, `award_exists` when awarded, `rfq_not_awardable` when cancelled).
3. RFQ `version` matches, taking into account a version increase caused by step R7 in this same transaction, which is not a client conflict (else 409 `version_mismatch`).
4. The quotation belongs to this RFQ (else 404) and its status is `submitted` (else 409 `quotation_not_submitted`).
5. `revision_id` is the current revision (else 409 `revision_superseded`, details: the current revision ID) — the stale-award guard.
6. The revision's `valid_until` ≥ today in Cairo from the database clock (else 409 `quotation_expired`). Validity is also checked at submission (the PD5-51 range); here only expiry is checked; an order never expires (PD5-51, PD5-58).
7. The invitation is `accepted` (else 409 `invitation_not_accepted`).
8. The factory organization is verified (else 409 `factory_not_verified`).
9. No current member is shared by the two organizations (else 409 `conflict_of_interest`).
10. The quotation was never awarded (else 409 `quotation_already_awarded`; backed by `UNIQUE (quotation_id)`).

Preconditions 4–10 are award eligibility (product spec section 3). A
partial quotation is eligible; the order covers only its quoted items and
records the others as excluded (PD5-54). Listing
(PD5-40) is **not** required at award: unlisting stops new invitations only.
A member who joins either organization after the award does not affect it.

Effects, in this write order: award (`active`); RFQ `status = awarded`,
`active_award_id`, `awarded_at`; order with snapshot, items (the quoted
lines), excluded RFQ items, charges, documents and event 1 (`null → pending_confirmation`); audit `award.created`;
notification `rfq.awarded` to the factory; idempotency row completed (commit).
Not sent yet: `rfq.not_selected` (at confirmation, O2).

Concurrency: two awards serialise on the RFQ lock; the second sees `awarded`
and gets 409 `award_exists`; the partial unique index is the backstop. A
replay with the same key returns the stored response (`Idempotent-Replayed:
true`); a retry with a new key after success gets 409 `award_exists`.

## 6. Order

Locks for every order transition O2–O8: RFQ (`FOR UPDATE`) → award (`FOR
UPDATE`) → order (`FOR UPDATE`); IDs are read from the order row first, then
everything is re-read under the locks. O10 changes no RFQ or award and locks
only the order (a suffix of the global order, so it cannot deadlock with
them; a concurrent end is caught by the version and state checks).

| # | From → to | Actor | Preconditions | Effects | Refusals |
|---|---|---|---|---|---|
| O1 | (none) → pending_confirmation | award (A1) | — | order, snapshot, event 1 | — |
| O2 | pending_confirmation → confirmed | FO | version | `confirmed_at`; event; audit `order.confirmed`; notify buyer (`order.confirmed`); notify every other factory with a submitted quotation whose invitation has no `not_selected_at` yet (`rfq.not_selected`), setting `not_selected_at` (PD5-52) | 409 `order_state`, `version_mismatch`; 403 `owner_required` |
| O3 | pending_confirmation → declined | FO | reason (note for `other`); version | `ended_*`; event; audit `order.declined`; hook: award `declined`, R10; notify buyer (`order.declined`) | 409 `order_state`; 422 `reason_required`; 403 |
| O4 | pending_confirmation → cancelled | BO | reason (note for `other`); version | `ended_*`, `ended_from = pending_confirmation`; event; audit `order.cancelled`; hook: award `withdrawn`, R10; notify factory (`order.cancelled`) | as O3 |
| O5 | confirmed → in_progress | F≥M | version | `started_at`; event; audit `order.started`; notify buyer (`order.started`) | 409 `order_state`; 403 viewer |
| O6 | confirmed or in_progress → completed | BO | version | `completed_at`; event; audit `order.completed`; notify factory (`order.completed`) | 409 `order_state`; 403 `owner_required` |
| O7 | confirmed → cancelled | BO, FO | reason **and** note; version | `ended_*`, `ended_from = confirmed`; event; audit; hook: award `cancelled`, R10; notify the other party | 409 `order_state`; 422 `reason_required`; 403 |
| O8 | in_progress → cancelled | BO, FO | reason **and** note; version | as O7 with `ended_from = in_progress` | as O7 |
| O9 | completed, cancelled, declined → anything | — | — | — | 409 `order_state` |
| O10 | confirmed or in_progress → same state (completion requested) | F≥M | `completion_requested_at` is null; optional note (≤ 1000); version | `completion_requested_at/by`; event (kind `completion_requested`, `from_status = to_status`); audit `order.completion_requested`; notify buyer (`order.completion_requested`) | 409 `order_state`, `completion_already_requested`, `version_mismatch`; 403 viewer |

Re-sourcing after O3, O4, O7 or O8 (PD5-39, PD5-57 a): the RFQ is
`closed` and is **not reopened** (no new invitations or submissions); the
ended award and the ended order stay unchanged as history; a new A1 may award
**another factory's existing** quotation that passes every check again
(current, valid today, never awarded — so never the ended award's quotation,
`UNIQUE (quotation_id)` — verified, no conflict of interest). Each award has
its own order (`UNIQUE (award_id)`); the RFQ points only to the active one. Factories previously told "not selected" are told "awarded" if
they win the new award; the others are not notified again (PD5-52). A
quotation whose validity has passed cannot be re-awarded; the buyer may then
cancel the RFQ and duplicate it.

**Invalid:** any order transition by a viewer; confirm, decline, cancel or complete by a
member; a buyer confirming, declining or starting; a factory completing;
cancelling a completed order; requesting completion twice, before
confirmation or after an end; any change of agreed values (trigger, INV-15);
any action by a third organization (404).

**Confirm vs. cancel race** (C-07): both lock the RFQ, then the award, then the
order, and check the version; the first commits, the second gets 409
`version_mismatch` or `order_state`.

**No confirmation deadline** in Phase 5: a pending order stays pending until
the factory answers or the buyer cancels (O4).

**No dispute or mutual-consent workflow** (PD5-29): a cancellation after
confirmation is unilateral; Packly records the event, reason and note and
notifies the other party, nothing more.

## 7. Permission matrix (PD5-13, PD5-29, PD5-53, PD5-56; all approved)

| Action | BO | BM | BV | FO | FM | FV | Other org | Staff |
|---|---|---|---|---|---|---|---|---|
| Read own RFQs, invitations, quotations (current and history), comparison | R | R | R | — | — | — | 404 | 404 |
| Create, edit, delete, duplicate RFQ drafts | W | W | 403 | — | — | — | 404 | 404 |
| Extend an RFQ deadline | W | W | 403 | — | — | — | 404 | 404 |
| Publish, close early, cancel an RFQ | W | 403 | 403 | — | — | — | 404 | 404 |
| Factory directory; invite; revoke | W | W | 403 | — | — | — | — | 404 |
| Award | W | 403 | 403 | — | — | — | 404 | 404 |
| List or unlist the factory (PD5-40) | — | — | — | W | 403 | 403 | 404 | 404 |
| Read invitations and RFQs as a factory | — | — | — | R | R | R | 404 | 404 |
| Accept, decline an invitation | — | — | — | W | W | 403 | 404 | 404 |
| Quotation draft (save, start from current, discard) | — | — | — | W | W | 403 | 404 | 404 |
| Submit, revise (resubmit), withdraw a quotation | — | — | — | W | 403 | 403 | 404 | 404 |
| Read orders | R | R | R | R | R | R | 404 | 404 |
| Confirm, decline an order | — | — | — | W | 403 | 403 | 404 | 404 |
| Start an order (in progress) | — | — | — | W | W | 403 | 404 | 404 |
| Request completion (O10) | — | — | — | W | W | 403 | 404 | 404 |
| Complete an order | W | 403 | 403 | — | — | — | 404 | 404 |
| Cancel an order (O4 buyer; O7/O8 both) | W | 403 | 403 | W (O7, O8) | 403 | 403 | 404 | 404 |
| Staff support reads (E44–E48), audited | — | — | — | — | — | — | — | R (staff owner, member and viewer, PD5-56) |
| Any staff write (award, quotation, invitation, RFQ, order, listing) | — | — | — | — | — | — | — | none: no such route exists (PD5-14) |

"—" means the route does not exist for that organization type (404 from the
typed access dependency). Staff get 404 on every organization route because
`OrgAccess` admits only members of the organization in the path; their only
access is the audited, read-only staff routes (PD5-14, PD5-56).

Owner-only (PD5-13, PD5-29, PD5-53): publish, close early and cancel an RFQ;
submit, revise and withdraw a quotation; award; confirm, decline, complete
and cancel an order; listing. Members prepare: RFQ drafts, deadline
extension, directory, invite and revoke; invitation responses and quotation
drafts; start an order and request completion. Viewers read only. The
frontend shows owner-only actions to members disabled with an "owner only"
hint and never to viewers (product spec section 7).

## 8. Atomic outcomes per transition

| Transition | Audit action | Order event | Notification kinds (in the same transaction) |
|---|---|---|---|
| R1, R11 | `rfq.created` | — | — |
| R2, R3, Q2, Q3, I2 | none (drafts and view marks) | — | — |
| R4 | `rfq.published` | — | — |
| R5 | `rfq.deadline_extended` | — | `rfq.deadline_extended` |
| R6, R7 | `rfq.closed` (`manual` / `deadline`) | — | `rfq.closed` |
| R9 | `rfq.cancelled` | — | `rfq.cancelled` |
| R10 | `rfq.closed` (`award_ended`) | — | — (the order transition notifies) |
| I1 | `rfq.invitation_created` (each) | — | `rfq.invited` |
| I3, I4 | `rfq.invitation_accepted` / `rfq.invitation_declined` | — | same names |
| I5 | `rfq.invitation_revoked` | — | `rfq.invitation_revoked` |
| Q4 | `quotation.submitted` | — | `rfq.quotation_submitted` / `rfq.quotation_revised` |
| Q5 | `quotation.withdrawn` | — | `rfq.quotation_withdrawn` |
| A1 (O1) | `award.created` | event 1 | `rfq.awarded` |
| O2 | `order.confirmed` | yes | `order.confirmed`, `rfq.not_selected` |
| O3 | `order.declined` | yes | `order.declined` |
| O4, O7, O8 | `order.cancelled` | yes | `order.cancelled` |
| O5 | `order.started` | yes | `order.started` |
| O6 | `order.completed` | yes | `order.completed` |
| O10 | `order.completion_requested` | yes (kind `completion_requested`) | `order.completion_requested` |
| Directory listing change | `factory.rfq_listing_changed` | — | — |
| Cross-organization downloads | `rfq.attachment_viewed`, `quotation.attachment_viewed`, `order.document_viewed` | — | — |
| Staff support reads and downloads (E44–E48) | `staff.sourcing_viewed` / `staff.sourcing_file_downloaded` (`view`, `reason`) | — | — |
