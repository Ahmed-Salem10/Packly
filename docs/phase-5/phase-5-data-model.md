# Phase 5: RFQ, quotations, award and orders — data model (Phase 5A, revision 4)

Planning only. Conventions follow the existing code: UUIDv7 primary keys
(`IdMixin`), `timestamptz` with server defaults (`TimestampMixin`), the
`NAMING_CONVENTION` of `core/models.py`, string status columns with CHECKs
(not PostgreSQL enums), `version integer > 0` for optimistic concurrency,
composite foreign keys that carry the tenant (**[P4]**
`verification_request_documents`), and append-only triggers (`audit_events`).
**[P4]** = Phase 4 branch only. The PostgreSQL techniques below were
demonstrated on the project's PostgreSQL **16.16** (`pgvector/pgvector:pg16`,
used by CI and compose) in **minimal scratch schemas**, not in these tables:
the real migrations do not exist yet and are proved by the DB-nn tests of
each step. Evidence and its limits: `phase-5-design-review.md` section 3.

Every foreign key below has **no** `ON UPDATE` action. `ON DELETE CASCADE` is
used only where stated.

## 1. Entity overview

```
organizations (buyer) ─┬─< rfqs ─┬─< rfq_items ─┬─< rfq_item_finishes >── vocabulary_values [P4]
                       │         │              └─< rfq_item_attributes
                       │         ├─< rfq_attachments >── files
                       │         ├─< rfq_invitations >── organizations (factory)
                       │         │        └── quotations ─< quotation_revisions ─┬─< quotation_items >── rfq_items
                       │         │                                               ├─< quotation_charges
                       │         │                                               └─< quotation_attachments >── files
                       │         └─< rfq_awards >── quotation_revisions
                       └─< orders (1:1 award) ─┬─< order_items
                                               ├─< order_charges
                                               ├─< order_documents >── files
                                               └─< order_events (append-only)
factories [P4] + rfq_listing (M5.2)
```

## 2. Tables

Types: `uuid`; `text(n)` = `varchar(n)`; `amount` = `NUMERIC(14,2)`;
`unit_price` = `NUMERIC(14,4)`; `qty` = `NUMERIC(14,3)`; `rate` =
`NUMERIC(5,2)`; `ts` = `timestamptz`.

### 2.1 Step 5.1 (migration M5.1)

**`organizations`** (existing): add `UNIQUE (id, type)` (target of typed
foreign keys), unless already present after the Phase 4 merge. Additive.

**`files`** (existing; **[P4]** `purpose` CHECK and `UNIQUE (id,
organization_id)` `uq_files_id_organization_id`): widen the purpose CHECK to
add `'rfq'`.

**`rfqs`**

| Column | Type | Rules |
|---|---|---|
| id | uuid | PK |
| number | bigint | `GENERATED ALWAYS AS IDENTITY`, unique (PD5-36) |
| buyer_org_id, buyer_org_type | uuid, text(16) | type CHECK `= 'buyer'`; FK `(buyer_org_id, buyer_org_type) → organizations(id, type)` RESTRICT |
| title | text(150) | length 3–150 after trim |
| description | text(4000) | not null, default `''` |
| packaging_type_id, packaging_type_list | uuid, text(20) | list CHECK `= 'packaging_type'`; FK `→ vocabulary_values(id, list)`; nullable in draft |
| delivery_governorate_id, delivery_governorate_list | uuid, text(20) | list `= 'governorate'`; FK as above; nullable in draft |
| delivery_address | text(200) | nullable |
| target_delivery_date | date | Cairo date; nullable in draft |
| quote_deadline | ts | nullable in draft |
| currency | char(3) | not null default `'EGP'`, CHECK `IN ('EGP')` |
| status | text(16) | CHECK `IN ('draft','published','closed','awarded','cancelled')` |
| version | integer | > 0 |
| created_by, published_by, closed_by, cancelled_by | uuid | FK users SET NULL; nullable (`closed_by` NULL = system) |
| published_at, closed_at, cancelled_at, awarded_at | ts | nullable |
| close_reason | text(16) | CHECK `IN ('manual','deadline')` (PD5-22, approved: award only after close) |
| cancel_reason | text(32) | CHECK `IN ('requirements_changed','no_longer_needed','budget','no_suitable_offers','other')` |
| cancel_note | text(500) | nullable |
| active_award_id, active_award_flag | uuid, boolean | added in M5.3 (INV-19) |
| created_at, updated_at | ts | `TimestampMixin` |

