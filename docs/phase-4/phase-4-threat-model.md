# Phase 4: Factory self-service — security threat model

Stage: **4B (implementation authorized 2026-12-08).** Terms, requirement IDs (`R-xxx`), transitions
(`T1–T11`) and decision IDs match the
[requirements](phase-4-requirements.md),
[technical design](phase-4-technical-design.md) and
[implementation plan](phase-4-implementation-plan.md). Test file names are
proposals for Stage 4B.

## 1. Assets, boundaries, actors

- **Assets:**
  - factory verification (grants);
  - verification documents;
  - factory profiles and capabilities;
  - vocabulary;
  - the audit trail;
  - staff workstations, which open tenant files.
- **Boundaries:** browser ↔ API; tenant ↔ tenant; tenant ↔ staff; API ↔
  worker; app ↔ storage volume; app ↔ scanner.
- **Actors:**
  - anonymous users;
  - signed-in users without a membership;
  - buyer members;
  - factory viewers, members and owners;
  - former members;
  - staff viewers, members and owners;
  - a compromised staff account (limited by audit and roles);
  - anyone with direct database access through a bug or an operator
    mistake (limited by constraints).

## 2. Threats, mitigations, tests

| # | Threat | Mitigation | Tests (Stage 4B) |
|---|---|---|---|
| T-1 | **Cross-tenant access (IDOR)** on profile, capabilities, gallery, documents, requests, overview (R-ISO) | `OrgAccess` org from path; queries by `(id, organization_id)`; composite FKs (request documents, gallery, grants); same 404 | `test_factory_isolation.py`: every new factory route × {other factory, buyer org, no membership, former member, anonymous}: status, identical 404 body, no row or audit change; capability/file id of org B under org A → 404; direct insert of a request document or gallery entry with another org's file → FK error |
| T-2 | **Unauthorized change inside the tenant** (viewer edits, removed member keeps editing) | DB-checked role each request (existing layer 2); `FactoryOrgAccess(member)` on writes | viewer → 403 on every write; removed member → 404 on next request with the same token; role downgrade effective immediately |
| T-3 | **Verification escalation**: a factory becomes verified without an approved request or an authorized override | grant model with DB constraints (technical design 3.3); only T4, T11 and migration M4 (`migrated`) create grants; factory bodies `extra="forbid"`; staff routes need staff member (decide) / staff owner (override); legacy switch refused for factories; `"verified"` removed from repository allowed fields | **direct SQL** (`test_verification_constraints.py`): `UPDATE organizations SET verified=true` on a factory without pointer → CHECK error; pointer with `verified=false` → error; pointer to another org's grant → FK error; pointer to a revoked grant → FK error; revoke grant still referenced → FK error; `revoked_at` without `active=false` → CHECK error; second active grant → unique error; delete referenced grant → FK error; buyer with pointer → CHECK error; `review` grant without request → CHECK error; override without note → CHECK error. **API**: factory body with `verified`, `status`, `active`, `response_rate`, `decided_by` → 422; factory user on every staff route → 403/404; staff viewer decision → 403; staff member override → 403; legacy switch on factory → 409 and `verified` unchanged, on buyer → unchanged behaviour; approve with a non-accepted required document → 409 |
| T-4 | **Race conditions** in review and submission | org row lock first + guarded request updates + one-open-request partial unique index + one-active-grant index | real-concurrency tests in `packly_e2e` (`tests/e2e_db/test_verification_concurrency.py`): approve ∥ approve (one 200, one 409); approve ∥ reject; approve ∥ revoke (consistent final state, invariant holds); override ∥ approve; submit ∥ submit (one 201, one 409); submit ∥ locked-field edit (edit 409 or submit sees committed edit in snapshot); withdraw ∥ decision; revoke then approve an old request → 409; capability creates ∥ at the limit (never above); T9 ∥ T10 on the same grant → one wins and only one value is allocated. **Event sequence** (`test_verification_sequence.py`): concurrent decisions on two requests of one org get distinct increasing values; a transition that fails after allocation (forced error) leaves `verification_seq` and every row unchanged; a withdrawal allocates nothing; M4 migrated grant has `granted_seq = 1`; no request and grant share a value; direct SQL violating the sequence CHECKs and unique indexes → error. **Display state** (`test_verification_display_state.py`): T9 → `rejected`; T10 → `revoked`; a rejection after a revocation → `rejected`; a withdrawal after changes requested → `action_needed`; precedence uses the event counter, never timestamps |
| T-5 | **Bypass through edits during review**: changing the legal name, kind, governorate or documents after submission so staff approve unseen data | R-LOCK: locked fields refused while a request is open, checked under the org lock shared with T1; documents of a request immutable (`RESTRICT` + API check); snapshot built server-side | locked-field edit with open request → 409 `verification_field_locked` for each locked field (and address/city per PD-3); org-name PATCH on a factory with open request → 409; unlocked fields still editable; staff admin route editing a locked field during an open request → 409; delete a request document → 409; T8 refused while an attached document is not accepted; resubmission without replacing a `needs_changes` document → 422; T7 per PD-7: a member's locked-field edit on a verified factory → 403 `verification_owner_required` if PD-18 = (a); a locked-field edit with an open request → 409; re-review quota and cool-down per PD-23; re-review of a `migrated` or `override` factory per PD-22 |
| T-6 | **File access and ownership**: staff reading any tenant file; request or gallery pointing at another org's file; gallery serving PDFs | staff download only for files of the given request; composite FKs; purpose checks | staff download of an unlinked file → 404; linked file via another request id → 404; one audit row per staff view; PDF in gallery → 422; purge never deletes referenced files |
| T-7 | **Malicious uploads** reaching staff | existing Phase 3 checks; scanner fail-closed (R-SCAN); nothing unscanned under a final key; `file_not_scanned` when a scanner is required; release conditional on the benchmark (Step 4.B) | EICAR, EICAR-in-PDF → 422 `file_rejected_malware`, nothing stored, audit row; zip/other types refused before scanning; scanner down or timeout → 503, nothing stored; production config without scanner → startup refused; unscanned legacy file → download and submission refused when scanner required; quarantine keys never served; BiDi/control characters in names neutralised (existing) |
| T-8 | **Mass assignment and input abuse** | `StrictIn`; bounded types; vocabulary resolution; React escaping; new `react/no-danger` lint rule | unknown field → 422 per schema; max+1 lengths → 422; unknown/inactive/mismatched vocabulary → 422; control characters → 422; XSS payload in description renders as text |
| T-9 | **Rate abuse and enumeration** (queue flooding, rewrite storms, phone enumeration) | quotas (numbers PD-4/PD-15); cool-downs (PD-4); `phone_in_use` without details | quota exceeded → 429; submit in cool-down → 409; identical response for any existing phone |
| T-10 | **Audit integrity** | audit in the same transaction; metadata ids/codes/field names (and vocabulary labels) only; registered metadata keys; no update/delete paths | per write route exactly one audit row with expected action and keys; failed requests write none; scan over sample events finds no phone, note, filename or document text |
| T-11 | **Sensitive data exposure** to factories (internal note, staff identities, staff-only fields, embedding) | separate response models; snapshot allow-list | OpenAPI field-list test for every factory-facing model; history response without internal note and staff ids; log capture of a submission contains ids only |
| T-12 | **Staff boundary misuse** | graded staff roles; request-scoped file access; staff catalog writes audited; conflict of interest (PD-10) | staff viewer matrix; staff file access only via request; staff catalog edit audited with staff actor; conflict of interest (definition PD-10) → 403 `conflict_of_interest` on T3, T4, T5, T6, T8, T9, T10 and T11, checked server-side (direct API call, no UI); the check runs after the org lock |
| T-13 | **Vocabulary abuse and integrity** (factories adding values, misleading renames, deleting used values, markup in labels) | management only with the vocabulary permission (PD-14); codes immutable; no delete route; `RESTRICT` FKs; typed FKs; labels bounded plain text; audited with old/new labels | factory, staff viewer, and staff without permission → 403 on writes; DELETE → 405; SQL delete of a referenced value → FK error; code change → 422; material slot referencing a printing value by SQL → FK error; product type of another packaging type → FK/422; inactive value on new capability → 422 and kept on existing with `active:false`; audit per change |
| T-14 | **Notification content injection** | templates without tenant text or notes | rendering every new kind with hostile names/notes → none appear in subject or body |
| T-15 | **Migration integrity** (silent data loss, wrong automatic mappings, lossy downgrade) | exact/alias matching only; archive keeps every original value; unmatched flagged; audited manual mapping; forward-only with refused downgrade; backup restore | migration tests with representative legacy data (implementation plan 5.2): archive row count equals input values; no fuzzy matches; partial arrays split correctly; rerunning upgrade is a no-op; downgrade refused after a write, allowed on an empty database; verified factories get one `migrated` grant each, verified buyers unchanged; restore rehearsal checklist on staging (release) |
| T-16 | **Scanner as availability risk** (scanner down blocks all uploads) | accepted fail-closed behaviour; `packly_scanner_up` and latency alerts; runbook | scanner-down test returns 503 quickly (within the timeout); metric changes; alert rule documented |
| T-17 | **Staff catalog writes bypassing verification and audit** [verified gaps: no audit, no row lock, unchecked unlink, no conflict check; technical design 4.2] | requirements 8.7 S1–S8; technical design 4.5 (lock order, audit, link validation); PD-24 for verified factories; PD-19 for linking; PD-25 for conflicts | staff viewer → 403 on all four staff catalog write routes; each staff write → exactly the audit events of technical design 4.5 with the staff actor and exact key sets; a refused or failing write → no audit row, no sequence value, no change; `name`/`kind`/`governorate` with an open request → 409; the same on a verified factory per PD-24 (and the factory is never left verified unless PD-24 permits it); link to a buyer or staff org → 422; link to an org already linked → 409; link/unlink/relink while the old or new org has an open request → 409; relink writes `factory.unlinked` + `factory.linked`; staff edit ∥ T1 submit → serialized; staff relink ∥ transition on the other org → no deadlock (`tests/e2e_db`); conflict-of-interest staff write per PD-25 |

