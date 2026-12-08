# Phase 4: Factory self-service — architecture, database and API design

Stage: **4B (implementation authorized 2026-12-08).** Requirements IDs (`R-xxx`), transitions (`T1–T11`),
product decisions (`PD-n`) and technical decisions (`TD-n`) are those of
[phase-4-requirements.md](phase-4-requirements.md) and the
[implementation plan](phase-4-implementation-plan.md). **[verified]** =
checked against `main`; **[assumption]** = not checked.

## 1. Principles

- Keep the modular monolith: one FastAPI app, PostgreSQL 16 (CI image
  `pgvector/pgvector:pg16` [verified]), Redis, one worker. The only new
  runtime component is the scanner (section 8).
- One set of rules per table. `factories` and `capabilities` stay in
  `packly.modules.catalog`. The factory routes and the staff routes call the
  same service functions.
- Reuse what exists: `OrgAccess`/`StaffAccess` (outsider 404, role too low
  403 [verified]), idempotency keys, cursor pagination (`Page[T]`,
  `after`/`limit`), `AppError` codes, `core/audit.py` (per-action metadata
  key sets [verified]), notifications `KINDS`, Phase 3 files and jobs,
  `require_quota`.
- **Invariants are enforced by the database where possible**, by one service
  boundary otherwise, and checked by tests. Background reconciliation is
  optional defence in depth.
- PostgreSQL structured data is the source of truth (section 11).

## 2. Modules

```
modules/catalog/                 (existing) factories, capabilities
  vocabulary/                    NEW: vocabulary_values, legacy archive, mapping, admin routes
  factory_router.py              NEW: /v1/organizations/{org_id}/factory...
  router.py                      existing staff routes (same paths), now audited
modules/verification/            NEW: requests, request documents, grants, transitions, routes
modules/files/                   (existing) + purpose, scanning pipeline (Scanner interface)
modules/identity/                (existing) OrgContext gains org_type; legacy switch buyer-only;
                                 "verified" removed from update_organization's allowed fields
modules/notifications/           (existing) + verification kinds
```

Dependencies (no cycles): `verification → catalog → identity → core`;
`verification → files → core`; `verification → notifications`.

## 3. Data model

### 3.1 Vocabulary (TD-1, TD-2, TD-3)

One table for every business list, with typed references enforced by
composite foreign keys.

```
vocabulary_values
  id uuid PK, list varchar(20) NOT NULL, code varchar(40) NOT NULL,
  label_ar varchar(80) NOT NULL, label_en varchar(80) NULL,
  parent_id uuid NULL, parent_list varchar(20) NULL,
  active boolean NOT NULL DEFAULT true, sort_order smallint NOT NULL DEFAULT 0,
  version int NOT NULL DEFAULT 1, created_by, updated_by, timestamps
  CHECK (list IN ('governorate','packaging_type','product_type','material',
                  'printing_method','finish','service'))
  CHECK (code ~ '^[a-z0-9_]+$')
  CHECK ((list = 'product_type') = (parent_id IS NOT NULL))
  CHECK (parent_id IS NULL OR parent_list = 'packaging_type')
  UNIQUE (list, code)
  UNIQUE (id, list)                         -- target for typed references
  UNIQUE (id, parent_id)                    -- target for "product type of this packaging type"
  FK (parent_id, parent_list) -> vocabulary_values (id, list) ON DELETE RESTRICT
  UNIQUE (list, lower(label_ar))            -- unique index
```

Typed reference pattern: a referencing table stores the value id plus a
constant list column, for example `governorate_list varchar(20) NOT NULL
DEFAULT 'governorate' CHECK (governorate_list = 'governorate')`, and
`FK (governorate_id, governorate_list) -> vocabulary_values (id, list)`. A
material slot therefore cannot point at a printing method, and the database
proves it.

Rules:
- `code` is immutable (the service refuses changes; a test covers it).
- There is no delete route, and every FK is `ON DELETE RESTRICT`.
- Governorate rows are seeded by migration; the service refuses writes to
  `list = 'governorate'`.
- Deactivation sets `active = false` (section 5.4).
- Units (`moq_unit`, `lead_time_unit`) are code enums mirrored by DB CHECKs
  (TD-3). Their values are PD-12.

`catalog_legacy_values` (archive, TD-10): `id`, `source_table`, `row_id`,
`source_column`, `original_text`, `result` (`exact | alias | unmatched`),
`matched_value_id` NULL, `migrated_at`. Rows are written once by the
migration and never updated. Manual mapping goes to
`catalog_legacy_mappings(archive_id PK FK, value_id FK typed, mapped_by,
mapped_at)`, audited `vocabulary.legacy_mapped`.

### 3.2 Catalog changes

`factories`:

