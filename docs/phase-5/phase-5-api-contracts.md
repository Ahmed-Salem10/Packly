# Phase 5: RFQ, quotations, award and orders — API contracts (Phase 5A, revision 4)

Planning only. Contracts follow the existing API: prefix `/v1`, organization
routes under `/v1/organizations/{org_id}`, bearer authentication, JSON bodies
with `extra = forbid` (the **[P4]** `StrictIn` base), errors as
`{"error": {"code", "message", "details"}}` (`core/errors.py`), keyset
pagination `?after=<cursor>&limit=1..100` returning `{"items",
"next_cursor"}` (`core/pagination.py`). The OpenAPI document
(`packly/openapi.json`) and frontend types (`npm run api:types`) are
regenerated per step; `tests/test_openapi.py` and `npm run api:check` guard
drift. Actors follow PD5-13, PD5-29, PD5-53 and PD5-56 (all approved); the
permission matrix is `phase-5-workflows.md` section 7.

## 1. Conventions

### 1.1 Access dependencies

| Name | Rule | Refusals |
|---|---|---|
| `Buyer(min_role)` | new `BuyerOrgAccess`: caller is a member of `org_id`, organization type `buyer` | 404 not a member or not a buyer; 403 below role |
| `Factory(min_role)` | **[P4]** `FactoryOrgAccess` | as above |
| `Party(min_role)` | `OrgAccess`; the order must name `org_id` as buyer or factory | 404 |

Every query filters by the organization from the dependency, never by an ID
from the body alone. Another organization's resource, or a factory's
non-invited or revoked RFQ, returns **404** with the not-found body.

### 1.2 Versions

Mutable resources return `version`; writes that change them take `version`
and refuse `409 version_mismatch` when it differs. A due close recorded by
the same request (PD5-44) does not count as a mismatch.

### 1.3 Money, dates and times

Money, quantities and rates are **strings** with fixed decimals (`"1234.50"`,
`"0.0350"`, `"1000.000"`, `"14.00"`); inputs accept strings or numbers within
the precision, 422 otherwise. Dates are `YYYY-MM-DD` Cairo calendar dates.
Timestamps in responses are ISO 8601 UTC. `quote_deadline` in requests must
be RFC 3339 **with an explicit offset** (`2026-05-01T12:00:00+03:00` or
`…Z`); a value without an offset is 422 `validation_error`. Responses add
`quote_deadline_cairo` (Cairo wall time with its offset, computed by
PostgreSQL) for display, and RFQ, invitation and order reads carry
`server_time` (database clock) so countdowns do not depend on the client
clock.

### 1.4 Idempotency

Required header `Idempotency-Key` (≤ 255) on **E02** create RFQ, **E11**
duplicate RFQ, **E14** invite, **E25** submit quotation, **E33** award.
Scope = user ID; hash = method + path + body; replay returns the stored
status and body with `Idempotent-Replayed: true`; reuse with another body 422
`idempotency_key_reuse`; 409 `idempotency_in_progress` remains possible. The
replay is served only after the access dependency, and `begin()` runs before
any row lock (PD5-48). Other writes use `version` and state checks: a
retried transition after a lost response gets 409 and the client reloads.
Retention: 7 days of stored responses (PD5-31); afterwards a retry with the
same key gets 409 `idempotency_key_expired` and is never re-executed
(PD5-55, approved; per-endpoint analysis: `phase-5-decisions.md` section 6).

### 1.5 Error codes added