Constraints: `UNIQUE (id, buyer_org_id)`, `UNIQUE (id, currency)` (targets of
composite foreign keys);
`status = 'draft' OR (published_at, packaging_type_id, delivery_governorate_id, target_delivery_date, quote_deadline all NOT NULL)`;
`status <> 'draft' OR published_at IS NULL`;
`published_at IS NULL OR quote_deadline > published_at`;
`(closed_at IS NULL) = (close_reason IS NULL)`;
`status NOT IN ('closed','awarded') OR closed_at IS NOT NULL`;
`close_reason <> 'deadline' OR closed_at = quote_deadline`;
`(status = 'cancelled') = (cancelled_at IS NOT NULL AND cancel_reason IS NOT NULL)`;
`cancel_reason IS DISTINCT FROM 'other' OR cancel_note IS NOT NULL`.
Indexes: `(buyer_org_id, created_at DESC, id DESC)`; `(buyer_org_id, status)`;
partial `(quote_deadline) WHERE status = 'published'` (closing job).

The one-hour minimum before the deadline is a **service** rule (FR-RFQ-07),
not a constraint, so backend tests can insert published RFQs with near
deadlines directly; the freeze trigger still forbids moving a deadline
earlier.

**`rfq_items`**: `id`; `rfq_id`, `buyer_org_id` with FK `(rfq_id,
buyer_org_id) → rfqs(id, buyer_org_id)` CASCADE; `position` smallint 1–50,
`UNIQUE (rfq_id, position)`; `name` text(150); `packaging_type_id` + list
(not null); `product_type_id` nullable with FK `(product_type_id,
packaging_type_id) → vocabulary_values(id, parent_id)` (**[P4]** pattern of
`capabilities`); `quantity` qty > 0; `unit` text(16) CHECK `IN
('piece','sheet','kg','carton')` (**[P4]** units); `length_mm`, `width_mm`,
`height_mm` integer nullable, 1–100000; `material_id` + list (`'material'`,
not null); `printing_method_id` + list (`'printing_method'`, nullable);
`colors_count` smallint nullable 0–12; `quality_requirements` text(1000),
`notes` text(1000). `UNIQUE (id, rfq_id)` (target of quotation lines).

**`rfq_item_finishes`**: PK `(item_id, finish_id)`; `finish_list` CHECK
`= 'finish'`; FK `(finish_id, finish_list) → vocabulary_values(id, list)`; FK
`item_id → rfq_items` CASCADE; ≤ 10 per item (service).

**`rfq_item_attributes`**: PK `(item_id, position)`; `position` 1–20; `name`
text(60), `value` text(200), both trimmed non-empty; unique index
`(item_id, lower(name))`; FK `item_id → rfq_items` CASCADE.

**`rfq_attachments`**: PK `(rfq_id, file_id)`; `buyer_org_id`; `item_id`
nullable with FK `(item_id, rfq_id) → rfq_items(id, rfq_id)` CASCADE; FK
`(rfq_id, buyer_org_id) → rfqs` CASCADE; FK `(file_id, buyer_org_id) →
files(id, organization_id)` **RESTRICT**; `position` 1–10.

Triggers (INV-03):

- `rfqs_freeze` BEFORE UPDATE on `rfqs`: when `OLD.status <> 'draft'`, raise if any specification column changes (`title`, `description`, packaging, delivery, `target_delivery_date`, `currency`, `buyer_org_id`, `number`) or if `quote_deadline` decreases; raise on any change once `OLD.status = 'cancelled'`.
- `rfq_children_freeze` BEFORE INSERT/UPDATE/DELETE on `rfq_items`, `rfq_item_finishes`, `rfq_item_attributes`, `rfq_attachments`: look up the parent RFQ; raise if it exists and is not `draft`. **If the parent row is not visible, allow** (PD5-49): during the cascade of a draft deletion PostgreSQL runs the child trigger after the parent row is already gone (verified: the trigger saw no parent row); a foreign key makes a missing parent impossible in any other situation.
- `rfqs_delete_draft_only` BEFORE DELETE on `rfqs`: raise unless `OLD.status = 'draft'`.

### 2.2 Step 5.2 (migration M5.2)