| Column | Change |
|---|---|
| `org_id` | existing unique, nullable; the service check for factory-type orgs stays [verified `_ensure_org_linkable`]; no trigger (TD-5) |
| `governorate_id` + `governorate_list` | NEW typed FK, nullable until mapped; the old free-text column `governorate` is dropped after archiving (TD-10) |
| `city` varchar(80), `address` varchar(200) | NEW, nullable |
| `description` varchar(2000), `established_year` smallint, `workforce_band` varchar(20) CHECK in a fixed list | NEW, nullable |
| `coverage_all` boolean default false | NEW |
| `version` int default 1, `updated_by` | NEW (TD-4) |
| `name`, `wa_phone`, `kind`, `active`, `response_rate`, `avg_reply_min` | unchanged; the last three stay staff-only |

Join table `factory_values(factory_id FK CASCADE, value_id, list)` with
`CHECK (list IN ('governorate','service'))`, typed FK `(value_id, list)`, PK
`(factory_id, value_id)`. It holds coverage governorates and services.

`capabilities`:
- NEW: `packaging_type_id` + list column, typed FK, nullable until mapped;
  `product_type_id` NULL, with
  `FK (product_type_id, packaging_type_id) -> vocabulary_values (id, parent_id)`.
- NEW: `moq_unit` (CHECK, PD-12), `lead_time_unit` (CHECK; `lead_days` stays
  the normalised value), `size_min_mm`/`size_max_mm` (CHECK > 0, min ≤ max),
  `sort_order`, `version`, `content_updated_at`, `needs_mapping` boolean.
- Join table `capability_values(capability_id FK CASCADE, value_id, list)`
  with `CHECK (list IN ('material','printing_method','finish'))` and a typed
  FK.
- The free-text `product_type`, `materials` and `printing` columns are
  dropped after archiving. The GIN indexes on the arrays go with them.
- `embedding vector(1024)` stays unused.

### 3.3 Verification and the grant invariant (TD-6, TD-7)

```
verification_requests
  id, organization_id FK organizations,
  kind varchar(10) CHECK (kind IN ('review','re_review')),
  status varchar(20) CHECK (status IN ('submitted','approved','changes_requested','rejected','withdrawn')),
  submitted_by, submitted_at, decided_by NULL, decided_at NULL,
  reason_codes varchar(40)[] NOT NULL DEFAULT '{}', staff_note varchar(1000) NULL,
  internal_note varchar(1000) NULL, profile_snapshot jsonb NOT NULL, version int,
  event_seq int NULL                                  -- set by a decision (display precedence)
  CHECK ((status IN ('approved','changes_requested','rejected')) = (decided_at IS NOT NULL))
  CHECK (status NOT IN ('changes_requested','rejected') OR cardinality(reason_codes) > 0)
  CHECK (NOT (kind = 're_review' AND status = 'changes_requested'))   -- only if PD-7 adopts the recommendation
  UNIQUE (id, organization_id)
  UNIQUE (organization_id) WHERE status = 'submitted'                 -- one open request
  CHECK ((status IN ('approved','changes_requested','rejected')) = (event_seq IS NOT NULL))
  UNIQUE (organization_id, event_seq) WHERE event_seq IS NOT NULL

verification_request_documents
  request_id, organization_id, file_id, document_type (enum, PD-2),
  review_status ('pending','accepted','needs_changes'), review_reason NULL
  PK (request_id, file_id)
  FK (request_id, organization_id) -> verification_requests (id, organization_id) ON DELETE CASCADE
  FK (file_id, organization_id)    -> files (id, organization_id) ON DELETE RESTRICT
  (needs UNIQUE (id, organization_id) on files, added in Step 4.3)

verification_grants
  id, organization_id FK organizations,
  kind varchar(10) CHECK (kind IN ('review','override','migrated')),
  request_id NULL, granted_by NULL, granted_at,
  active boolean NOT NULL DEFAULT true,
  revoked_at NULL, revoked_by NULL, revoke_reason varchar(40) NULL, note varchar(1000) NULL,
  granted_seq int NOT NULL, revoked_seq int NULL, revoked_by_request_id NULL
  CHECK (revoked_seq IS NULL OR revoked_by_request_id IS NULL)   -- T9 is one event
  CHECK (active OR revoked_seq IS NOT NULL OR revoked_by_request_id IS NOT NULL)
  CHECK (revoked_by_request_id IS NULL OR NOT active)
  CHECK (revoked_seq IS NULL OR revoked_seq > granted_seq)
  UNIQUE (organization_id, granted_seq)
  UNIQUE (organization_id, revoked_seq) WHERE revoked_seq IS NOT NULL
  FK (revoked_by_request_id, organization_id) -> verification_requests (id, organization_id)
  CHECK (active = (revoked_at IS NULL))
  CHECK ((kind = 'review') = (request_id IS NOT NULL))
  CHECK (kind <> 'override' OR note IS NOT NULL)
  CHECK (active OR revoke_reason IS NOT NULL)
  UNIQUE (id, organization_id, active)                -- plain unique constraint: a valid FK target
  UNIQUE (organization_id) WHERE active               -- at most one active grant
  FK (request_id, organization_id) -> verification_requests (id, organization_id)

organizations (existing `verified boolean NOT NULL` kept, plus:)
  verification_grant_id uuid NULL,
  verification_seq int NOT NULL DEFAULT 0 CHECK (verification_seq >= 0)   -- per-org event counter
  CHECK (type <> 'factory' OR verified = (verification_grant_id IS NOT NULL))
  CHECK (type = 'factory' OR verification_grant_id IS NULL)
  FK (verification_grant_id, id, verified)
     -> verification_grants (id, organization_id, active)   -- MATCH SIMPLE, NO ACTION
```