| Code | Status | Meaning |
|---|---|---|
| `owner_required` | 403 | the action needs the owner role |
| `rfq_not_editable` | 409 | RFQ is not a draft |
| `rfq_incomplete` | 409 | publish fields missing (details: field names) |
| `deadline_invalid` | 409 | deadline outside the allowed range, or not later than the current one |
| `rfq_not_published` | 409 | effective status is not `published` |
| `rfq_not_closed` | 409 | award on an RFQ that is still published before its deadline (PD5-22) |
| `rfq_not_cancellable` | 409 | draft (delete it), awarded or already cancelled |
| `rfq_not_awardable` | 409 | RFQ cancelled |
| `reason_required` | 422 | reason, or the note where required, missing (every cancellation path: RFQ cancel, revoke, withdraw, order decline and cancel; PD5-29) |
| `factory_not_eligible` | 409 | details per organization ID: `unknown`, `not_verified`, `not_listed` |
| `factory_not_verified` | 409 | award: verification revoked since the invitation |
| `conflict_of_interest` | 409 | shared current member (PD5-35); details: organization IDs |
| `listing_requires_verification` | 409 | listing an unverified factory |
| `invitation_exists` | 409 | active invitation already exists (details: IDs) |
| `invitation_limit` | 409 | more than 30 active per RFQ |
| `invitation_not_pending` / `invitation_not_active` / `invitation_not_accepted` | 409 | wrong invitation state |
| `invitation_has_quotation` | 409 | revoke after a submission |
| `deadline_passed` | 409 | submission or withdrawal at or after the deadline by the database clock |
| `quotation_empty` | 409 | submit of a draft with no line (a partial quotation needs at least one line, PD5-20) |
| `quotation_no_draft` | 409 | submit without a draft revision |
| `quotation_draft_exists` | 409 | start a draft from the current revision while a draft exists |
| `vat_rate_invalid` | 422 | `no_vat` with a rate other than 0, or `vat_added` with rate 0 (PD5-42) |
| `charge_not_applicable` | 422 | `shipping` charge on an `ex_works` quotation |
| `amount_too_large` | 422 | a computed amount would reach 10^12 |
| `deviation_required` | 422 | a line's quantity or unit differs from the request without `deviates` |
| `validity_invalid` | 409 | `valid_until` outside the PD5-51 range |
| `currency_mismatch` | 422 | currency differs from the RFQ's |
| `moq_exceeds_quantity` | 422 | offered quantity below the MOQ |
| `unknown_item` | 422 | a line names an item that is not in this RFQ |
| `quotation_not_submitted` | 409 | draft or withdrawn |
| `revision_superseded` | 409 | not the current revision (details: current revision ID) |
| `quotation_expired` | 409 | `valid_until` before today in Cairo |
| `award_exists` | 409 | RFQ already has an active award |
| `quotation_already_awarded` | 409 | the quotation was awarded before |
| `order_state` | 409 | transition not allowed from the current state |
| `completion_already_requested` | 409 | the factory already requested completion (PD5-50) |
| `file_purpose` | 422 | attached file has the wrong purpose |
| `file_not_scanned` | 409 | existing code |
| `file_in_use` | 409 | delete refused: the file is attached to an RFQ, quotation or order |
| `idempotency_key_expired` | 409 | the key's stored response was purged after 7 days; the request is not re-executed (PD5-55) |
| `support_reason_required` | 422 | staff request without a valid `X-Support-Reason` (PD5-56) |

Existing codes reused: `not_found`, `forbidden`, `version_mismatch`,
`idempotency_*`, `rate_limited` (429 with `Retry-After`), `validation_error`.

## 2. Schemas (abridged)