**`files`**: purpose CHECK adds `'quotation'`.

**`factories`** (**[P4]** profile table): add `rfq_listing boolean NOT NULL
DEFAULT false` and `rfq_listing_changed_at ts` (PD5-40); CHECK nothing else.
The directory query joins `organizations.verified = true` and `rfq_listing`.

**`rfq_invitations`**

| Column | Type | Rules |
|---|---|---|
| id | uuid | PK |
| rfq_id, buyer_org_id | uuid | FK `(rfq_id, buyer_org_id) → rfqs(id, buyer_org_id)` RESTRICT |
| factory_org_id, factory_org_type | uuid, text(16) | type CHECK `= 'factory'`; FK `→ organizations(id, type)` RESTRICT |
| status | text(16) | CHECK `IN ('pending','accepted','declined','revoked')` |
| invited_by | uuid | FK users SET NULL |
| invited_at, viewed_at, responded_at, revoked_at | ts | `invited_at` not null; `responded_at` not null when `accepted` or `declined`, null when `pending`, and kept when an accepted invitation is later revoked; `revoked_at` not null iff `revoked` |
| responded_by, revoked_by | uuid | FK users SET NULL |
| not_selected_at | ts | nullable; set once when the factory is told it was not selected (PD5-52) |
| decline_reason | text(32) | CHECK `IN ('capacity','not_our_products','deadline_too_short','other')`; required iff `declined` |
| decline_note | text(500) | required when the reason is `other` |
| revoke_reason | text(32) | CHECK `IN ('factory_unsuitable','invited_by_mistake','requirements_changed','other')`; required iff `revoked` (PD5-29, PD5-59) |
| revoke_note | text(500) | required when the revoke reason is `other` |
| version | integer | > 0 |

Constraints: `CHECK (buyer_org_id <> factory_org_id)`; partial unique
`(rfq_id, factory_org_id) WHERE status IN ('pending','accepted')` (INV-04);
`UNIQUE (id, rfq_id, factory_org_id)`. Indexes:
`(factory_org_id, invited_at DESC, id DESC)`, `(rfq_id, status)`.

**`quotations`**: `id`; `invitation_id` UNIQUE; `rfq_id`, `factory_org_id`,
`buyer_org_id`; FK `(invitation_id, rfq_id, factory_org_id) →
rfq_invitations(id, rfq_id, factory_org_id)` RESTRICT; `status` CHECK `IN
('draft','submitted','withdrawn')`; `current_revision_id` nullable with FK
`(current_revision_id, id) → quotation_revisions(id, quotation_id)` (**not
deferrable**: the revision row always exists before the pointer is set);
CHECK `status = 'draft' OR current_revision_id IS NOT NULL`; CHECK
`status <> 'draft' OR current_revision_id IS NULL`; `withdrawn_at`,
`withdrawn_by`; `withdraw_reason` text(32) CHECK `IN
('pricing_error','capacity','terms_changed','other')` and `withdraw_note`
text(500): CHECK `(status = 'withdrawn') = (withdraw_reason IS NOT NULL)`,
note required for `other` (PD5-29, PD5-59; cleared on resubmission, the
audit event keeps it); `version`. `UNIQUE (id, rfq_id, factory_org_id)`. Index
`(rfq_id, status)`.

**`quotation_revisions`**

| Column | Type | Rules |
|---|---|---|
| id | uuid | PK |
| quotation_id, rfq_id, factory_org_id | uuid | FK `(quotation_id, rfq_id, factory_org_id) → quotations(id, rfq_id, factory_org_id)` CASCADE (the immutability trigger makes this effective only for drafts) |
| revision_no | smallint | ≥ 1; `UNIQUE (quotation_id, revision_no)`; a draft carries the next number |
| status | text(16) | CHECK `IN ('draft','submitted','superseded')` |
| currency | char(3) | FK `(rfq_id, currency) → rfqs(id, currency)` (INV-10) |
| valid_until | date | Cairo date; required at submit |
| payment_terms | text(16) | CHECK `IN ('advance','deposit_balance','on_delivery','net_days','other')` |
| deposit_percent | rate | 1–99, required iff `deposit_balance` |
| net_days | smallint | 1–180, required iff `net_days` |
| payment_note | text(500) | required iff `other` |
| delivery_method | text(16) | CHECK `IN ('delivered','ex_works')` |
| delivery_days | smallint | 0–365 |
| vat_treatment | text(16) | CHECK `IN ('vat_added','no_vat')` (PD5-42) |
| tax_rate_percent | rate | 0–100; CHECK `(vat_treatment = 'no_vat' AND tax_rate_percent = 0) OR (vat_treatment = 'vat_added' AND tax_rate_percent > 0)` |
| items_subtotal, charges_total, tax_amount, total | amount | ≥ 0; CHECK `total = items_subtotal + charges_total + tax_amount`; CHECK `tax_amount = round((items_subtotal + charges_total) * tax_rate_percent / 100, 2)` |
| commercial_notes | text(2000) | default `''` |
| submitted_at, submitted_by | ts, uuid | required iff status ≠ `draft`; `submitted_at` set by the trigger |
| superseded_at | ts | required iff `superseded` |
| created_at, updated_at | ts | |