**Why this holds, including against direct SQL.** PostgreSQL facts used
[verified, PostgreSQL 16 docs]: with `MATCH SIMPLE` a foreign key is not
checked when any of its columns is NULL; FK targets must be a unique
constraint or a non-partial unique index; updating a referenced key that is
still referenced fails under `NO ACTION`.

| Attempt (direct SQL or a code bug) | Result |
|---|---|
| Set a factory `verified = true` with no grant pointer | first CHECK fails |
| Set a pointer but `verified = false` | first CHECK fails |
| Point at another org's grant | FK fails (`organization_id` part) |
| Point at a revoked grant | FK fails (`active` must be true) |
| Revoke a grant (`active = false`, `revoked_at` set) while an org points at it | FK fails on the referenced key change |
| Set `revoked_at` without `active = false`, or the reverse | grant CHECK fails |
| Two active grants for one org | partial unique index fails |
| Delete a referenced grant | FK fails |
| Give a buyer or staff org a pointer | second CHECK fails |
| Change a factory org to another type | not possible: `type` cannot be updated by any API [verified], and the CHECKs would fail anyway |

What the database does not prove: that a `review` grant's request is in
status `approved`. That is the service guard in T4. Tests assert that a
decided request never changes, and an optional reconciliation query (TD-12)
reports any mismatch.

**Buyers.** `verified` stays a plain admin flag with a NULL pointer. The
CHECKs apply only to factory orgs, so the legacy switch keeps working for
buyers.

**Transaction order** (all within one transaction; the organization row is
locked first with `SELECT ... FOR UPDATE`). Every event also allocates the
next sequence value (section 3.6). Every staff action first runs the
conflict-of-interest check (TD-16) after the lock.

- T4 approve: guarded update of the request
  (`status = 'submitted' AND kind = 'review'`) → insert the grant →
  `UPDATE organizations SET verification_grant_id = :g, verified = true` →
  audit → enqueue notifications.
- T8 approve re-review: guarded request update only; the grant is unchanged.
- T9 reject re-review (if PD-7 revokes): guarded request update to
  `rejected` (with `event_seq`) → then the revoke sequence below, with
  `revoked_by_request_id` set and `revoked_seq` NULL (one event).
- T10 revoke (and the revoke part of T9): `UPDATE organizations SET
  verification_grant_id = NULL, verified = false` → `UPDATE
  verification_grants SET active = false, revoked_at = now(), ...` → for T10
  only, set an open `re_review` to `withdrawn` (`decided_by` NULL; the audit
  row records the system) → audit → notifications. Clearing the pointer
  first is required by the FK; the constraint is not deferrable.
- T11 override: requires no active grant and no open request → insert the
  grant → set the pointer.
- Migration M4: for each factory with `verified = true`, insert a `migrated`
  grant (`granted_seq = 1`, org `verification_seq = 1`) and set the pointer,
  **then** add the CHECKs and FK in the same revision.

**Locking (R-LOCK).** The profile update service locks the organization row,
then checks `EXISTS (open request)` before changing a locked field
(`organizations.name` for factory orgs; `factories.name`, `kind`,
`governorate_id`; and `address`/`city` if PD-3 = lock). This shares the lock
with T1, so submit and edit serialize. The check is in the shared catalog
service, so the staff routes (`PATCH /v1/admin/factories/{id}`) are locked
too. Staff edits of locked fields, and `org_id` changes, on a factory with
an active grant follow PD-24 (recommended: 409 `verification_field_locked`). `PATCH /v1/organizations/{id}` (org name) gets the same check for
factory orgs.

**Re-review documents.** A `re_review` created by T7 copies the document
rows of the latest approved request with `review_status = 'pending'`. A
`migrated` or `override` grant has no approved request; what such a
re-review requires (no documents, the full PD-2 set, or a prior backfill)
is PD-22, and it also decides the T8 guard for a request with no attached
documents. A `re_review` submitted by the owner
(T1) carries the documents the owner attaches. T8 requires every document
attached to the request to be accepted.