```
RfqWrite      { title, description?, packaging_type_id?, delivery_governorate_id?, delivery_address?,
                target_delivery_date?, quote_deadline?, items: RfqItemWrite[0..50],
                attachments: {file_id, item_position?}[0..10] }           # full draft body
RfqItemWrite  { name, packaging_type_id, product_type_id?, quantity, unit, length_mm?, width_mm?, height_mm?,
                material_id, printing_method_id?, colors_count?, finish_ids[0..10], quality_requirements?,
                notes?, attributes: {name, value}[0..20] }
RfqRead       { id, number, status, effective_status, version, title, description,
                packaging_type{id,label_ar}, delivery_governorate{id,label_ar}, delivery_address,
                target_delivery_date, quote_deadline, quote_deadline_cairo, server_time, currency, items[], attachments[],
                published_at, closed_at, close_reason, cancelled_at, cancel_reason, cancel_note,
                award?: {order_id, factory_name}, counts?: {invited, accepted, declined, submitted} }  # counts buyer-side only
InvitationRead (buyer)   { id, factory: {organization_id, name, verified}, status, effective_status,
                           invited_at, viewed_at, responded_at, decline_reason, decline_note, version,
                           quotation?: {id, status, current_revision_no, submitted_at} }   # never prices
InvitationRead (factory) { id, status, effective_status, version, buyer_name, rfq: RfqRead (no counts, no award),
                           quotation?: QuotationSummary }
QuotationDraftWrite { version?, valid_until, payment_terms, deposit_percent?, net_days?, payment_note?,
                      delivery_method, delivery_days, vat_treatment, tax_rate_percent, commercial_notes?,
                      lines: {rfq_item_id, offered_quantity, unit, unit_price, moq?, lead_days,
                              deviates, deviation_note?, notes?}[],
                      charges: {kind (tooling|mold|setup|sample|shipping|other), description?, amount}[0..10],
                      attachments: {file_id}[0..10] }          # all prices and charges excluding VAT
RevisionRead  { id, revision_no, status, is_current, offer_state (current|superseded|withdrawn), submitted_at, superseded_at, valid_until, expired, currency, terms…,
                lines: {…, line_total, quantity_differs, unit_differs}[], charges[], items_subtotal, charges_total,
                total_excluding_vat, vat_treatment, tax_rate_percent, tax_amount, total, attachments[] }  # total includes VAT
QuotationRead (factory) { id, status, version, current_revision?, draft?, history: RevisionRead[] }
QuotationRead (buyer)   { id, status, withdraw_reason?, factory{name, verified}, current_revision? (submitted only),
                          history: RevisionRead[] (superseded; while withdrawn, every previously submitted revision; with contents) }  # PD5-41, PD5-57 b
Comparison    { rfq: {id, number, title, currency, items: {id, position, name, quantity, unit}[]},
                columns: { quotation_id, status, factory: {name, verified},
                           revision?: { id, revision_no, submitted_at, lines[…], charges[], items_subtotal,
                                        charges_total, total_excluding_vat, vat_treatment, tax_rate_percent,
                                        tax_amount, total, payment terms,
                                        delivery terms, valid_until, expired, expiring_soon,
                                        estimated_days, like_for_like },
                           coverage: {quoted_items, rfq_items}, cells: {rfq_item_id, not_quoted | line}[],
                           awardable, not_awardable_reason? }[] }        # submitted only; withdrawn absent; totals over quoted lines
AwardWrite    { quotation_id, revision_id, version, note? }
AwardRead     { award_id, order_id, order_number, rfq: RfqRead }
OrderRead     { id, number, status, version, role: "buyer"|"factory", buyer_name, factory_name, rfq_number,
                rfq_title, currency, items[], excluded_items[], charges[], items_subtotal, charges_total, total_excluding_vat,
                vat_treatment, tax_rate_percent, tax_amount, total, terms…, delivery…, documents[],
                events: {seq, kind, from, to, at, actor_name?, reason, note}[], confirmed_at, started_at,
                completed_at, completion_requested_at, ended_at, ended_from, end_reason, end_note,
                snapshot_sha256, server_time, actions: string[] }      # actions allowed for this caller
OrderTransition { version, reason?, note? }
ReasonWrite   { version, reason, note? }                               # revoke (E15), withdraw (E26)
Staff*        StaffSearchResult { rfq_id?, order_id? }; StaffRfqRead (RfqRead + invitations + quotation statuses);
              StaffQuotationRead (all submitted, superseded and withdrawn revisions, no drafts); StaffOrderRead (OrderRead without actions)
DirectoryEntry { organization_id, name, display_name, governorate?, city?, description?, established_year?,
                 workforce_band?, coverage: {all, governorates[]}, services[],
                 capabilities: {packaging_type, product_type?, materials[], moq, moq_unit, lead_days,
                                size_min_mm?, size_max_mm?, summary}[], verified: true }
ListingWrite  { listed, version }
```

## 3. Endpoint inventory

Prefix `/v1/organizations/{org_id}`. "Audit / Notify" lists side effects in
the same transaction. Limits: architecture section 9.

### 3.1 Step 5.1: RFQ (buyer)