## 3. Residual risks

| # | Risk | Status |
|---|---|---|
| RR-1 | Signature-based scanning misses new or targeted malware | accepted with layered controls; documented |
| RR-2 | No RLS; isolation relies on queries, composite FKs and tests | accepted (Phase 2 decision) |
| RR-3 | Staff can read documents of any org with a request; abuse detected by audit, not prevented | accepted |
| RR-4 | Document authenticity is checked by people; no registry API | accepted |
| RR-5 | `review` grant whose request is not `approved` is a service invariant, not a DB one | mitigated by service guard + immutable-decision tests + optional reconciliation (TD-12) |
| RR-6 | Scanner capacity and latency unmeasured | **release blocker** until Step 4.B passes (PD-17) |
| RR-7 | External consumers of staff catalog API unknown | PD-16 |

## 4. Deployment prerequisites inherited from Phase 3 (not performed; no secrets read)

| # | Prerequisite |
|---|---|
| P1 | Hosting/staging chosen; API, worker, PostgreSQL and Redis with TLS |
| P2 | Persistent `STORAGE_ROOT` volume backed up with the database (database first) |
| P3 | Real Resend: verified domain, API key, webhook secret; end-to-end OTP, notification and signed webhook |
| P4 | `scripts/verify-image.ps1` run once with PowerShell 7, or accepted as CI-only |
| P5 | Phase 3 technical-debt item "TD1" (synchronous slowapi path; not the TD-1 of this plan) decided with staging latency data |
| P6 | Scanner deployed and the Step 4.B benchmark passed on the target host (PD-17); the proxy request timeout set above the scanner timeout (technical design 8) |
| P7 | Alert rules wired to a monitoring backend |
| P8 | Backup-restore rehearsal for the Phase 4 migrations on staging (technical design 9) |