**T7 actor and limits.** The profile `PUT` route stays `member`. A
locked-field change on a verified factory additionally requires the role
PD-18 allows (recommended owner; otherwise 403
`verification_owner_required`). The PD-23 limits are checked under the org
lock. With a request open, the change is 409 `verification_field_locked`.

**Display state and event sequence:** section 3.6.

**Snapshot.** `profile_snapshot` is built server-side from an allow-list of
fields when the request is created. Because locked fields cannot change
while the request is open, no staleness tracking is needed.

### 3.4 Files

- NEW: `UNIQUE (id, organization_id)`.
- NEW: `purpose varchar(20) NOT NULL DEFAULT 'general'`,
  `CHECK (purpose IN ('general','gallery','verification'))`.
- NEW: `scanned_at timestamptz NULL`, `scan_engine varchar(80) NULL`.
- A file referenced by a request cannot be deleted: the API checks this
  (409 `verification_document_locked`) and the FK uses `RESTRICT`. The purge
  job skips referenced files.
- Gallery membership: `factory_gallery(factory_id, organization_id,
  file_id, position)` with FK `(file_id, organization_id)` and
  `purpose = 'gallery'` checked by the service. Images only.

### 3.5 Audit actions (new)

- Catalog: `factory.profile_created`, `factory.profile_updated`,
  `factory.linked`, `factory.unlinked`, `capability.created`,
  `capability.updated`, `capability.deleted`; key sets in section 4.5.
- Vocabulary: `vocabulary.created`, `vocabulary.updated`,
  `vocabulary.deactivated`, `vocabulary.reactivated`,
  `vocabulary.legacy_mapped`.
- Verification: `verification.submitted`, `verification.withdrawn`,
  `verification.document_reviewed`, `verification.document_viewed`,
  `verification.approved`, `verification.changes_requested`,
  `verification.rejected`, `verification.revoked`,
  `verification.override_granted`.
- Files: `file.scan_rejected`.

Each action registers its metadata keys, which are ids, codes, kinds and
field names only. Vocabulary updates also record the old and new labels
(reference data, not personal data). The existing staff catalog writes become
audited. Every action is added to the audit CHECK in a per-step revision.

### 3.6 Event sequence (TD-14, TD-18)

**Events** take a value: T4, T5, T6, T8, T9 (one value for the rejection and
its revocation), T10, T11, the M4 `migrated` grant, and the system
revocation of PD-24 (b) if chosen. **Not events:** T1, T2, T3, the save part
of T7, the system withdrawal inside T10, profile and capability edits.

**Allocation (atomic).** Inside the transition's transaction, after
`SELECT ... FROM organizations WHERE id = :org FOR UPDATE`:
`UPDATE organizations SET verification_seq = verification_seq + 1
WHERE id = :org RETURNING verification_seq`. The value is written to the
event row in the same transaction. A PostgreSQL `SEQUENCE` is not used:
sequence values are not rolled back and are not per organization.

**Locking.** The organization row is the first lock in every path that
changes verification or locked data: T1–T11, locked-field edits on factory
and staff routes, staff link/unlink (section 4.5), and the legacy switch
(`lock_tenant` [verified]). Waits are bounded by the existing
`DB_LOCK_TIMEOUT_MS` (default 5000 [verified, `core/config.py`]); a lock
timeout aborts the transaction and nothing is written.

**Transaction boundary and rollback.** Allocation, the event row, the grant
pointer, audit rows and enqueued notifications are in one transaction. A
failure anywhere rolls all of them back, including the counter, so a failed
attempt leaves no value and no gap (gaps would be harmless; only order is
used).

**T9 (reject re-review, PD-7 a):** lock → allocate n → guarded update of the
request to `rejected`, `event_seq = n` → clear the pointer, `verified =
false` → grant `active = false`, `revoked_at`, `revoked_by_request_id =
request id`, `revoked_seq` NULL → audit `verification.rejected` and
`verification.revoked` → notifications.

**T10 (independent revocation):** lock → allocate n → clear the pointer →
grant `active = false`, `revoked_seq = n` → an open `re_review` becomes
`withdrawn` with `event_seq` NULL → audit → notifications.

**Concurrency.**
- T9 ∥ T10 on one grant: serialized by the lock; the second finds the
  request decided or the grant inactive → 409, and allocates nothing.
- Two decisions: the guarded update lets one win; the other gets 409.
- Decision ∥ profile edit: the edit waits for the lock, then sees the
  current request; locked fields → 409; unlocked edits never allocate.
- T1 ∥ T7: serialized; the one-open-request index is the final guard.

**Integrity.** Per-table uniqueness is enforced by the unique indexes in
3.3; values only grow (`revoked_seq > granted_seq`; decided requests have a
value). That a request and a grant never share a value is guaranteed by
allocation under the lock, not by a constraint; a test covers it and the
optional reconciliation query (TD-12) reports duplicates and values above
`verification_seq`.