| ID | Method and path | Actor | Request → response | Errors | Idem. | Audit / Notify |
|---|---|---|---|---|---|---|
| E01 | GET `/rfqs?status=&q=&after=&limit=` | Buyer(viewer) | → page of RfqSummary | 404 | — | — |
| E02 | POST `/rfqs` | Buyer(member) | RfqWrite → 201 RfqRead | 422 (`file_purpose`, validation), 429 | key | `rfq.created` |
| E03 | GET `/rfqs/{rfq_id}` | Buyer(viewer) | → RfqRead | 404 | — | — |
| E04 | PUT `/rfqs/{rfq_id}` | Buyer(member) | RfqWrite + version → RfqRead | 409 `rfq_not_editable`, `version_mismatch`; 422 | version | — |
| E05 | DELETE `/rfqs/{rfq_id}?version=` | Buyer(member) | → 204 | 409 `rfq_not_editable`, `version_mismatch` | version | — |
| E06 | POST `/rfqs/{rfq_id}/publish` | Buyer(owner) | {version} → RfqRead | 403 `owner_required`; 409 `rfq_incomplete`, `deadline_invalid`, `file_not_scanned`, `rfq_not_editable`, `version_mismatch` | version | `rfq.published` |
| E07 | POST `/rfqs/{rfq_id}/deadline` | Buyer(member) | {version, quote_deadline} → RfqRead | 409 `deadline_invalid`, `rfq_not_published` | version | `rfq.deadline_extended` / `rfq.deadline_extended` (from 5.2) |
| E08 | POST `/rfqs/{rfq_id}/close` | Buyer(owner) | {version} → RfqRead | 403 `owner_required`; 409 `rfq_not_published` | version | `rfq.closed` / `rfq.closed` (from 5.2) |
| E09 | POST `/rfqs/{rfq_id}/cancel` | Buyer(owner) | {version, reason, note?} → RfqRead | 403 `owner_required`; 409 `rfq_not_cancellable`; 422 `reason_required` | version | `rfq.cancelled` (+ `rfq.closed` if due) / `rfq.cancelled` (from 5.2) |
| E10 | GET `/rfqs/{rfq_id}/attachments/{file_id}/content` | Buyer(viewer) | → bytes | 404, 409 `file_not_scanned` | — | — |
| E11 | POST `/rfqs/{rfq_id}/duplicate` | Buyer(member) | {} → 201 RfqRead (new draft) | 404 | key | `rfq.created` |

E04 replaces the whole draft atomically; no per-item routes. Uploads use the
existing `POST /files` with `X-File-Purpose: rfq`. In Step 5.1 there are no
invitations, so E07–E09 write no notifications; Step 5.2 adds the producers.

### 3.2 Step 5.2: directory, invitations, quotations