Partial uniques (INV-07): `(quotation_id) WHERE status = 'draft'`,
`(quotation_id) WHERE status = 'submitted'`. `UNIQUE (id, quotation_id)`,
`UNIQUE (id, rfq_id, factory_org_id)` (award target).

**`quotation_items`**: PK `(revision_id, rfq_item_id)`; `rfq_id`; FK
`(rfq_item_id, rfq_id) → rfq_items(id, rfq_id)` RESTRICT (INV-11); FK
`revision_id → quotation_revisions` CASCADE; `offered_quantity` qty > 0;
`unit` (unit CHECK); `unit_price` ≥ 0; `line_total` amount with CHECK
`line_total = round(offered_quantity * unit_price, 2)` (INV-09); `moq` qty
nullable > 0 in the line's unit, CHECK `moq IS NULL OR offered_quantity >=
moq`; `lead_days` smallint 1–365; `deviates` boolean; `deviation_note`
text(1000), CHECK `deviates = (deviation_note IS NOT NULL)`; `notes`
text(1000).

**`quotation_charges`**: `id`; `revision_id` FK CASCADE; `position` 1–10,
`UNIQUE (revision_id, position)`; `kind` CHECK `IN
('tooling','mold','setup','sample','shipping','other')`; `description`
text(200), required iff `other`; `amount` ≥ 0 (one-time, excluding VAT).

**`quotation_attachments`**: PK `(revision_id, file_id)`; `factory_org_id`; FK
`(file_id, factory_org_id) → files(id, organization_id)` RESTRICT; FK
`revision_id → quotation_revisions` CASCADE; `position` 1–10.

Triggers:

- `quotation_revision_immutable` BEFORE UPDATE/DELETE on `quotation_revisions`: when `OLD.status <> 'draft'`, the only allowed change is `submitted → superseded` with `superseded_at`; any other change or a delete raises (INV-08).
- `quotation_children_immutable` BEFORE INSERT/UPDATE/DELETE on items, charges and attachments: raise if the parent revision exists and is not `draft`; allow when it is not visible (cascade of a draft deletion, as PD5-49).
- `quotation_revision_submit` **BEFORE UPDATE OF status** on `quotation_revisions` `WHEN (OLD.status = 'draft' AND NEW.status = 'submitted')` (PD5-46, immediate): sets `NEW.submitted_at := clock_timestamp()`; raises unless (a) the parent RFQ's status is `published` and `NEW.submitted_at < quote_deadline` (INV-21); (b) `items_subtotal` equals the sum of its lines and `charges_total` the sum of its charges (INV-09); (c) the revision has **at least one line** (partial quotations, PD5-20; the primary key `(revision_id, rfq_item_id)` already allows at most one line per item) (INV-11); (d) every line whose offered quantity or unit differs from its RFQ item has `deviates = true` (INV-11); (e) no `shipping` charge on an `ex_works` revision. The service has already checked the same rules with clear error codes; the trigger is the backstop.

### 2.3 Step 5.3 (migration M5.3)

**`rfq_awards`**

| Column | Type | Rules |
|---|---|---|
| id | uuid | PK |
| rfq_id, buyer_org_id | uuid | FK `(rfq_id, buyer_org_id) → rfqs` RESTRICT |
| quotation_id | uuid | **UNIQUE** (a quotation is awarded at most once ever) |
| revision_id, factory_org_id | uuid | FK `(revision_id, rfq_id, factory_org_id) → quotation_revisions(id, rfq_id, factory_org_id)` RESTRICT |
| status | text(16) | CHECK `IN ('active','declined','withdrawn','cancelled')` |
| active | boolean | `GENERATED ALWAYS AS (status = 'active') STORED` |
| awarded_by, awarded_at | uuid, ts | |
| ended_at | ts | required iff not active |
| note | text(500) | optional buyer note |

Constraints: partial unique `(rfq_id) WHERE status = 'active'` (INV-12);
`UNIQUE (id, rfq_id, active)`; `UNIQUE (id, rfq_id, buyer_org_id,
factory_org_id)`. Trigger `rfq_award_checks` BEFORE INSERT: the referenced
revision is `submitted` and the RFQ is `closed` (INV-13). Trigger
`rfq_award_status` BEFORE UPDATE: only `active → declined | withdrawn |
cancelled` with `ended_at`.

**`rfqs`** (INV-19): add `active_award_id uuid` and
`active_award_flag boolean GENERATED ALWAYS AS (CASE WHEN active_award_id IS
NULL THEN NULL ELSE true END) STORED`; CHECK `(status = 'awarded') =
(active_award_id IS NOT NULL)`; FK `(active_award_id, id, active_award_flag)
→ rfq_awards(id, rfq_id, active)` with no referential actions (MATCH SIMPLE:
not checked while the pointer is NULL). Verified on 16.16: a pointer to
another RFQ's award, a pointer to an ended award, ending an award that is
still pointed to, and a second active award are all refused; clearing the
pointer and then ending the award succeeds; `ON UPDATE CASCADE` on this key
is rejected by PostgreSQL. Write order when an award ends: clear the pointer
and set `status = 'closed'` on the RFQ, then change the award's status.
Fallback if a later PostgreSQL version changes this behaviour: an FK
`(active_award_id, id) → rfq_awards(id, rfq_id)` plus a trigger requiring the
award to be active (DB-19 covers either form).

**`orders`**

| Column | Type | Rules |
|---|---|---|
| id | uuid | PK |
| number | bigint | identity, unique (PD5-36) |
| award_id | uuid | **UNIQUE** (INV-14) |
| rfq_id, buyer_org_id, factory_org_id | uuid | FK `(award_id, rfq_id, buyer_org_id, factory_org_id) → rfq_awards(id, rfq_id, buyer_org_id, factory_org_id)` RESTRICT |
| revision_id | uuid | FK `→ quotation_revisions` RESTRICT |
| status | text(24) | CHECK `IN ('pending_confirmation','confirmed','in_progress','completed','cancelled','declined')` |
| version | integer | > 0 |
| awarded_by | uuid | FK users SET NULL |
| *agreed values* | | immutable copies (INV-15): `rfq_number`, `rfq_title`, `buyer_name`, `factory_name`, `currency`, `items_subtotal`, `charges_total`, `vat_treatment`, `tax_rate_percent`, `tax_amount`, `total`, `payment_terms`, `deposit_percent`, `net_days`, `payment_note`, `delivery_method`, `delivery_days`, `delivery_governorate_label`, `delivery_address`, `target_delivery_date`, `valid_until`, `commercial_notes`, `rfq_item_count` (smallint), `excluded_items` (jsonb array of `{rfq_item_id, position, name, quantity, unit}` for the RFQ items the awarded revision does not quote, CHECK array; empty for a complete quotation; PD5-54), `snapshot_version` (smallint = 1), `snapshot_sha256` char(64) |
| confirmed_at, started_at, completed_at, ended_at | ts | per-status CHECKs (INV-17): `confirmed_at` iff reached `confirmed`; `started_at` iff reached `in_progress`; `completed_at` iff `completed`; `ended_at` iff `cancelled` or `declined` |
| ended_from | text(24) | CHECK `IN ('pending_confirmation','confirmed','in_progress')`; required iff `cancelled` or `declined`; `declined` only from `pending_confirmation` |
| end_reason | text(32) | `declined` → `('capacity','price_or_terms','specification','other')`; `cancelled` → `('buyer_changed_plans','factory_unable','payment_not_received','delivery_delayed','terms_dispute','duplicate','other')`; required iff ended |
| end_note | text(1000) | required when the reason is `other`, and for every cancellation with `ended_from IN ('confirmed','in_progress')` (PD5-29) |
| ended_by | uuid | FK users SET NULL |
| completion_requested_at, completion_requested_by | ts, uuid | PD5-50: set once (never cleared) by O10 while the status is `confirmed` or `in_progress`; FK users SET NULL |
| created_at, updated_at | ts | |

Indexes: `(buyer_org_id, created_at DESC, id DESC)`,
`(factory_org_id, created_at DESC, id DESC)`, `(status)`.

**`order_items`**: PK `(order_id, position)`; copies: `name`,
`packaging_type_label`, `product_type_label`, `material_label`,
`printing_method_label`, `finish_labels text[]`, `length_mm`, `width_mm`,
`height_mm`, `colors_count`, `quality_requirements`, `item_notes`,
`attributes jsonb` (CHECK `jsonb_typeof(attributes) = 'array'`, size ≤ 8 KiB),
`requested_quantity`, `requested_unit`, `offered_quantity`, `offered_unit`,
`unit_price`, `line_total` (same CHECK as quotation lines), `moq`,
`lead_days`, `deviates`, `deviation_note`, `line_notes`, `rfq_item_id`
(reference only, no FK).

**`order_charges`**: PK `(order_id, position)`; `kind`, `description`, `amount`.

**`order_documents`**: PK `(order_id, file_id)`; `owner_org_id`; `source`
CHECK `IN ('rfq','quotation')`; FK `(file_id, owner_org_id) → files(id,
organization_id)` RESTRICT; the owner is the order's buyer for `rfq` and its
factory for `quotation` (creating service; then immutable).

**`order_events`**: `id`; `order_id` FK RESTRICT; `seq` smallint,
`UNIQUE (order_id, seq)`; `kind` CHECK `IN ('transition','completion_requested')`;
`from_status` nullable (NULL for creation), `to_status`, CHECK `kind =
'transition' OR from_status = to_status`; `actor_user_id`, `actor_org_id`; `reason`, `note`; `occurred_at`
default `clock_timestamp()`. Append-only trigger (the `audit_events`
pattern) rejecting UPDATE, DELETE and TRUNCATE (INV-16).

Triggers: `orders_agreed_immutable` BEFORE UPDATE on `orders`: raise if any
agreed value, party, `award_id` or `revision_id` changes, if the status
change is not one of O2–O8, or if `completion_requested_at` changes other than
once from NULL while the status stays `confirmed` or `in_progress` (O10); `order_children_immutable` BEFORE UPDATE/DELETE
on items, charges and documents: always raise (rows are inserted once, in the
award transaction).

### 2.4 Step 5.4 (migration M5.4)

No new tables. Extends the audit-metadata CHECK (the database mirrors
`ALLOWED_METADATA`) with `order.confirmed`, `order.declined`, `order.started`,
`order.completed`, `order.cancelled`, `order.completion_requested` and the
`rfq.closed` reason `award_ended`.

### 2.5 Step 5.5 (migration M5.5)

No new tables. Extends the audit-metadata CHECK with `staff.sourcing_viewed`
and `staff.sourcing_file_downloaded` (metadata `view`, `reason`; identifiers
only, PD5-14, PD5-56). Adds `idempotency_keys.response_purged_at ts` (nullable;
PD5-55 tombstone): the cleanup job sets `response_body = NULL` and
`response_purged_at` instead of deleting the row (PD5-55, approved). The
permanent tombstone keeps only the existing `id`, `scope` (user ID), `key`,
`request_hash`, `status_code`, `created_at`, `updated_at` and the new
`response_purged_at`: the minimum that refuses re-execution and detects a
reused key with another body. Privacy rationale: decisions section 6.

### 2.6 Reminder fix (migration `d6a4c8e2f5b1`)

**`rfq_reminder_deliveries`**: the delivery ledger of deadline reminders
(architecture section 6).

| Column | Type | Rule |
|---|---|---|
| `invitation_id` | uuid | primary key part; FK `rfq_invitations.id` ON DELETE CASCADE |
| `deadline` | timestamptz | primary key part: the RFQ's `quote_deadline` value the reminder was for |
| `delivered_at` | timestamptz | NOT NULL, default `now()` |
| `job_id` | uuid | nullable, no FK (the job row may be deleted by retention); the send job that recorded it |

Primary key `pk_rfq_reminder_deliveries (invitation_id, deadline)`: one
reminder per invitation and deadline value. The send job inserts the row
with `ON CONFLICT DO NOTHING` in the same transaction as the notification
and email messages and creates them only if the insert returned a row. An
extension writes a new deadline value, so it allows one new reminder.

## 3. Money (PD5-25, PD5-26, PD5-42)

- Database: amounts `NUMERIC(14,2)` (up to 999,999,999,999.99), unit prices `NUMERIC(14,4)`, quantities `NUMERIC(14,3)`, rates `NUMERIC(5,2)`.
- Python: `decimal.Decimal` everywhere; Pydantic `Decimal` fields with `max_digits` and `decimal_places`; JSON carries money as **strings**; the frontend formats strings and never computes authoritative values.
- Rounding: `line_total = (offered_quantity × unit_price).quantize(0.01, ROUND_HALF_UP)`; `items_subtotal = Σ line_total`; `charges_total = Σ amount`; `tax_amount = ((items_subtotal + charges_total) × rate / 100).quantize(0.01, ROUND_HALF_UP)`; `total = items_subtotal + charges_total + tax_amount`. PostgreSQL `round(numeric, 2)` rounds half away from zero, which equals half up for the non-negative values allowed (verified: 2.345→2.35, 0.125→0.13, 1.005→1.01); the CHECKs re-verify the same rule (U-03).
- Prices and charges exclude VAT (PD5-42); charges are one-time amounts; VAT, when `vat_added`, applies to items plus charges; `no_vat` means rate 0 and no VAT amount. No other tax is modelled.
- Overflow: `NUMERIC(14,2)` refuses values ≥ 10^12 (verified: `numeric field overflow`); the service refuses any computed line, subtotal, charge total, VAT or total that would reach 10^12 with 422 `amount_too_large` before writing.
- MOQ is informational, in the line's offered unit, and ≤ the offered quantity; quantities are never converted between units; the comparison never adds values of different units or currencies.
- Partial quotations (PD5-20): an omitted RFQ item has **no line**; it contributes nothing to `items_subtotal`, is never stored or shown as a zero-priced line, and the comparison reports coverage instead of inventing a value.
- The comparison shows totals excluding and including VAT side by side (PD5-42); the VAT treatment and rate are the factory's statement, stored separately from prices, never verified by Packly.

## 4. Invariants

| ID | Invariant | Enforced by | Test |
|---|---|---|---|
| INV-01 | RFQ status and per-status fields consistent (including close and cancel fields) | CHECKs | DB-01 |
| INV-02 | Children carry the same tenant as their parent | composite FKs | DB-02 |
| INV-03 | Published RFQs frozen (deadline may only grow); only drafts deleted; cancelled RFQs unchangeable | triggers | DB-03 |
| INV-04 | One active invitation per RFQ and factory | partial unique | DB-04, C-04 |
| INV-05 | Buyer side is a buyer organization, factory side a factory organization | typed composite FKs | DB-05 |
| INV-06 | Quotation matches its invitation; one per invitation | composite FK, unique | DB-06 |
| INV-07 | ≤ 1 draft and ≤ 1 submitted revision per quotation; unique numbers | partial uniques | DB-07, C-05 |
| INV-08 | Submitted revisions and their children immutable | triggers | DB-08 |
| INV-09 | Line and revision arithmetic | CHECKs, submit trigger | DB-09, U-03 |
| INV-10 | Currency `EGP` and equal to the RFQ's | CHECK, composite FK | DB-10 |
| INV-11 | Lines reference distinct items of the same RFQ; at least one line and deviation-consistent at submit | composite FK, primary key, submit trigger | DB-11 |
| INV-12 | One active award per RFQ; a quotation awarded at most once | partial unique, unique | DB-12, C-01 |
| INV-13 | An award names a submitted revision of the same RFQ and factory, on a closed RFQ | composite FK, insert trigger | DB-13 |
| INV-14 | One order per award; same parties | unique, composite FK | DB-14, C-06 |
| INV-15 | Agreed order values never change; only O2–O8 status changes | trigger | DB-15 |
| INV-16 | Order history append-only, unique sequence | trigger, unique | DB-16 |
| INV-17 | Order status and per-status fields consistent (including `ended_from`, end note rules and the one-time completion request) | CHECKs, trigger | DB-17 |
| INV-18 | Attachments reference the owning organization's files; referenced files cannot be deleted | composite FKs RESTRICT, `DELETE_HOOKS` | DB-18, S-07 |
| INV-19 | RFQ `awarded` ⇔ it points to its own active award | CHECK, generated-column composite FK | DB-19 |
| INV-20 | Money non-negative, quantities positive, rates in range | CHECKs | DB-20 |
| INV-21 | Every submitted revision was submitted while its RFQ was `published` and before its deadline by the database clock | submit trigger | DB-21, C-11 |

Rules only the service enforces (each with a service test): verification
and conflict of interest at invitation and award, listing at invitation only; role per action;
attachment file purpose and scan state; validity at submission and award;
the buyer visibility rule (current and superseded revisions of submitted
quotations and previously submitted revisions of withdrawn quotations, never
drafts); staff read-only access and
its audit; the order transition table (events' `from_status` equals
the previous `to_status`, also re-checked by `orders_agreed_immutable`).

## 5. Snapshot (PD5-18)

The award transaction builds `orders.snapshot.AgreedTerms` from the locked
revision, its lines and charges, the RFQ and its items (vocabulary labels
resolved **at award time**; RFQ items without a line go to `excluded_items`) and the parties' names, writes the typed columns
and computes `snapshot_sha256` = SHA-256 of the canonical JSON (sorted keys,
decimals as strings, dates ISO 8601, `snapshot_version` 1) of exactly those
values. U-07 rebuilds the canonical JSON from the stored columns and compares
the hash; later changes to vocabulary labels, names, the RFQ or new revisions
never change the order (DB-15, I-ORD-05).

## 6. Migrations and rollback

| Migration | Step | Content | Downgrade |
|---|---|---|---|
| M5.1 | 5.1 | `organizations UNIQUE (id, type)` (if absent), files purpose `rfq`, RFQ tables and triggers, audit CHECK for `rfq.created`, `rfq.published`, `rfq.deadline_extended`, `rfq.closed` (`manual`, `deadline`), `rfq.cancelled` | refuses (`MigrationBlockedError`) when any `rfqs` row or `rfq` file exists; otherwise drops in reverse |
| M5.2 | 5.2 | files purpose `quotation`, `factories.rfq_listing`, invitation and quotation tables and triggers, audit CHECK for `rfq.invitation_*` (`rfq.invitation_revoked` with `reason`), `rfq.attachment_viewed`, `quotation.submitted`, `quotation.withdrawn` (`reason`), `factory.rfq_listing_changed` | refuses when any invitation or `quotation` file exists, or any factory is listed |
| M5.3 | 5.3 | awards, `rfqs.active_award_id` and pointer, order tables and triggers, audit CHECK for `award.created`, `quotation.attachment_viewed`, `order.document_viewed` | refuses when any award exists |
| M5.4 | 5.4 | audit CHECK for the order transitions, `order.completion_requested` and `rfq.closed` reason `award_ended` (section 2.4) | refuses while such audit rows exist |
| M5.5 | 5.5 | audit CHECK for `staff.sourcing_*`; `idempotency_keys.response_purged_at` (section 2.5) | refuses while staff audit rows or purged keys exist |
| M5.6 | reminder fix | `rfq_reminder_deliveries` (section 2.6) | refuses (`MigrationBlockedError`, and the offline guard SQL) while any delivery is recorded |

Chain (linear, one head): `d5e1a7c3f9b4` (Phase 4 head on `main`) →
`e7b3d9f1a2c5` (M5.1) → `f2a6c8e4b1d7` (M5.2) → `b7d3f5a9c2e8` (M5.3) →
`c4e8a2f6d1b9` (M5.4) → `e9b3d7a5c2f8` (M5.5) → **`d6a4c8e2f5b1` (M5.6,
head)**.

Rules as Phases 2–4: one transaction per migration; `upgrade head →
downgrade base → upgrade head` and `alembic check` on an empty database in
CI; offline SQL renders; no backfill (all tables new); production rollback
after real data exists is **restore from backup**, rehearsed on staging
(Phase 4 P8).

## 7. Index and query notes

Lists use the keyset cursor `(created_at DESC, id DESC)` with the
organization column first. The closing job uses the partial deadline index.
The comparison reads at most 30 quotations × 50 lines; no extra index beyond
primary keys and `(rfq_id, status)`.
