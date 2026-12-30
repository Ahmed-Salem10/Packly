# Phase 5: RFQ, quotations, award and orders — decision register (Phase 5A, revision 4)

Status: **planning only, not started.** Base: `main` at `4569ae2`; Phase 4
(PR #16, `feat/phase-4-factory-self-service`, inspected at `a178c83`) is
**not merged** and is a hard prerequisite (PD5-38): implementation starts
only after PR #16 is merged **and its CI is green**. Merging PR #16 does not
make Phase 4 production-ready (P1–P8 and the scanner benchmark remain open).

How to read this register:

- **Authority.** This register is the authoritative source for Phase 5 business decisions; `phase-5-workflows.md` holds the detailed Phase 5 permissions and state transitions. The other documents follow both (sources of truth: root `README.md`).
- **Approved founder decisions**: section 1 (first round) and section 2 (second round), both approved by the founder on **2026-12-09**. No founder decision is open.
- **Technical decisions** (section 4) have one defensible answer and are applied throughout.
- **Settled defaults** (section 5) restate the assignment's defaults D1–D24 as refined here.
- Earlier founder instructions cited rule IDs (BR-nn) from an external business-rule document that is **not available in this repository**. It is not a source for this plan: every rule it was cited for is recorded here under its PD5 ID (design review section 2.0.4).

## 1. Approved founder decisions (2026-12-09)

| ID | Question | Approved decision | Business consequences | Technical consequences | Step |
|---|---|---|---|---|---|
| PD5-13 | Which role may perform each commercial action? | **Owner-only:** award; order confirmation; order rejection (decline). Members prepare and compare, but make no binding decisions; viewers read only. The binding member actions are settled by PD5-53 and order cancellation by PD5-29 (both second round). Matrix: `phase-5-workflows.md` section 7 | members work daily; only the owner commits the company | role column of the matrix and API actors | each step for its actions |
| PD5-02, PD5-40 | Which factories appear in the directory, and who may search it? | **Changed by the founder 2026-12-30:** every factory with a profile appears from the start, verified or not and marked as such; its owner can hide it; only a verified one can be invited. Originally: Directory visibility is **opt-in**: only **verified** factories whose owner explicitly opted in appear; default unlisted; audited. Buyer members and owners search it (not viewers), rate-limited. Unlisting or losing verification blocks new invitations only | the directory starts empty until factories opt in | `factories.rfq_listing` default `false`; E42 | 5.2 |
| PD5-21 | Are quotations sealed until close? | **No sealed bidding in v1**: the buyer sees each submitted quotation as soon as it is submitted. Factories **never** see other factories' quotations, invitations, number or identity. Sealed bidding is a possible **post-launch product experiment**, not a v1 feature (section 3) | buyers can compare as offers arrive; the price-shopping and insider risks of open bidding are accepted (threat model TM-24, TM-15) | no sealed check, no `quotations_sealed` code; comparison available while published | 5.2 (buyer tracking), 5.3 (reads) |
| PD5-22 | When may the buyer award? | **Only after the RFQ is closed**: at its deadline, or earlier by the explicit close action; an award on an RFQ whose deadline has passed records the close first (PD5-44) | no award can cut a round short without a visible close | A1 precondition 2; concurrency: architecture section 4.3, design review section 3.10 (established only when C-03, C-11, C-13 and DB-21 pass) | 5.3 |
| PD5-20 | Must a quotation cover every item? | **Partial quotations are allowed**: a revision quotes at least one RFQ item; an omitted item has **no line**, is shown as "not quoted", and is **never** treated as a zero price or added to any total. A quoted line may still deviate (`deviates` + note, required for a different quantity or unit). Comparison rules: product spec FR-AWD-03/04. What an award of a partial quotation covers: PD5-54 | factories that make only some items can still quote | submit trigger requires ≥ 1 line; `quotation_empty`; comparison coverage fields; order `excluded_items` | 5.2, 5.3 |
| PD5-41 | What does the buyer see of withdrawn and superseded revisions? | **Withdrawn** quotations **disappear from the comparison** and cannot be awarded; their previously submitted revisions stay visible as history, marked withdrawn (PD5-57 b). **Superseded** revisions stay visible to the buyer **with their contents** as negotiation history, always labelled "superseded — not the current offer"; the comparison and the award use only the **current** revision of a submitted quotation | the buyer sees how offers moved; an outdated or withdrawn offer cannot be mistaken for an active one | E29, E30, E32 serve superseded revisions and a withdrawn quotation's revisions (`offer_state`); comparison and award exclude withdrawn | 5.3 |
| PD5-42 | How are VAT and prices stated? | VAT is **stored separately** from prices: prices and charges exclude VAT; each revision carries the factory's declared VAT treatment (`vat_added` with a rate > 0, or `no_vat`, rate 0) and a separate VAT amount. The interface makes **no tax-compliance or tax-status claim**: the treatment is labelled "as stated by the factory"; no rate or treatment is prefilled or implied as verified. **Review by an Egyptian accountant before production** is required | buyers see the declared VAT and both totals; Packly makes no tax claim | data model section 3; labels in product spec section 7 | 5.2, 5.3 |
| PD5-51 | How long must a quotation stay valid? | `valid_until` (an inclusive **Cairo** calendar date) must be **on or after the Cairo date of the RFQ's deadline**, and at most 180 days after the submission's Cairo date; expired = before today in Cairo; checked at submission and at award (handling of a later deadline extension: PD5-58) | offers stay valid at least until the round ends | submit and award checks; `validity_invalid`, `quotation_expired` | 5.2 |
| PD5-29 | Who may cancel, and is a reason required? | **A reason code is mandatory on every cancellation path** (first round): RFQ cancellation (R9), invitation revocation (I5), quotation withdrawal (Q5), order decline (O3) and order cancellation (O4, O7, O8); `other` also requires a note. **Order cancellation rights** (second round): **owner-only**; while pending confirmation the buyer owner may cancel and the factory owner uses decline; after confirmation either party's owner may cancel, with a mandatory reason **and** note; a completed order cannot be cancelled. Packly records the event and offers no dispute resolution or mutual-consent workflow in Phase 5. Deleting a private draft (RFQ draft, quotation draft) is not a cancellation and needs no reason | every ended commitment and withdrawn offer has a recorded cause; a party can still walk away after confirmation, visibly | reason columns and CHECKs (data model); `reason_required`; E40 actors | 5.1 (RFQ), 5.2 (revoke, withdraw), 5.4 (orders) |
| PD5-39 | Can the buyer re-source after an order is cancelled? | **Yes, without reopening the RFQ:** when an order is cancelled, its award ends and the RFQ returns to `closed` (no new invitations or submissions); the buyer may award **another eligible factory's existing quotation** (award eligibility again). The ended award and the cancelled order stay unchanged as history. Re-sourcing also applies after a factory **decline** (PD5-57 a) | a failed order does not force a new round | R10; `rfq_awards` history; `UNIQUE (quotation_id)` keeps the cancelled factory's quotation from being re-awarded | 5.4 |
| PD5-30, PD5-50 | Who completes an order? | The **buyer owner** (PD5-53) confirms delivery by completing the order from `confirmed` or `in_progress`. The factory may submit **exactly one completion request**, which **does not change the order state**, adds an order event and an audit event, and notifies the buyer. **No automatic completion** | the buyer's confirmation is the record; the factory has one visible, timestamped signal | E43, O10, `completion_requested_at` | 5.4 |
| PD5-35 | When is a conflict of interest refused? | When the buyer and factory organizations share at least one **current** member, at **invitation** and at **award** (including re-awards), under both organizations' share locks. Former members (memberships are hard-deleted) and members who join after an award are **not** checked: an **accepted residual risk** (TM-15) | prevents the obvious self-dealing case | `conflict_of_interest` | 5.2, 5.3 |
| PD5-14 | What may staff do with commercial data? | **Read-only support access**: staff may read RFQs, invitations, submitted and superseded quotation revisions, orders and their attachments for support; **every** such read is audited; staff can **never** award, quote, cancel or perform any commercial or other write. **Staff order cancellation is excluded.** Scope, routes and audit: architecture section 5.5; details: PD5-56 | support can see what the customer sees; every look is accountable | staff routes E44–E48 (Step 5.5), audit actions `staff.sourcing_*` | 5.5 |
| PD5-34 | Send a deadline reminder? | **Yes:** one reminder when the deadline is 24 hours or less away, to invited factories (pending or accepted invitation) that have no submitted quotation; deduplicated per invitation and deadline value, so a changed deadline may trigger one new reminder | fewer missed deadlines | `sourcing.deadline_reminders` | 5.5 |
| PD5-31 | Delete old idempotency data? | **Seven-day retention** of idempotency response data for every keyed endpoint. What still prevents duplicates afterwards is analysed per endpoint in section 6; late retries are kept from re-executing by the approved tombstone (PD5-55). This **changes existing behaviour** of `POST /v1/factories` and the Phase 4 capability create | replay bodies with commercial data are not kept forever | cleanup job (Step 5.5); section 6 | 5.5 |

## 2. Founder decisions approved in the second round (2026-12-09)

| ID | Question | Approved decision | Business consequences | Technical consequences | Step |
|---|---|---|---|---|---|
| PD5-53 | Which member actions are binding and therefore owner-only? | **Owner-only:** factory quotation **submission**, **revision** (resubmission) and **withdrawal**; buyer **order completion**; buyer RFQ **publication**, **early close** and **cancellation**. **Member allowed:** factory order **start**, factory **completion request**, **invitation creation and revocation**. Viewers stay read-only. **Member allowed** (confirmed by the founder for the actions the first list did not name): create, edit, delete and duplicate RFQ drafts; extend an RFQ deadline (existing constraints apply); search the factory directory; accept or decline an invitation; save quotation drafts; start a new revision from the current one; discard an unsubmitted quotation draft | members prepare everything; the owner commits every offer, RFQ and completion; an organization whose owners are unavailable cannot submit, publish or complete (it can add owners through member management) | actors of E06, E08, E09, E25, E26, E39 become `owner` (403 `owner_required`); permission matrix; S-04, U-05, I-RFQ-12, I-QUO-14, I-ORD-08; members see these actions disabled with an "owner only" hint, viewers do not see them | 5.1, 5.2, 5.4 |
| PD5-54 | What happens to RFQ items a winning partial quotation does not cover? | Award **only the quoted items**. All unquoted RFQ items are recorded as **immutable excluded items** in the order snapshot (`orders.excluded_items`, part of `snapshot_sha256`). The award confirmation lists the excluded items explicitly. **No split awards** in Phase 5; the RFQ becomes `awarded` and the excluded items are not sourced in it (the buyer may duplicate the RFQ for them) | the buyer buys what was offered and sees, before confirming, what it does not get | `excluded_items`, `rfq_item_count`; award dialog; I-AWD-11, DB-15, U-07 | 5.3 |
| PD5-55 | What happens to idempotency data after the seven-day retention? | **Permanent minimal tombstones:** after 7 days the response body is purged; the row keeps only what prevents re-execution and detects a mismatched request (`id`, `scope` = user ID, `key`, `request_hash`, `status_code`, `created_at`, `updated_at`, `response_purged_at`). A late retry with the same key and body returns 409 `idempotency_key_expired` and **never executes again**; the same key with another body still returns 422 `idempotency_key_reuse`. Privacy and retention rationale: section 6 | no late duplicate drafts or capabilities; commercial response data is not kept beyond 7 days | M5.5 column; cleanup job; `core/idempotency.py` change; OP-06, OP-08 | 5.5 |
| PD5-56 | Which staff may use the support reads, and how? | **Staff owner, member and viewer** may perform the defined audited read-only support operations (E44–E48). A support reason is **required on every request**. Drafts are hidden. No commercial or other write. **Every** read is audited, and an audit failure **fails closed** (the read returns nothing). Customers are **not notified** of individual reads | support works with every staff role, consistent with the audited staff reads of Phases 2.7 and 4; accountability through the audit trail | `StaffAccess(viewer)`; `X-Support-Reason`; audit in its own transaction before the response; I-STF-01–05, S-05, S-14 | 5.5 |
| PD5-57 | (a) Re-sourcing after a factory declines the order? (b) Is a withdrawn quotation's history hidden from the buyer? | (a) **Yes:** a decline ends the award, the RFQ returns to `closed`, and another eligible existing quotation may be awarded. (b) **Not hidden:** the buyer keeps seeing the previously submitted revisions of a withdrawn quotation, clearly marked withdrawn; the quotation is excluded from the comparison and from award eligibility | (a) no dead end after a decline; (b) the buyer keeps the negotiation record | (a) O3 calls R10; I-ORD-03; (b) E29, E30, E32 serve those revisions with `offer_state = withdrawn`; I-AWD-09, S-06, U-08 | 5.3 (b), 5.4 (a) |

## 3. Sealed bidding: recorded as a post-launch experiment (PD5-21)

v1 is **open**: buyers see submitted quotations immediately. The earlier
analysis is kept as the basis of a possible experiment after launch:

| Criterion | Open (v1) | Sealed until close (possible experiment) |
|---|---|---|
| Buyer experience | sees offers as they arrive; can close early once satisfied | compares only after close |
| Factory pricing behaviour | early offers can be shopped to competitors outside Packly; factories may quote late | no anchor to protect |
| Fairness | a buyer, or an insider, may tip off a preferred factory while revisions are still possible (accepted risk, TM-24) | prices revealed only when revisions are impossible |
| Participation | factories that feel used for price discovery may stop quoting | a credible promise that prices stay hidden |

An experiment would add the visibility rule of revision 3 (sealed check on
E28–E32 and the comparison) behind a per-RFQ setting; it is not designed or
built in Phase 5.

## 4. Technical decisions (applied in all documents)

| ID | Decision | Reason / evidence (design review section 3) |
|---|---|---|
| PD5-24 | Instants stored as `timestamptz`; business dates (`target_delivery_date`, `valid_until`) are Cairo calendar dates; deadlines accepted only with an explicit offset; Cairo conversions in PostgreSQL (`AT TIME ZONE 'Africa/Cairo'`); responses carry the server-computed Cairo time and the server time | PostgreSQL 16.16 uses the image's system tz data (3.9); Python's `zoneinfo` would need `tzdata` on Windows |
| PD5-25 | Money: amounts `NUMERIC(14,2)`, unit prices `NUMERIC(14,4)`, quantities `NUMERIC(14,3)`, rates `NUMERIC(5,2)`; half-up rounding per line and once for VAT; `Decimal` only; any computed amount ≥ 10^12 refused (`amount_too_large`) | 3.7 |
| PD5-26 | One VAT rate per revision, consistent with its VAT treatment (PD5-42); the VAT amount is stored in its own column and rounded once on items plus charges | with PD5-42 |
| PD5-27 | Invitation states stored: `pending`, `accepted`, `declined`, `revoked`; `viewed_at`; "expired" derived | no job races with responses |
| PD5-28 | Quotation thread states `draft`, `submitted`, `withdrawn`; revision states `draft`, `submitted`, `superseded`; "expired" derived | checked under the award lock |
| PD5-43 | Deadline rule: take all locks, **then** read `clock_timestamp()` in a separate statement; never `now()`; the submit trigger sets and re-checks `submitted_at` | 3.10 |
| PD5-44 | The first writer (closing job, award, cancel) records a due deadline close in its own transaction before its own transition | award and cancellation never bypass the close; close notifications written once |
| PD5-45 | Drafts are deleted, never cancelled | — |
| PD5-46 | Revision totals, line validity and the deadline are checked by an immediate `BEFORE UPDATE OF status` trigger on `draft → submitted` | 3.7 |
| PD5-47 | The award pointer uses a stored generated flag in a composite FK with no referential actions; ending an award clears the pointer first | 3.6 |
| PD5-48 | `IdemContext.begin()` after the access dependency and before any row lock | 3.8 |
| PD5-49 | Child freeze triggers allow a write whose parent row is not visible (draft-deletion cascade) | 3.6 |
| PD5-52 | `rfq.not_selected` at most once per invitation (`not_selected_at`) | re-awards would otherwise notify twice |
| PD5-58 | PD5-51 is checked at submission against the deadline at that moment and again at award; a later deadline extension does not invalidate submitted revisions, but the extension notification and the factory's quotation page say when the current revision's `valid_until` is before the new deadline's Cairo date, so the factory can revise | an extension must not silently void offers; the award check still refuses expired offers |
| PD5-59 | Reason codes per cancellation path (PD5-29): revoke `factory_unsuitable`, `invited_by_mistake`, `requirements_changed`, `other`; withdraw `pricing_error`, `capacity`, `terms_changed`, `other`; RFQ cancel and order codes unchanged. The withdrawal reason is shown to the buyer; the revocation reason only to the buyer organization (the factory sees "invitation withdrawn by the buyer") | every path recorded; no blame text sent to the other party unasked |

## 5. Settled defaults

| ID | Decision | Source | Step |
|---|---|---|---|
| PD5-01 | RFQs are visible only to the buyer organization, to factories with a pending, accepted or declined invitation (never revoked), and to staff through audited support reads (PD5-14); no public RFQs | D1 | 5.1, 5.2, 5.5 |
| PD5-03 | Factories never see other invitees, their number, their quotations or the winner; a non-selected factory learns only "not selected" | D3 | 5.2, 5.4 |
| PD5-04 | Accept before drafting; a decline is final for that invitation; an accepted invitation cannot be declined | D4 refined | 5.2 |
| PD5-05 | One quotation thread per invitation; ≤ 1 draft and 1 current submitted revision; submitted revisions immutable | D5 | 5.2 |
| PD5-06 | Currency `EGP` only | D6/D7 | 5.1–5.3 |
| PD5-07 | One active award per RFQ, for a whole quotation (all its quoted lines); no split awards | D8/D9 | 5.3 |
| PD5-08 | Award, RFQ `awarded` and the order with its snapshot in one transaction | D10 | 5.3 |
| PD5-09 | The order starts `pending_confirmation`; the factory owner confirms or declines; no confirmation deadline | D11 | 5.3, 5.4 |
| PD5-10 | Order states `pending_confirmation`, `confirmed`, `in_progress`, `completed`, `cancelled`, `declined` | D12 | 5.3, 5.4 |
| PD5-11 | No payments, escrow, invoices, refunds, shipping tracking, AI matching or ranking, OCR, embeddings, chat, ratings, disputes, arbitration, split awards or sealed bidding | D13–D16 | all |
| PD5-12 | Notifications through `notify()` in the business transaction; email failure never changes the business record | D17/D18 | 5.2–5.5 |
| PD5-15 | Files purposes `rfq`, `quotation`; files stay owned by the uploader; other parties and staff download only through scoped, audited routes | D21 | 5.1–5.3, 5.5 |
| PD5-16 | PostgreSQL is the source of truth | D22 | all |
| PD5-17 | Submitted revisions and children immutable and kept | D23 | 5.2 |
| PD5-18 | The order stores typed copies of every agreed value (and the excluded RFQ items) plus `snapshot_sha256` | D24 | 5.3 |
| PD5-19 | A published RFQ is frozen except deadline extension, invitations, close, cancel | D19 | 5.1 |
| PD5-23 | Verification required for new invitations and awards, checked under the share lock; later revocation changes nothing existing | Phase 4 PD-8 | 5.2, 5.3 |
| PD5-32 | ≤ 30 active invitations per RFQ, 20 per request; per-user quotas | D19 | 5.2 |
| PD5-33 | Revocation only while the factory has no submitted or withdrawn quotation | design | 5.2 |
| PD5-36 | Numbers `RFQ-000123`, `ORD-000123` | design | 5.1, 5.3 |
| PD5-37 | Recipients: current owners and members (not viewers); email never contains prices, terms or attachments | D17/D20 | 5.2–5.5 |
| PD5-38 | Implementation starts only after PR #16 is merged **with green CI** and this plan is re-checked against the merged `main` (gate G0); merging does not make Phase 4 production-ready | prerequisite | all |

## 6. Request-level idempotency versus permanent business uniqueness (PD5-31, PD5-55)

The key table (`core/idempotency.py`): `UNIQUE (scope, key)`, `request_hash`,
`status_code`, `response_body`. If the whole row is deleted, `begin()` inserts
a new row and the request **runs again**. Per endpoint, after seven days:

| Endpoint | Permanent business rule (verified in code or this design) | Late retry if rows were deleted (rejected) | Late retry with the tombstone (PD5-55, approved) |
|---|---|---|---|
| E02 create RFQ | none | **duplicate draft** (private, deletable) | 409 `idempotency_key_expired` |
| E11 duplicate RFQ | none | **duplicate draft** | 409 `idempotency_key_expired` |
| E14 invite | partial unique `(rfq_id, factory_org_id)` while pending or accepted; RFQ must be published | `invitation_exists` / `rfq_not_published`; a new invitation only if the earlier one was declined or revoked and the RFQ is still published | 409 `idempotency_key_expired` |
| E25 submit | submit needs an existing draft; ≤ 1 submitted revision | `quotation_no_draft` or `deadline_passed`; a new revision only if the factory created a new draft meanwhile | 409 `idempotency_key_expired` |
| E33 award | `UNIQUE (quotation_id)` on awards; one active award per RFQ; `UNIQUE (award_id)` on orders | `award_exists` or `quotation_already_awarded` | 409 `idempotency_key_expired` |
| `POST /v1/factories` (main) | `factories.wa_phone` UNIQUE, checked by `_ensure_wa_phone_free` (`modules/catalog/service.py`) → 409; `org_id` UNIQUE | refused 409 for the same body (protected) | 409 `idempotency_key_expired` |
| **[P4]** capability create | **none**: only the per-factory count limit (`factory_max_capabilities`) | **duplicate capability** | 409 `idempotency_key_expired` |

Behaviour change (documented in `packly/README.md` API changes at Step 5.5):
today a stored response is replayed forever; afterwards, a key older than 7
days is answered with 409 `idempotency_key_expired` and is never re-executed.

**Privacy and retention rationale (PD5-55).** The response body is the only
column that holds commercial content (prices, terms, names); it is deleted
after 7 days. The tombstone keeps a user ID, the client-chosen key, a SHA-256
request hash (from which the request cannot be recovered), a status code and
timestamps: a few hundred bytes per keyed write. These are kept permanently
because a shorter life would reopen the late-duplicate gap for E02, E11 and
the capability create. They reveal no more than the audit trail already
records (who acted, and when). Rows are never deleted by the job; if a user's
data must be erased in future, the tombstone rows of that user are in scope
of that process.

## 7. When each decision is needed

Every founder decision is approved; none blocks a step. Per step:

| Before | Decisions applied |
|---|---|
| Step 5.1 | PD5-13, PD5-29, PD5-53 |
| Step 5.2 | PD5-02/40, PD5-20, PD5-21, PD5-29, PD5-35, PD5-42, PD5-51, PD5-53 |
| Step 5.3 | PD5-21, PD5-22, PD5-35, PD5-41, PD5-42, PD5-54, PD5-57 (b) |
| Step 5.4 | PD5-29, PD5-30/50, PD5-39, PD5-53, PD5-57 (a) |
| Step 5.5 | PD5-14, PD5-31, PD5-34, PD5-55, PD5-56 |

## 8. Future-phase dependencies (not in Phase 5)

Payments, escrow, invoices, refunds; logistics; RFQ amendments; split
awards; **sealed bidding (experiment)**; disputes and mutual cancellation;
ratings; buyer verification; customer-visible staff access logs; richer
public profiles; AI matching and extraction (Phase 6); public RFQs; more
currencies, taxes and units; automatic completion (rejected for v1);
former-member conflict checks.