| ID | Method and path | Actor | Request → response | Errors | Idem. | Audit / Notify |
|---|---|---|---|---|---|---|
| E12 | GET `/factory-directory?packaging_type_id=&governorate_id=&q=&after=&limit=` | Buyer(member) | → page of DirectoryEntry | 403, 429 | — | — |
| E12b | GET `/factory-directory/{factory_org_id}` | Buyer(member) | → DirectoryEntry + `photos` (gallery file ids); the directory's visibility rule | 403, 404, 429 | — | — |
| E12c | GET `/factory-directory/{factory_org_id}/photos/{file_id}/content` | Buyer(member) | → the gallery photo without EXIF, XMP, IPTC or its file name (`modules/files/photo_privacy.py`) | 403, 404, 429 | — | — |
| E13 | GET `/rfqs/{rfq_id}/invitations` | Buyer(viewer) | → InvitationRead[] (buyer) | 404 | — | — |
| E14 | POST `/rfqs/{rfq_id}/invitations` | Buyer(member) | {factory_org_ids[1..20]} → 201 InvitationRead[] | 409 `rfq_not_published`, `factory_not_eligible`, `conflict_of_interest`, `invitation_exists`, `invitation_limit`; 429 | key | `rfq.invitation_created` each / `rfq.invited` |
| E15 | POST `/rfqs/{rfq_id}/invitations/{invitation_id}/revoke` | Buyer(member) | ReasonWrite → InvitationRead | 409 `invitation_has_quotation`, `invitation_not_active`, `rfq_not_published`; 422 `reason_required` | version | `rfq.invitation_revoked` (`reason`) / same (no reason) |
| E16 | GET `/rfq-invitations?status=&after=&limit=` | Factory(viewer) | → page of InvitationSummary | 404 | — | — |
| E17 | GET `/rfq-invitations/{invitation_id}` | Factory(viewer) | → InvitationRead (factory); sets `viewed_at` once | 404 (also when revoked) | — | — |
| E18 | POST `/rfq-invitations/{invitation_id}/accept` | Factory(member) | {version} → InvitationRead | 409 `invitation_not_pending`, `rfq_not_published` | version | `rfq.invitation_accepted` / same |
| E19 | POST `/rfq-invitations/{invitation_id}/decline` | Factory(member) | {version, reason, note?} → InvitationRead | as E18; 422 `reason_required` | version | `rfq.invitation_declined` / same |
| E20 | GET `/rfq-invitations/{invitation_id}/attachments/{file_id}/content` | Factory(viewer) | → bytes (buyer's file) | 404, 409 `file_not_scanned`, 429 | — | `rfq.attachment_viewed` |
| E21 | GET `/rfq-invitations/{invitation_id}/quotation` | Factory(viewer) | → QuotationRead (factory) | 404 | — | — |
| E22 | PUT `/rfq-invitations/{invitation_id}/quotation/draft` | Factory(member) | QuotationDraftWrite → QuotationRead | 409 `invitation_not_accepted`, `rfq_not_published`, `version_mismatch`; 422 `currency_mismatch`, `moq_exceeds_quantity`, `unknown_item`, `deviation_required`, `vat_rate_invalid`, `charge_not_applicable`, `amount_too_large`, `file_purpose` | version | — |
| E23 | POST `/rfq-invitations/{invitation_id}/quotation/draft/from-current` | Factory(member) | {version} → QuotationRead | 409 `quotation_not_submitted`, `quotation_draft_exists`, `rfq_not_published`, `version_mismatch` | version | — |
| E24 | DELETE `/rfq-invitations/{invitation_id}/quotation/draft?version=` | Factory(member) | → 204 | 409 `version_mismatch` | version | — |
| E25 | POST `/rfq-invitations/{invitation_id}/quotation/submit` | Factory(owner) | {version} → QuotationRead | 403 `owner_required`; 409 `deadline_passed`, `rfq_not_published`, `invitation_not_accepted`, `quotation_no_draft`, `quotation_empty`, `validity_invalid`, `file_not_scanned`, `version_mismatch`; 422 `deviation_required` | key | `quotation.submitted` / `rfq.quotation_submitted` or `rfq.quotation_revised` |
| E26 | POST `/rfq-invitations/{invitation_id}/quotation/withdraw` | Factory(owner) | ReasonWrite → QuotationRead | 403 `owner_required`; 409 `quotation_not_submitted`, `rfq_not_published`, `deadline_passed`; 422 `reason_required` | version | `quotation.withdrawn` (`reason`) / `rfq.quotation_withdrawn` |
| E27 | GET `/rfq-invitations/{invitation_id}/quotation/revisions/{revision_id}` | Factory(viewer) | → RevisionRead (own revisions, any status) | 404 | — | — |
| E42 | PUT `/factory/rfq-listing` | Factory(owner) | ListingWrite → {listed, version} | 409 `listing_requires_verification`, `version_mismatch`; 403 | version | `factory.rfq_listing_changed` |

### 3.3 Step 5.3: comparison, award, order reads

| ID | Method and path | Actor | Request → response | Errors | Idem. | Audit / Notify |
|---|---|---|---|---|---|---|
| E28 | GET `/rfqs/{rfq_id}/quotations` | Buyer(viewer) | → summaries (factory, status, current revision no, coverage, total, valid_until, expired; withdrawn: status and reason, not awardable) | 404 | — | — |
| E29 | GET `/rfqs/{rfq_id}/quotations/{quotation_id}` | Buyer(viewer) | → QuotationRead (buyer) | 404 | — | — |
| E30 | GET `/rfqs/{rfq_id}/quotations/{quotation_id}/revisions/{revision_id}` | Buyer(viewer) | → RevisionRead for any submitted revision: current, superseded, or of a withdrawn quotation (`offer_state`) | 404 (drafts) | — | — |
| E31 | GET `/rfqs/{rfq_id}/comparison` | Buyer(viewer) | → Comparison (submitted quotations only) | 404 | — | — |
| E32 | GET `/rfqs/{rfq_id}/quotations/{quotation_id}/revisions/{revision_id}/attachments/{file_id}/content` | Buyer(viewer) | → bytes (factory's file of a submitted or superseded revision of a submitted or withdrawn quotation) | 404, 409 `file_not_scanned`, 429 | — | `quotation.attachment_viewed` |
| E33 | POST `/rfqs/{rfq_id}/award` | Buyer(owner) | AwardWrite → 201 AwardRead | workflows section 5 codes; 429 | key + version | `award.created` (+ `rfq.closed` if due) / `rfq.awarded` (+ `rfq.closed` if due) |
| E34 | GET `/orders?status=&after=&limit=` | Party(viewer) | → page of OrderSummary | 404 | — | — |
| E35 | GET `/orders/{order_id}` | Party(viewer) | → OrderRead (`actions` empty until 5.4) | 404 | — | — |
| E41 | GET `/orders/{order_id}/documents/{file_id}/content` | Party(viewer) | → bytes | 404, 409 `file_not_scanned`, 429 | — | `order.document_viewed` |

### 3.4 Step 5.4: order transitions

| ID | Method and path | Actor | Request → response | Errors | Idem. | Audit / Notify |
|---|---|---|---|---|---|---|
| E36 | POST `/orders/{order_id}/confirm` | Factory(owner) | OrderTransition → OrderRead | 403 `owner_required`, 409 `order_state`, `version_mismatch` | version | `order.confirmed` / `order.confirmed`, `rfq.not_selected` |
| E37 | POST `/orders/{order_id}/decline` | Factory(owner) | OrderTransition (reason) → OrderRead | as E36; 422 `reason_required` | version | `order.declined`, `rfq.closed` (`award_ended`) / `order.declined` |
| E38 | POST `/orders/{order_id}/start` | Factory(member) | OrderTransition → OrderRead | 403, 409 `order_state`, `version_mismatch` | version | `order.started` / `order.started` |
| E39 | POST `/orders/{order_id}/complete` | Buyer(owner) | OrderTransition → OrderRead (from confirmed or in progress) | 403 `owner_required`, 409 `order_state`, `version_mismatch` | version | `order.completed` / `order.completed` |
| E40 | POST `/orders/{order_id}/cancel` | Buyer(owner) from pending, confirmed, in progress; Factory(owner) from confirmed, in progress | OrderTransition (reason; note required after confirmation) → OrderRead | as E37 | version | `order.cancelled`, `rfq.closed` (`award_ended`) / `order.cancelled` |
| E43 | POST `/orders/{order_id}/request-completion` | Factory(member) | OrderTransition (note optional) → OrderRead (from confirmed or in progress, once) | 403, 409 `order_state`, `completion_already_requested`, `version_mismatch` | version | `order.completion_requested` / `order.completion_requested` |

E34 and E35 gain the `actions` list in Step 5.4.

### 3.5 Step 5.5: staff support reads (PD5-14, PD5-56)

Prefix `/v1/staff/sourcing` (not organization-scoped). Actor `Staff(viewer)`
= `StaffAccess(viewer)`: staff owners, members and viewers (PD5-56); non-staff 403. Every request requires
`X-Support-Reason` (422 `support_reason_required`) and writes an audit event
(architecture section 5.5); if the audit write fails the request fails. **No staff write route exists**: any other method
on these paths is 405.

| ID | Method and path | Request → response | Errors | Audit |
|---|---|---|---|---|
| E44 | GET `/search?rfq_number=` or `?order_number=` | → StaffSearchResult (exact number only) | 403, 422, 429 | `staff.sourcing_viewed` (`view=search`) |
| E45 | GET `/rfqs/{rfq_id}` | → StaffRfqRead (drafts: 404) | 403, 404, 422, 429 | `staff.sourcing_viewed` (`view=rfq`) |
| E46 | GET `/rfqs/{rfq_id}/quotations/{quotation_id}` | → StaffQuotationRead (no drafts) | 403, 404, 422, 429 | `staff.sourcing_viewed` (`view=quotation`) |
| E47 | GET `/orders/{order_id}` | → StaffOrderRead | 403, 404, 422, 429 | `staff.sourcing_viewed` (`view=order`) |
| E48 | GET `/rfqs/{rfq_id}/files/{file_id}/content` | → bytes (file attached to the RFQ, a non-draft revision of its quotations, or its orders) | 403, 404, 409 `file_not_scanned`, 422, 429 | `staff.sourcing_file_downloaded` |

Every endpoint belongs to exactly one step: E01–E11 (5.1); E12–E27 and E42
(5.2); E28–E35 and E41 (5.3); E36–E40 and E43 (5.4); E44–E48 (5.5).
Notifications use the existing `/v1/notifications` routes. E42–E48 are
numbered after the others because they were added in later revisions.

## 4. Downloads (E10, E20, E32, E41)

Resolution, state rules and checks: `phase-5-architecture.md` section 5.3. A revoked
invitation, a draft or an unrelated file returns 404. Cross-organization and staff downloads are audited with
identifiers only.

## 5. Compatibility

Additive only. Existing routes change only as follows: `POST /files` accepts
`X-File-Purpose: rfq | quotation`; `DELETE /files/{id}` may return 409
`file_in_use`; with PD5-31/PD5-55 an `Idempotency-Key` older than 7 days is
no longer replayed on any keyed endpoint (including `POST /v1/factories` and
the **[P4]** capability create) and returns 409 `idempotency_key_expired`.
All three go into the API-changes table of `packly/README.md`.