**Display-state precedence (deterministic).**
1. open `review` request → `under_review`;
2. active grant and open `re_review` → `verified_re_review`;
3. active grant → `verified`;
4. otherwise the highest value among the org's `event_seq`, `granted_seq`
   and `revoked_seq`: a `revoked_seq` → `revoked`; a `changes_requested`
   request → `action_needed`; a `rejected` request (including T9) →
   `rejected`;
5. no value → `unverified`.

A grant revoked by T9 has no `revoked_seq`, so its rejecting request is the
latest event. M4 gives each migrated grant `granted_seq = 1` and sets
`verification_seq = 1`.

## 4. API

Bodies use `StrictIn` (`extra="forbid"`); errors use `AppError {code,
message}`. Every API change regenerates `openapi.json` and `schema.d.ts`.

### 4.1 Factory routes

Access through `FactoryOrgAccess(min_role)`, which is `OrgAccess` plus
`org_type == factory`. `OrgContext` gains `org_type`; `OrgAccess` already
reads the type [verified]. Other org types get 404.

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/v1/organizations/{org_id}/factory` | viewer | 404 `factory_profile_missing` before setup |
| PUT | same | member | create or update; body carries `version` (TD-4); a locked field during an open request → 409 `verification_field_locked`; a locked field on a verified factory → T7 (actor PD-18, else 403 `verification_owner_required`; limits PD-23; evidence PD-22) |
| GET | `/v1/organizations/{org_id}/factory/overview` | viewer | dashboard data: completeness items, documents per type, capabilities summary, actions, `ready_to_submit` |
| GET / POST | `/v1/organizations/{org_id}/factory/capabilities` | viewer / member | `Page`; POST takes `Idempotency-Key`; limit PD-15 → 409 `capability_limit_reached` |
| PATCH / DELETE | `.../capabilities/{id}` | member | `version` in body; a cross-org id → 404 |
| GET / PUT | `/v1/organizations/{org_id}/factory/gallery` | viewer / member | ordered file ids; own org, active, images, `purpose = gallery` |
| GET | `/v1/organizations/{org_id}/verification` | viewer | display state, active grant (date, kind), latest request, documents, factory-visible note (PD-9) |
| GET | `/v1/organizations/{org_id}/verification/requests` | viewer | history, newest first; no internal note, no staff identities |
| POST | `/v1/organizations/{org_id}/verification/requests` | owner (PD-18) | T1; kind is set by the server (`review` without an active grant, `re_review` with one); `{documents:[{file_id, document_type}]}`, `Idempotency-Key`; 409 `verification_already_open`, 422 `verification_incomplete`, 409 `verification_cooldown` (PD-4), 422 `verification_document_not_replaced`, 409 `file_not_scanned` |
| POST | `.../verification/requests/{id}/withdraw` | owner | T2 |
| GET | `/v1/vocabulary` | any signed-in user | every list with labels and `active`; the unit enums; short `Cache-Control` |

Uploads keep using `POST /v1/organizations/{org_id}/files`, plus an optional
`X-File-Purpose` header.

### 4.2 Staff routes

| Method | Path | Role | Notes |
|---|---|---|---|
| GET | `/v1/admin/verification/requests` | staff viewer | filters `status`, `kind`; open oldest first |
| GET | `/v1/admin/verification/requests/{id}` | staff viewer | snapshot, current profile, documents, history, grants (no gallery: staff have no gallery access in Phase 4) |
| GET | `.../requests/{id}/documents/{file_id}/content` | staff viewer | only files linked to the request; Phase 3 download headers; audited |
| PUT | `.../requests/{id}/documents/{file_id}/review` | staff member (PD-10) | T3 |
| POST | `.../requests/{id}/decision` | staff member (PD-10) | `{decision: approve\|request_changes\|reject, reason_codes, staff_note, internal_note, version}` |
| POST | `/v1/admin/organizations/{org_id}/verification/revoke` | staff member | T10 |
| POST | `/v1/admin/organizations/{org_id}/verification/override` | staff owner | T11; note required |
| PUT | `/v1/admin/organizations/{org_id}/verification` | staff member | buyer orgs only; factory → 409 `verification_workflow_required`; `deprecated: true` |
| GET / POST | `/v1/admin/vocabulary/{list}` | read: staff viewer; write: PD-14 | create value |
| PATCH | `/v1/admin/vocabulary/{list}/{id}` | PD-14 | labels, order, `active`, `version`; a code change → 422 |
| GET | `/v1/admin/vocabulary/unmapped` | staff viewer | archive rows that are unmatched or not yet mapped |
| POST | `/v1/admin/vocabulary/unmapped/{archive_id}/map` | PD-14 | `{value_id}`: applies the mapping to the source row, audited |
| existing | `POST /v1/admin/factories`, `PATCH /v1/admin/factories/{id}`, `POST /v1/admin/factories/{id}/capabilities`, `PATCH /v1/admin/capabilities/{id}` | read: staff viewer; write: staff member | values are now codes (section 10); writes audited; locked fields and `org_id` on verified factories per PD-24 |

**Existing staff catalog authorization [verified in
`modules/catalog/router.py` and `modules/catalog/deps.py`].** Reads (`GET
/v1/admin/factories`, `GET /v1/admin/factories/{id}`) use `StaffReader`
(`StaffAccess(viewer)`). All four writes (create factory, update factory,
add capability, update capability) use `StaffWriter`
(`StaffAccess(member)`); there is no delete route. Verified gaps, all closed
by section 4.5:
- no audit: the catalog module never calls `core.audit.record`;
- `CatalogService.update_factory` reads the factory with a plain `select`
  (no row lock) and takes no organization lock;
- `name`, `kind`, `governorate` and `org_id` of any factory, verified or
  not, can be changed with no verification effect;
- `_ensure_org_linkable` checks existence, `type = factory` and "not linked
  elsewhere" (the last also by `uq_factories_org_id`), but unlink
  (`org_id = null`) runs no check at all;
- no conflict-of-interest check.
Threat T-17 covers these.

### 4.3 Validation

- Text is stripped and bounded; control characters are refused (newlines
  are allowed in description and notes).
- Vocabulary codes are resolved to ids:
  - unknown → 422 `vocabulary_unknown`;
  - inactive for a new selection → 422 `vocabulary_inactive`;
  - a product type outside its packaging type → 422 `vocabulary_mismatch`.
- Arrays are bounded and de-duplicated.
- Numbers: MOQ 1..10^8, lead days 1..3650, sizes 1..10,000 mm.
- Phone: the existing `normalize_phone`. A duplicate → 409 `phone_in_use`
  with no hint about which factory.
- Staff-only fields in a factory body → 422.

### 4.4 Errors (new)

`factory_profile_missing`, `version_mismatch` (409),
`verification_field_locked`, `capability_limit_reached`,
`gallery_limit_reached`, `phone_in_use`, `vocabulary_unknown`,
`vocabulary_inactive`, `vocabulary_mismatch`, `vocabulary_code_taken`,
`verification_incomplete`, `verification_already_open`,
`verification_cooldown`, `verification_state_changed`,
`verification_document_locked`, `verification_document_not_replaced`,
`verification_workflow_required`, `verification_owner_required` (403),
`file_purpose_mismatch`,
`file_not_scanned`, `file_rejected_malware` (422), `conflict_of_interest` (403),
`scanner_unavailable` (503).

### 4.5 Staff catalog writes (mandatory; requirements 8.7; TD-17)

**Authorization.** Staff member or higher (`StaffWriter`, unchanged); a
conflict of interest refuses with 403 `conflict_of_interest` if PD-25 = (a).

**Transaction (one unit of work per request; POST routes commit through the
idempotency record, as today [verified]):**
1. lock the organization rows involved with `FOR UPDATE`: the factory's
   current org and, if `org_id` changes, the new org, in ascending id order
   (deadlock-free with the single-org lock of the transitions);
2. lock the factory row `FOR UPDATE` (capability writes: the owning factory
   row);
3. conflict-of-interest check (PD-25), field rules (requirements 8.7 table),
   link validation (S5);
4. write;
5. audit events (below) with `core.audit.record` in the same session;
6. verification effect per PD-24 (none, refusal, revocation or re-review);
7. commit. Any error rolls back steps 4–6 together (S8).

**Audit events (exact key sets; values are ids, codes and field names).**

| Action | Target | `organization_id` | Metadata keys |
|---|---|---|---|
| `factory.profile_created` | factory | linked org or null | `source` |
| `factory.profile_updated` | factory | linked org or null | `source`, `fields` |
| `factory.linked` | factory | the new org | `source` |
| `factory.unlinked` | factory | the old org | `source` |
| `capability.created` | capability | linked org or null | `source` |
| `capability.updated` | capability | linked org or null | `source`, `fields` |
| `capability.deleted` (factory route only) | capability | org | `source` |

`source` is `factory` or `staff`; the actor is the user. A relink writes
`factory.unlinked` then `factory.linked`; `fields` never contains `org_id`.

## 5. Cross-cutting behaviour

### 5.1 Tenant isolation (R-ISO)

- Every factory query filters by `(id, organization_id)`; a row of another
  org is the same 404.
- Composite FKs bind request documents, gallery entries and grants to their
  org.
- Factory and staff response models are separate. Factory models never
  include `internal_note`, staff identities, `active`, `response_rate`,
  `avg_reply_min` or `embedding`.
- Staff file access only goes through the request-scoped route.
- Aggregates in the overview filter by org.

### 5.2 Concurrency (TD-4)

- Profile and capability rows carry a `version` field in the body; a
  mismatch → 409 `version_mismatch`.
- Verification transitions follow section 3.3. Create routes take an
  `Idempotency-Key`.
- The capability count limit is checked under the factory row lock.

### 5.3 Notifications (R-NOTIF)

Kinds:
- `verification.submitted` (staff, in-app);
- `verification.approved`, `verification.changes_requested`,
  `verification.rejected`, `verification.revoked` and
  `verification.override_granted` (factory owners and members);
- `verification.re_review_started` (factory, in-app).

Email is sent for factory-facing decisions. Whether it is mandatory is PD-11;
the category is registered accordingly. Templates are Python functions in
`runtime/email/templates.py` [verified] with no tenant text and no notes.
Notifications are enqueued in the same transaction (Phase 3 jobs).

### 5.4 Vocabulary deactivation

- Deactivation sets `active = false` and changes no rows.
- New selections of the value are refused (`vocabulary_inactive`).
- Existing rows keep the value. The API returns it with `active: false`, and
  the overview lists the affected entries.
- The admin UI shows usage counts before confirming.
- Reactivation is allowed.

### 5.5 Quotas

Existing per-user and per-IP limits apply. New `require_quota` keys cover
profile and capability writes and verification submissions; the numbers are
part of PD-15 / PD-4.

## 6. Legacy switch (R-LEGACY, TD-9)

`admin_service.set_verification` locks the tenant row (existing
`lock_tenant` [verified]) and then branches:

- factory → 409 `verification_workflow_required`, no change;
- buyer → the existing path, unchanged.

The DB CHECK would reject a factory change anyway. `"verified"` is removed
from `OrganizationRepository.update_organization`'s allowed fields
[verified: currently `{"name", "address", "verified"}`, no caller passes
`verified`].

## 7. Frontend

- `features/factory`, `features/verification`, `features/files` (upload
  with progress via `XMLHttpRequest`), `features/vocabulary`.
- Pages under `pages/factory` and `pages/admin/{verification,vocabulary}`.
- Reused components: `Card`, `Badge`, `Notice`, `TextField`, `RadioCard`,
  `Skeleton`, `ConfirmDialog`. New: `FileDropzone`, `ChipSelect`,
  `Checklist`, `StatusTimeline`.
- Types come only from the generated `schema.d.ts`. Error codes map to
  messages through `lib/messages.ts`.
- `react/no-danger` is added to `eslint.config.js` (no such rule today
  [verified]).

## 8. File scanning (R-SCAN, TD-11)

ClamAV is one layer. Attachment-only downloads, `nosniff`, the sandbox CSP,
magic-byte checks and the PDF active-content checks all stay
[verified, Phase 3].

**Interface.** `Scanner.scan(stream) -> Clean(engine) | Infected(signature) |
Unavailable(reason)` with:
- `NullScanner` for development and tests; it is refused in production by
  config validation, as TLS already is [verified pattern];
- `ClamdScanner`: TCP `INSTREAM` to `clamd` with the runtime timeout below. It is a small
  in-house client, so no new Python dependency.

**Pipeline (synchronous, candidate; PD-17 may replace it with the asynchronous fallback).** No database transaction is open while
streaming (the existing upload rolls back first [verified]).
1. Validate type and size while writing to a quarantine key.
2. Scan.
3. Outcome:
   - clean → atomic rename to the final key, then insert the row with
     `scanned_at` and `scan_engine`;
   - infected → delete, 422 `file_rejected_malware`, audit
     `file.scan_rejected`;
   - unavailable or timeout → delete, 503 `scanner_unavailable`.

Nothing unscanned is ever stored under a final key. When a scanner is
required, downloads and submissions refuse files with `scanned_at IS NULL`
(`file_not_scanned`). This covers development-era files; no production
files exist [assumption].

**Timeouts (three separate values; none is measured).**

| Value | Default | Configurable | Depends on | Measurement |
|---|---|---|---|---|
| Runtime scanner timeout (`SCANNER_TIMEOUT_SECONDS`) | 30 s, a technical default | yes, validated range in config (existing pattern) | `clamd` reachable on the internal network | revisited with the 4.B results; a timeout is `Unavailable` → 503, nothing stored |
| Overall upload request timeout | none in the application today: uvicorn runs without a request timeout [verified, `packly/Dockerfile`] | at the reverse proxy chosen in P1 | P1; must exceed the scanner timeout plus a 10 MiB transfer | set and checked on staging (P1, P6) |
| Benchmark acceptance thresholds | the proposed 4.B table (implementation plan) | owner approval under PD-17 | P1 host, pinned image | pass/fail criteria of 4.B; **not run** |

**Release condition.** The synchronous design is a candidate, **not
production-ready until the Step 4.B benchmark passes**. If it fails, PD-17
decides between asynchronous scanning (pending state and a scan job),
images-only documents, or delaying release.

**Operational dependencies (to be validated by the benchmark):**
- an official `clamav/clamav` image, pinned;
- a signatures volume;
- `freshclam` outbound to the signature mirror; `clamd` on the internal
  network only;
- monitoring: clamd PING, signature age, scan latency, out-of-memory kills.

The vendor documents recommend 3–4 GiB of RAM, peaking during the daily
signature reload [verified, ClamAV docs]. This is not measured for our load.

## 9. Migration and rollback (R-MIG, TD-10)

Revisions chain after `e8a1b4c7d2f9_files`; one per step, plus an
audit-actions revision per step:
- M0: vocabulary, archive and mapping tables, seed (PD-12);
- M1: profile columns, governorate mapping;
- M2: capability mapping and join tables;
- M3: files columns;
- M4: verification tables, grants, migrated grants, org CHECKs and FK.

**Mapping rule.** Case-insensitive, whitespace-normalised equality with
`code`, `label_ar`, `label_en` or a reviewed alias list shipped with the
seed. No fuzzy matching.

| Case | Handling |
|---|---|
| exact or alias match | FK or join row set; archive row `exact` / `alias` |
| unmatched scalar (governorate, product type) | FK NULL; `needs_mapping = true` on capabilities (a factory with NULL `governorate_id` is listed in the report); archive row `unmatched` |
| array with some matches | matched elements become join rows; each unmatched element gets its own archive row `unmatched`; the source row is flagged |
| value renamed after migration | mappings reference value ids, so a rename changes nothing; the archive keeps the original text |
| new vocabulary value added after migration | staff map an archive row to it (`.../map`): the FK or join row is set, the mapping is audited, and the archive stays unchanged |

NOT NULL on the new FKs is added in a later revision, only once the report
is empty (not in Phase 4).

**Forward-only.**
- Downgrade of M0–M4 is refused once any row in the new shape exists beyond
  the seed, any mapping exists, any grant other than `migrated` exists, or
  any request exists. This follows the repository convention
  [verified: `5f1c2a9e7d40_email_identity` and the files migration refuse
  lossy downgrades].
- On an empty database, the CI round trip (downgrade base → upgrade head)
  still runs.

**Rollback by backup (production):**
1. Before upgrading, take a database backup, then a storage snapshot
   (database first, as the existing runbook requires [verified,
   `docs/operations/file-storage.md`]).
2. To roll back: stop the API and worker, restore the database, restore the
   matching storage snapshot, deploy the previous image, and confirm that
   `alembic current` equals the previous head.
3. Data written after the upgrade is lost unless it is exported first. This
   is documented in the runbook.

**Restore validation** (rehearsed on staging before release; needs P1):
- restore into a scratch database;
- compare row counts and per-table checksums for `organizations`,
  `factories`, `capabilities` and `files` against the pre-upgrade baseline;
- `readyz` returns 200; the staff factory list and one factory detail work;
- spot-check 20 rows field by field.

## 10. Existing API compatibility (PD-16)

| Old | New | Breaking |
|---|---|---|
| staff `governorate` string | `governorate` code + `governorate_label_ar` | yes (values) |
| staff capability `product_type` string | `packaging_type` code + optional `product_type` code | yes |
| staff `materials`, `printing` strings | codes (field names kept) | yes (values) |
| new optional fields | additive | no |
| legacy switch on factory orgs | 409 | yes (factory orgs only) |
| `files` purpose and scan columns | additive; uploads refused while the scanner is unavailable (production) | behaviour change |

- **Consumers.** Inside the repository only the tests call the staff catalog
  routes, and `packly/README.md` documents them [verified]. **External
  consumers are unknown.**
- **Compatibility policy (PD-16).**
  - (a) change in place;
  - (b) one-phase compatibility: accept the old text on write, map it with
    the rule above (422 when unmatched), and return both the code and the
    label.
- **Minimum documentation either way:**
  - an "API changes" entry in `PROGRESS.md` and `packly/README.md`;
  - regenerated OpenAPI;
  - `deprecated: true` and a description on the legacy switch.

## 11. AI and search boundaries

Phase 4 prepares for later AI work without building any:
- stable vocabulary codes with Arabic and English labels;
- structured numbers (MOQ with unit, lead days, sizes, coverage);
- `content_updated_at` for later re-embedding;
- files tagged by purpose and document type.

**Not built:** embedding generation, vector indexes, LLM calls, OCR or
extraction, external AI services. Any future AI output would be advisory
suggestions that a human accepts.

## 12. Observability

- Metrics:
  - `packly_verification_open_requests`;
  - the age of the oldest open request;
  - `packly_verification_decisions_total{decision}`;
  - `packly_file_scans_total{result}`;
  - `packly_file_scan_seconds`;
  - `packly_scanner_up`.
- Logs carry ids only.
- Optional reconciliation (TD-12): a periodic query reporting any
  `review` grant whose request is not `approved`. Defence in depth only.
