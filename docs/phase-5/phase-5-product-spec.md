# Phase 5: RFQ, quotations, award and orders — product specification (Phase 5A, revision 4)

Planning only; nothing here is implemented. Decisions are `PD5-nn`
(`phase-5-decisions.md`, authoritative for Phase 5 business decisions): the
founder approved all of them on 2026-12-09 (its sections 1 and 2); none is
open. Permissions and transitions: `phase-5-workflows.md`. Features marked
**[P4]** exist only on the unmerged Phase 4 branch and are prerequisites
(PD5-38).

## 1. Goal

One honest path from a packaging need to a recorded agreement:

**Buyer → RFQ → invitations → quotations → comparison → award → order**

A buyer sources a multi-item packaging request from chosen, verified
factories, compares their offers as they arrive (factories never see each other's),
awards one, and both sides hold the same immutable order. It is the first
commercial workflow and stays small (PD5-11).

## 2. What exists today [verified in code]

| Area | On `main` (`4569ae2`) | On the Phase 4 branch (`a178c83`) |
|---|---|---|
| Organizations | types `buyer`, `factory`, `staff`; roles `owner`, `member`, `viewer` (`modules/identity/models.py`); memberships are hard-deleted on removal, the removal is audited | a factory's `verified` equals "has an active grant" (CHECK `factory_verified_iff_grant`) **[P4]** |
| Access | `OrgAccess(min_role)`: 404 for non-members, 403 below the role (`modules/identity/deps.py`); no organization-type check | `FactoryOrgAccess` adds the type check (`modules/catalog/factory_router.py`) **[P4]** |
| Factory data | staff-only legacy catalog (`/v1/factories`, `modules/catalog/router.py`) | self-service profile (`factories`: name, governorate, city, address, description, established year, workforce band, coverage, phone), capabilities (packaging and product types, MOQ and unit, lead time, sizes), gallery; vocabulary; units `piece`, `sheet`, `kg`, `carton` **[P4]** |
| Files | organization-scoped upload and download, storage quota | `purpose` (`general`, `gallery`, `verification`), ClamAV scanning, `DELETE_HOOKS` that refuse deleting attached files **[P4]** |
| Runtime | transactional job enqueue, scheduler, email via Resend with retries, in-app notifications (`notify()`), idempotency keys (never deleted; used by `POST /v1/factories`) | verification notification kinds; keyed capability create **[P4]** |
| Buyers | create organizations, invite members | nothing new: no factory directory, no RFQ |

No buyer can see any factory today; Phase 5 adds an opt-in directory
(PD5-02, PD5-40).

## 3. Actors, responsibilities and eligibility

Roles follow PD5-13 and PD5-53 (approved). Full matrix:
`phase-5-workflows.md` section 7.

| Actor | Responsibilities |
|---|---|
| Buyer owner | everything a buyer member does, plus the binding actions: **publish**, **close early** and **cancel** an RFQ; **award**; **complete** and **cancel** an order |
| Buyer member | RFQ drafts (create, edit, delete, duplicate), extend the deadline; search the directory; invite and revoke; read and compare quotations as they arrive |
| Buyer viewer | read RFQs, invitations, quotations, comparison, orders |
| Factory owner | everything a factory member does, plus the binding actions: **submit**, **revise** and **withdraw** quotations; **confirm**, **decline** or **cancel** an order; list or unlist the factory (PD5-40) |
| Factory member | read invitations, accept or decline them, prepare quotation drafts, mark a confirmed order in progress, request completion (PD5-50) |
| Factory viewer | read invitations, own quotations and orders |
| Staff (owner, member or viewer of the staff organization) | **read-only** support access to RFQs, invitations, submitted, superseded and withdrawn quotation revisions, orders and their attachments, every read audited; **no write of any kind** (PD5-14, PD5-56) |
| System | record deadline closes, send reminders and notifications |

Four separate concepts, used consistently in every document:

| Concept | Definition | Changed by | Effect on existing records |
|---|---|---|---|
| **Verified** | **[P4]** `organizations.verified = true` (active verification grant) | staff verification decisions (Phase 4) | none: invitations, quotations and orders made while verified stay valid (PD5-23) |
| **Listed** (directory visibility) | verified **and** `factories.rfq_listing = true`; only listed factories appear in the directory | the factory owner (E42); losing verification hides the factory without changing the flag | none |
| **Invitation eligibility** | factory organization, verified, listed, has a profile, shares no current member with the buyer (PD5-35), has no pending or accepted invitation for this RFQ; the RFQ is effectively published | — | — |
| **Award eligibility** (also for re-awards) | the quotation is the current submitted revision, valid today, never awarded; its invitation is accepted; the factory is verified and shares no current member with the buyer; the RFQ is closed without an active award. **Listing is not required** (unlisting stops new invitations only). A partial quotation is eligible; what it covers: PD5-54 | — | — |

## 4. Scope

**In:** RFQ drafts with structured items and attachments; publish, deadline
extension, early close, deadline close, cancel, duplicate; an opt-in factory
directory; invitations with accept, decline, revoke; quotation drafts,
submission, revisions and withdrawal (with a reason) with classified charges
and the factory's stated VAT treatment; partial quotations; quotations visible
to the buyer on submission and never to other factories; a buyer comparison
with revision history; one award per RFQ after close; an order with an immutable snapshot, factory confirmation or
decline, a basic lifecycle, a completion request, cancellation, re-sourcing
and history; notifications; audit; staff read-only, audited support access;
buyer and factory screens.

**Out (PD5-11):** payments, escrow, invoices, refunds; shipping or logistics;
inventory, production or ERP functions; AI matching, ranking, extraction,
OCR, embeddings; chat; ratings; split awards; disputes and arbitration; public
RFQs; staff commercial actions (staff only read, audited); RFQ amendments; currencies other than EGP;
taxes other than VAT; sealed bidding (a possible post-launch experiment);
any staff write.

## 5. User journeys

**J1 Create and publish (buyer).** A member creates a draft: title,
description, packaging type, delivery governorate and address, target
delivery date, quotation deadline (entered and shown in Cairo time); adds
items. The owner publishes; the RFQ is frozen (PD5-19).

**J2 Invite (buyer).** A member searches the directory (listed factories),
filtered by packaging type and governorate, and invites up to 20 at a time.
The RFQ page tracks each invitation and, per factory, the quotation status,
time and revision number; each submitted quotation opens at once (PD5-21).

**J3 Respond (factory).** Factory users see their invitations; the details
page shows the RFQ (never other invitees). A member accepts or declines with
a reason.

**J4 Quote (factory).** After acceptance a member prepares a draft: one line
per item it quotes (partial quotations allowed, PD5-20: offered quantity
and unit, unit price excluding VAT, MOQ, lead time, deviation), one-time
charges by kind, its VAT treatment and rate as it states them, payment
and delivery terms, validity date, notes, attachments; the factory owner
reviews and submits it (PD5-53). Submitted revisions are immutable; a change
is a new revision. The owner may revise and withdraw (with a reason) until
the RFQ closes.

**J5 Compare, close and award (buyer).** The buyer reads each quotation and
its revision history as it arrives; the comparison shows every current
revision side by side, items not quoted as "not quoted", and totals
excluding and including VAT over the quoted items. The RFQ closes at its
deadline, or the owner closes it early (invitees are told). The owner then
awards one eligible revision; the confirmation lists any items it does not
cover; the RFQ becomes `awarded`; an order is created for the quoted items.

**J6 Order (both).** The factory owner confirms or declines. A factory member
may mark a confirmed order in progress and, when the work is done, request
completion once. The buyer owner marks the order completed from confirmed or
in progress. Either owner may cancel before completion under PD5-29, always
with a reason. If the order ends without completion the buyer may award
another eligible factory's existing quotation without reopening the RFQ, or
cancel the RFQ (PD5-39).

**J7 Cancel (buyer).** The owner cancels a published or closed RFQ without an
active award, with a reason; invitees and factories with a submitted or
withdrawn quotation are told.

## 6. Functional requirements

### 6.1 RFQ (FR-RFQ, Step 5.1)

| ID | Requirement |
|---|---|
| FR-RFQ-01 | An RFQ belongs to exactly one buyer organization; on the buyer side only its members see it. |
| FR-RFQ-02 | Fields: title (3–150), description (≤ 4000), packaging type (vocabulary, required at publish), delivery governorate (vocabulary, required at publish), delivery address (≤ 200), target delivery date (Cairo date), quotation deadline (instant), currency `EGP`, number, status, version, timestamps. |
| FR-RFQ-03 | 1–50 items (≥ 1 at publish). Item: name (≤ 150), packaging type, optional product type (a child of the packaging type), quantity (> 0, three decimals), unit (`piece`, `sheet`, `kg`, `carton`), optional length/width/height in mm, material, optional printing method, colour count 0–12, finishes (≤ 10), quality requirements (≤ 1000), notes (≤ 1000), ≤ 20 extra attributes (name ≤ 60, value ≤ 200). |
| FR-RFQ-04 | ≤ 10 attachments, each optionally tied to an item; files of purpose `rfq` owned by the buyer organization; scanned clean at publish when a scanner is required. |
| FR-RFQ-05 | States `draft`, `published`, `closed`, `awarded`, `cancelled`; transitions R1–R11 (`phase-5-workflows.md` section 2). |
| FR-RFQ-06 | Drafts are editable by members and owners with a version check and can be **deleted**; drafts are never cancelled (PD5-45). |
| FR-RFQ-07 | Publish is an owner action (PD5-53) and requires all publish fields, ≥ 1 item, a deadline between 1 hour and 60 days after the database clock at publishing, and a target delivery date not before the deadline's Cairo date. |
| FR-RFQ-08 | A published RFQ is frozen (PD5-19). Only the deadline can move: later only, while the RFQ is effectively published, at most 60 days after the database clock. |
| FR-RFQ-09 | **Deadline.** When `quote_deadline` passes, the RFQ is effectively `closed` for every read and write at that instant, whether or not the close is recorded; the close is recorded by the closing job or by the first award or cancel that needs it (PD5-44), with reason `deadline`, `closed_at = quote_deadline`, and notifications to invitees. Deadline checks use the database clock after locking (PD5-43). |
| FR-RFQ-10 | **Early close** by the owner (PD5-53) while effectively published: reason `manual`, invitees notified; quotation submissions and revisions stop; the RFQ can then be awarded. |
| FR-RFQ-11 | **Cancel** by the owner (PD5-53) from `published` or `closed` without an active award, with a reason code (and a note for `other`); invitees and factories with a submitted or withdrawn quotation are notified; quotations remain readable to their factories and can never be awarded. A cancelled RFQ is never awarded or reopened. |
| FR-RFQ-12 | **Duplicate** any RFQ of the caller's organization into a new draft (header, items, finishes, attributes, attachment references). |
| FR-RFQ-13 | List with filters (status, text) and cursor pagination; shows the deadline in Cairo time and the effective status. |

### 6.2 Directory and invitations (FR-DIR, FR-INV, Step 5.2)

| ID | Requirement |
|---|---|
| FR-DIR-01 | A factory owner lists or unlists the factory (PD5-40), default unlisted; only a verified factory can be listed; unlisting is always allowed; the change is audited. |
| FR-DIR-02 | Buyer members and owners search **listed** factories (section 3) by packaging type, governorate (coverage or location) and name; no ranking; ordered by name; rate-limited (PD5-02). |
| FR-DIR-03 | **Public** fields: organization name, factory display name, governorate and city, description, established year, workforce band, coverage (all governorates or the list), services, capability summaries (packaging and product types, materials, MOQ with unit, lead time, size range), verified badge. **Never shown:** phone and WhatsApp numbers, street address, members and their emails, verification documents, requests, notes and history, legacy response metrics, gallery files (future), internal identifiers other than the organization ID. |
| FR-INV-01 | A member invites 1–20 factories per request, ≤ 30 active per RFQ, while the RFQ is effectively published; each factory must meet **invitation eligibility** (section 3). |
| FR-INV-02 | States `pending`, `accepted`, `declined`, `revoked`; `viewed_at` recorded on first open; "expired" shown when the RFQ is no longer effectively published and the invitation is still pending (PD5-27). |
| FR-INV-03 | A factory member accepts or declines (reason `capacity`, `not_our_products`, `deadline_too_short`, `other` + note) while the RFQ is effectively published; an accepted invitation cannot be declined (PD5-04). |
| FR-INV-04 | A buyer member revokes a pending or accepted invitation, **with a reason** (PD5-29, PD5-59), only while effectively published and while the factory has no submitted or withdrawn quotation (PD5-33). |
| FR-INV-05 | A factory sees an RFQ and its attachments only through its own pending, accepted or declined invitation, for the life of the RFQ (PD5-01); a revoked invitation returns 404 at once. |
| FR-INV-06 | A factory never sees other invitees, their number or their quotations (PD5-03). |
| FR-INV-07 | The buyer's invitation list shows per factory: invitation status, quotation status (submitted or withdrawn), submission time and revision number; contents are read through the quotation routes (FR-AWD-01). |

### 6.3 Quotations (FR-QUO, Step 5.2)

| ID | Requirement |
|---|---|
| FR-QUO-01 | One thread per invitation, created with the first draft after acceptance. |
| FR-QUO-02 | Revision fields: currency (= the RFQ's), `valid_until` (PD5-51), payment terms (`advance`, `deposit_balance` + deposit %, `on_delivery`, `net_days` + days, `other` + note), delivery method (`delivered`, `ex_works`) and delivery days (0–365: days from goods ready to delivery at the buyer, or to readiness for pickup for `ex_works`), **VAT treatment** (`vat_added` with a rate > 0, or `no_vat` with rate 0; PD5-42, no prefilled rate), commercial notes (≤ 2000), attachments (≤ 10, purpose `quotation`). |
| FR-QUO-03 | **Partial quotations** (PD5-20): at least one line per revision and at most one per RFQ item; an RFQ item without a line is **not quoted** — never a zero price, never in any total. Line: offered quantity and unit, unit price (≥ 0, four decimals, **excluding VAT**), MOQ (optional, informational: the smallest quantity the factory accepts at this price, in the offered unit, ≤ offered quantity; the order binds the offered quantity), lead days (1–365, production days from order confirmation until goods are ready), `deviates` + note, notes. A quantity or unit different from the request **requires** `deviates`. |
| FR-QUO-04 | Charges: one-time amounts for the whole order (not per unit), **excluding VAT**, kind `tooling`, `mold`, `setup`, `sample`, `shipping`, `other` (description required for `other`); ≤ 10; `shipping` is refused with `ex_works` delivery (`charge_not_applicable`). |
| FR-QUO-05 | The server computes line totals, items subtotal, charges total, VAT and total (PD5-25, PD5-26); client totals are never trusted; any amount that would reach 10^12 is refused (`amount_too_large`); the database re-checks at submission. |
| FR-QUO-06 | Members and the owner edit the draft; only the factory **owner** submits it (PD5-53), while the RFQ is effectively published, the deadline has not passed by the database clock after locking, and the invitation is accepted. |
| FR-QUO-07 | Submitted revisions are immutable; a submission supersedes the previous revision atomically; the factory reads all its revisions. |
| FR-QUO-08 | The factory **owner** withdraws the current offer (PD5-53), **with a reason** (PD5-29, PD5-59), while the RFQ is effectively published; a later submission makes the quotation current again. After close every quotation is final. |
| FR-QUO-09 | A revision whose `valid_until` is before today's Cairo date is shown as expired and cannot be awarded; validity is checked at submission (the PD5-51 range) and at award (not expired); an order never expires (PD5-51, PD5-58). |

### 6.4 Comparison and award (FR-AWD, Step 5.3)

| ID | Requirement |
|---|---|
| FR-AWD-01 | **Open in v1** (PD5-21): the buyer reads each submitted quotation's current revision as soon as it is submitted, in any RFQ state after publication. Factories never see other factories' quotations, invitations or identities. |
| FR-AWD-02 | The comparison lists the current revision of every **submitted** quotation, with factory name and verification badge; **withdrawn quotations do not appear** and cannot be awarded (PD5-41, PD5-57). It is available while the RFQ is published and afterwards; superseded revisions never appear in it. |
| FR-AWD-03 | Per item: requested quantity and unit; per factory offered quantity and unit, unit price, line total, MOQ, lead days, deviation note, or **"not quoted"** when the factory has no line for the item (no price, no zero). A different quantity or unit is flagged. Values in different units are never added or converted. |
| FR-AWD-04 | Per factory: **coverage** ("quotes k of n items"), charges by kind, items subtotal over the **quoted** items only, charges total, **total excluding VAT**, VAT treatment (as stated by the factory), rate and amount, **total including VAT**; a factory whose coverage or quantities differ from the request is flagged **not like-for-like**, and its totals are never presented as comparable to a complete quotation; payment and delivery terms, estimated days after confirmation (largest lead days + delivery days, labelled as an estimate), validity (expired, expiring within 3 days), revision number and submission time; zero prices flagged. |
| FR-AWD-05 | No score, ranking or recommendation; the buyer may sort by either total (not-like-for-like quotations keep their flag in every order), estimated days or validity; the default order is invitation order. |
| FR-AWD-06 | The owner awards one revision that meets **award eligibility** (section 3) on a **closed** RFQ without an active award (PD5-22); for a partial quotation the award confirmation explicitly lists the items it does not cover, which the order records as excluded items; no split awards (PD5-54). |
| FR-AWD-07 | Award, RFQ state and order with snapshot are one transaction (PD5-08); a repeat with the same key returns the same result; a concurrent second award fails. |
| FR-AWD-08 | **Negotiation history** (PD5-41, PD5-57 b): the buyer reads every superseded revision of a submitted quotation, and every previously submitted revision of a withdrawn quotation, with its contents; each is labelled "superseded — not the current offer" or "withdrawn — not an active offer", kept apart from current revisions, and excluded from the comparison and the award; drafts are never visible to the buyer. |

### 6.5 Orders (FR-ORD, Steps 5.3–5.4)

| ID | Requirement |
|---|---|
| FR-ORD-01 | One order per award with buyer, factory, RFQ, revision, awarding actor and time, and a snapshot of every agreed value including VAT treatment and the immutable list of RFQ items the order does **not** cover (PD5-18, PD5-54). (5.3) |
| FR-ORD-02 | States and transitions O1–O10 (`phase-5-workflows.md` section 6). (5.4) |
| FR-ORD-03 | Responsibilities: the factory owner confirms or declines; a factory member may mark a confirmed order in progress; the buyer owner completes from confirmed or in progress (PD5-30, PD5-53). (5.4) |
| FR-ORD-04 | Cancellation per stage (PD5-29): pending — buyer owner, reason; confirmed or in progress — buyer owner or factory owner, reason and note; completed — none. Decline — factory owner, reason. Every cancellation is visible to both parties in the order history and notified to the other party; Packly records it and offers no dispute resolution or mutual-consent workflow. (5.4) |
| FR-ORD-05 | A cancellation or a decline (PD5-57 a) ends the award and returns the RFQ to `closed` for re-sourcing **without reopening it** (no new invitations or submissions, PD5-39); the buyer may award another eligible factory's existing quotation; the ended award and order stay unchanged as history. (5.4) |
| FR-ORD-06 | An append-only history; every transition and every completion request adds one event with actor, time, reason and note. (5.3 creation event, 5.4 others) |
| FR-ORD-07 | Both parties read the same order; agreed values never change. (5.3) |
| FR-ORD-08 | Order documents are the RFQ's and the awarded revision's attachments, downloadable by both parties through the order for the life of the order. (5.3) |
| FR-ORD-09 | **Completion request** (PD5-50): a factory member or owner may request completion once, from confirmed or in progress, with an optional note; the status does not change; the buyer is notified. (5.4) |

### 6.6 Staff support access (FR-STF, Step 5.5)

| ID | Requirement |
|---|---|
| FR-STF-01 | Staff (owner, member or viewer, PD5-56) read RFQs, invitations, submitted and superseded quotation revisions (withdrawn ones included), orders, order events and their attachments through dedicated staff routes, finding them by exact RFQ or order number; drafts are never shown (PD5-14). |
| FR-STF-02 | **Every** staff read and download is audited (actor, target, a required support reason code; identifiers only, no content); if the audit cannot be written the read fails and returns nothing; customers are not notified of individual reads. |
| FR-STF-03 | Staff have **no** write route of any kind in Phase 5: no award, quotation, invitation, RFQ, order (including cancellation) or listing action. |

### 6.7 Notifications (FR-NTF, kinds added by the step that needs them)

Kinds, recipients and email rules: `phase-5-architecture.md` section 7. Email
never contains prices, terms or attachments (PD5-37); a failed email never
changes the business record (PD5-12).

## 7. UX requirements

- Arabic, RTL, the existing design system and patterns (`frontend/src/components`, `features/*/queries.ts`, the `messages.ts` error map).
- Usable from 360 px; the comparison is one card per factory on narrow screens and a table with a sticky item column on wide ones.
- Money with two decimals and the currency (`Intl.NumberFormat('ar-EG')`), unit prices up to four; units always beside quantities; "excluding VAT" beside every price and charge; the VAT treatment shown with every total as "VAT as stated by the factory"; no text claims or implies that a treatment, rate or registration is verified or compliant, and no rate or treatment is prefilled (PD5-42).
- Items without a line show "not quoted", never 0; partial quotations show their coverage; superseded revisions are labelled "superseded — not the current offer" and a withdrawn quotation's revisions "withdrawn — not an active offer", kept apart from current revisions.
- Actions follow the permission matrix (`phase-5-workflows.md` section 7): owner-only actions (publish, close early, cancel an RFQ; submit, revise, withdraw a quotation; award; confirm, decline, complete, cancel an order) are shown to members disabled with an "owner only" hint, and never to viewers; the server refuses them regardless (403 `owner_required`).
- Deadlines entered and shown in **Cairo time** with the offset shown; a local time that does not exist on the spring DST day is refused in the form; an ambiguous time on the autumn DST day uses the second (standard-time) occurrence, as PostgreSQL does (design review section 3.9); after saving, the page shows the server-computed Cairo time so any disagreement with the browser is visible; countdowns use the server time from the response.
- Every write button disabled while pending; each keyed create sends an `Idempotency-Key` kept for that form submission.
- Confirmation dialogs for publish, close, cancel, revoke, award, submit, withdraw, decline, confirm, request completion, complete and cancel order; each states what becomes irreversible; cancel, revoke, withdraw and decline dialogs require a reason; the award dialog lists the excluded items of a partial quotation.
- Empty, loading and error states for every list; `version_mismatch` reloads and keeps the user's place.
- The buyer's RFQ page states that the RFQ can be awarded only after it closes (at the deadline or by an early close).

## 8. Acceptance criteria (phase)

1. Browser scenarios B-A to B-E (test plan section 9) pass in Chromium, Firefox and WebKit at the final gate.
2. Every transition in `phase-5-workflows.md` has an allowed-actor test and a test for each refused actor and state (test plan section 10).
3. Every invariant INV-01–INV-21 has a constraint or trigger test.
4. Cross-tenant and cross-factory access is refused (404) for every route; staff can only read, and every staff read is audited.
5. Totals match independent recomputation, including rounding edges.
6. Notifications are exactly once per event and recipient under job retries (in-app notification rows; each email message is created once, but email delivery is not exactly once: architecture sections 6 and 7).
7. No excluded feature is present.

## 9. Assumptions (each needs no code but must be true)

- Factories quote in EGP; prices exclude VAT; VAT treatment is declared per revision (PD5-42). **Tax treatment is validated by an Egyptian accountant or tax adviser before production.**
- Volumes are small (tens of RFQs per buyer per month, ≤ 30 invitations each); limits are starting values, not measurements.
- Users read Arabic; English labels are not required.
- Buyers and factories settle money, delivery problems, disagreements and cancellation consequences outside Packly.

## 10. Explicit limitations (MVP) and their business consequences

| Limitation | Consequence | Mitigation in Phase 5 |
|---|---|---|
| Only the buyer owner completes an order (PD5-30, PD5-53) | a buyer who received the goods but never confirms leaves the order open forever | the factory can request completion once (PD5-50), which is timestamped and visible to both; either owner may cancel with a reason and note |
| No dispute process, arbitration, refunds or payments (PD5-11) | a disagreement about delivery or quality cannot be resolved in Packly | reasons and notes on every end are permanent and visible to both parties; parties resolve outside Packly |
| Unilateral cancellation after confirmation (PD5-29) | a party can walk away after the other has started work or paid a deposit outside Packly | reason and note required, notified by email without opt-out, permanent in the history; re-sourcing for the buyer (PD5-39) |
| A completed order cannot be undone | a buyer who completes by mistake cannot reverse it | the confirmation dialog states it is irreversible |
| Former members are not checked for conflicts of interest (PD5-35) — **accepted residual risk** | a person who leaves one organization just before an award is not caught | refusal for current members at invitation and award |
| Open bidding in v1 (PD5-21) — **accepted** | a buyer can shop one factory's price to another outside Packly while the round is open | factories never see each other in Packly; sealed bidding recorded as a post-launch experiment |
| Partial award covers only quoted items (PD5-54) | uncovered items need another RFQ | the award dialog and the order list the excluded items; duplicate the RFQ |
| Staff can read commercial data (PD5-14, PD5-56) | support staff of every role, viewers included, see prices and terms | read-only, reason code, every read audited, an unaudited read fails |
| Owners submit quotations, publish RFQs and complete orders (PD5-53) | an organization whose owners are unavailable cannot submit, publish, close, cancel or complete | members prepare everything; organizations can add owners (existing member management) |
| No tax beyond VAT, no tax validation (PD5-42) | totals may not reflect every legal obligation | explicit labels; professional validation before production |
