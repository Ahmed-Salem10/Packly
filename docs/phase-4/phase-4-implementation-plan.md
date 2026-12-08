# Phase 4: Factory self-service — implementation plan (Stage 4B, for approval)

Stage: **4B (implementation authorized 2026-12-08).** Stage 4B starts only after the owner approves this
plan and decides the pending product decisions that block each step
(section 9, column Blocks). Designs: [requirements](phase-4-requirements.md),
[technical design](phase-4-technical-design.md),
[threat model](phase-4-threat-model.md).

## 1. Working rules (as in Phases 2–3)

- One branch `feat/phase-4-factory-self-service` in its own worktree, one
  PR, **never merged without the owner's approval**.
- No deployment, no `.env` reads, no weakening of tests or controls.
- One commit series per step; every commit passes lint, format, types and
  the tests it touches.
- Characterization tests come before behaviour changes. Targeted browser
  tests during development; the full three-browser suite once at the gate.
- OpenAPI and `schema.d.ts` are regenerated in the same commit as an API
  change.

## 2. Verification commands

```
# backend (packly/)
uv run ruff check src tests && uv run ruff format --check src tests && uv run mypy src/packly tests
uv run python scripts/migrate_test_db.py upgrade head
uv run python scripts/migrate_test_db.py downgrade base
uv run python scripts/migrate_test_db.py upgrade head
uv run python scripts/migrate_test_db.py check
uv run pytest -q tests/<step tests>     # during the step
uv run pytest -q                         # end of step
PACKLY_WRITE_OPENAPI=1 uv run pytest tests/test_openapi.py
# frontend (frontend/)
npm run api:types && npm run typecheck && npm run lint && npx vitest run && npm run build
npx playwright test e2e/<spec> --project=chromium   # during development
npm run e2e                                          # final gate only
```

## 3. Steps and dependencies

```
4.0 vocabulary + archive ─► 4.1 profile ─┬─► 4.2 capabilities ─┐
                                          └─► 4.3 files + scanner ┼─► 4.4 verification ─► 4.5 notifications ─┐
4.6 frontend foundations (parallel with 4.0–4.4) ──────────────────┴──────────────► 4.7 pages ─────────────┴─► 4.8 gate
4.B scanner benchmark (after 4.3; blocks RELEASE, not development)
```

| Step | Title | Size | Requirements | Parallel with |
|---|---|---|---|---|
| 4.0 | Characterization; vocabulary, archive, mapping | M | R-VOC, R-MIG, R-AUD | 4.6 |
| 4.1 | Factory profile; staff catalog security | M | R-PROF, R-ONB, R-ISO, R-AUD, R-MIG, R-STAFF | 4.6 |
| 4.2 | Capabilities | M | R-CAP, R-MIG | 4.3, 4.6 |
| 4.3 | Files: purpose, scanner interface, gallery | M | R-GAL, R-DOC, R-SCAN | 4.2, 4.6 |
| 4.4 | Verification: requests, grants, locking, legacy switch | L | R-VER, R-LOCK, R-LEGACY, R-STAFF, R-MIG | 4.6 |
| 4.5 | Notifications, metrics, runbooks | S–M | R-NOTIF | 4.7 (partly) |
| 4.6 | Frontend foundations | M | R-ONB, R-DASH (UI parts) | 4.0–4.4 |
| 4.7 | Factory and staff pages | L | R-ONB, R-DASH, R-PROF, R-CAP, R-GAL, R-DOC, R-VER, R-STAFF, R-VOC | — |
| 4.8 | Final gate, review, docs, PR | M | all | — |
| 4.B | Scanner benchmark | S–M | R-SCAN | after 4.3 |

Sizes: S ≈ ½–1 day, M ≈ 1–2 days, L ≈ 3–4 days. These are estimates, not
measurements.

**Must be sequential:** the migration chain M0 → M4 (one author at a time
in `migrations/versions`); 4.4 after 4.1–4.3 (it needs the profile,
capabilities and file constraints); 4.7 after its APIs exist.
**Can run in parallel:** 4.2 with 4.3 (their migrations are serialized by
rebasing); 4.6 with every backend step.

## 4. Steps in detail

### 4.0 Characterization and vocabulary
- **Objective:** pin current staff behaviour; create the vocabulary model,
  the legacy archive and manual mapping.
- **Files:**
  - extend `tests/characterization/test_char_routes.py` and
    `test_char_identity.py` [verified present] for the staff catalog routes
    and the legacy switch on buyer and factory orgs;
  - new `modules/catalog/vocabulary/{models,schemas,repository,service,router,admin_router,seed}.py`,
    `catalog/units.py`;
  - `core/audit.py`, `main.py`;
  - `migrations/versions/<M0>_vocabulary.py` + an audit revision;
  - `tests/test_vocabulary*.py`, `tests/test_vocabulary_constraints.py`.
- **Backend:**
  - `vocabulary_values` with typed-FK targets;
  - the governorate seed;
  - the business-list seed (PD-12);
  - `catalog_legacy_values`, `catalog_legacy_mappings`;
  - `GET /v1/vocabulary`;
  - admin routes without delete (permission PD-14);
  - the unmapped report and map action (these become usable once 4.1/4.2
    have archived data).
- **API:** `GET /v1/vocabulary`, `/v1/admin/vocabulary...`.
- **Tests:**
  - characterization;
  - seed integrity (unique codes, Arabic labels, parent rules);
  - the T-13 constraint and permission tests;
  - downgrade refused after a write, allowed on an empty database.
- **Acceptance:** characterization tests green on unchanged behaviour;
  vocabulary readable by every signed-in user and writable only per PD-14.
- **Commits:** (1) characterization, (2) model + seed + migration, (3) read
  API, (4) admin and mapping API, (5) OpenAPI/types.

### 4.1 Factory profile
- **Objective:** factory members create and edit their profile.
- **Files:** `catalog/{models,schemas,service,repository,factory_router,deps}.py`,
  `identity/deps.py` (`OrgContext.org_type`), `identity/repository.py`
  (remove `"verified"` from the allowed fields), `<M1>` + an audit revision,
  `tests/test_factory_profile.py`, `tests/test_factory_isolation.py`,
  `tests/test_factory_migration.py`, `tests/test_org_migration.py` (head
  pointer), `tests/test_audit.py`.
- **Backend:**
  - profile columns and `factory_values`;
  - the governorate mapping with archive (technical design 9; test data
    in section 5.2);
  - `GET/PUT .../factory` with `version` (TD-4);
  - `GET .../factory/overview` (profile parts);
  - staff catalog writes per technical design 4.5: org and factory locks,
    audit events, link/unlink validation (S5), conflict check (PD-25),
    field rules for open requests; staff routes use codes (PD-16 policy);
  - the lock hook: the locked-field check is implemented in 4.4 and
    exercised there.
- **Tests:**
  - CRUD and version conflicts;
  - staff-only fields refused;
  - T-1, T-2, T-8, T-10, T-17 (staff viewer 403 on every staff write;
    one audit row per staff write);
  - migration tests (governorate);
  - characterization diff reviewed.
- **Acceptance:** factory members edit; viewers, buyers and outsiders
  cannot; unmapped governorates are listed in the report.
- **Commits:** (1) migration + model, (2) service + routes + tests, (3) staff
  routes audited + codes, (4) OpenAPI/types.

### 4.2 Capabilities
- **Objective:** factories manage capabilities with coded values.
- **Files:** catalog modules, `<M2>`, `tests/test_factory_capabilities.py`,
  migration tests.
- **Backend:**
  - typed FKs, the product-type-in-packaging-type FK, `capability_values`,
    units, sizes, `needs_mapping`;
  - the mapping of `product_type`, `materials` and `printing` with archive
    (partial arrays included);
  - CRUD with `Idempotency-Key` / `version`;
  - the limit under the factory row lock (PD-15).
- **Tests:**
  - CRUD;
  - limit concurrency;
  - vocabulary validation (unknown, inactive, mismatch);
  - T-1;
  - migration with representative data;
  - deactivated values flagged in the overview.
- **Acceptance:** coded capabilities; legacy values archived; no fuzzy
  matches.
- **Commits:** (1) migration, (2) service/routes/tests, (3) types.

### 4.3 Files: purpose, scanner, gallery
- **Objective:** files carry their purpose; uploads are scanned fail-closed;
  the gallery exists.
- **Files:** `files/{models,router,validation,lifecycle}.py`,
  `files/scanning.py` (`Scanner`, `NullScanner`, `ClamdScanner`),
  `core/config.py` (production requires a scanner, following the existing
  TLS validation pattern), `<M3>`, `catalog/factory_router.py` (gallery),
  `docker-compose.yml` (a `clamav` service for development),
  `.github/workflows/ci.yml` (a ClamAV service for the scanner tests),
  `tests/test_files*.py`, `tests/test_scanner.py`,
  `tests/test_factory_gallery.py`, `docs/operations/file-scanning.md`.
- **Backend:**
  - `UNIQUE (id, organization_id)`, `purpose`, `scanned_at`, `scan_engine`;
  - the pipeline of technical design 8, with `SCANNER_TIMEOUT_SECONDS`
    (default 30 s, configurable, not measured; revisited after 4.B);
  - `file_not_scanned` when a scanner is required;
  - the gallery table and routes.
- **Tests:**
  - T-6 and T-7 (EICAR, scanner down, timeout, production config refused,
    unscanned file refused);
  - existing Phase 3 file tests unchanged and green.
- **Security:** fail closed; nothing unscanned under a final key.
- **Acceptance:** with `NullScanner` in tests and `ClamdScanner` against the
  CI service, uploads behave as specified. **No production-readiness claim.**
- **Commits:** (1) schema, (2) scanner interface + pipeline, (3) clamd
  client + CI/compose service, (4) gallery, (5) types.

### 4.B Scanner benchmark (blocks release, not development)
- **Corpus:** synthetic or redacted samples the owner provides, never real
  customer documents:
  - image-only PDFs of commercial registers and tax cards (1–5 pages,
    200–300 dpi, 1–10 MiB);
  - text PDFs;
  - JPEG phone photos (2–6 MB) and PNG screenshots;
  - 10 MiB edge files;
  - object-heavy PDFs;
  - positive controls: EICAR on its own, inside a PDF, inside a zip (refused
    earlier).
- **Environment:** the target host size (P1); the pinned official image;
  default config and `ConcurrentDatabaseReload no`; concurrency 1, 4 and 8;
  a forced signature reload under load; a 48-hour soak.
- **Measure:** p50, p95 and p99 scan time and total upload time per class;
  clamd memory at rest and at peak; CPU; timeouts; out-of-memory kills;
  behaviour during reload; detection.
- **Proposed thresholds (owner approval, PD-17):**

  | Metric | Threshold |
  |---|---|
  | Scan time p95 (concurrency 4) | ≤ 3 s |
  | Scan time p99 | ≤ 10 s |
  | Total upload time p95 | ≤ 5 s |
  | Timeouts on the corpus at the runtime default (30 s) | none (a benchmark criterion, not the runtime setting) |
  | Peak memory | ≤ 80% of the container limit |
  | Out-of-memory kills over the soak | none |
  | Uploads during a reload | scanned or 503, never stored unscanned |
  | Positive controls detected | 100% |

- **Output:** a recorded report in `docs/operations/file-scanning.md` and
  `PROGRESS.md`. If it fails, PD-17 decides the alternative before release.
  **No benchmark has been run.**

### 4.4 Verification
- **Objective:** requests, documents, grants, locking, legacy switch,
  override, migration of verified factories.
- **Files:** `modules/verification/{models,schemas,repository,service,router,admin_router}.py`,
  `identity/admin_service.py` (buyer-only switch), `identity/` org PATCH
  locking for factory orgs, `catalog/service.py` (locked-field check),
  `<M4>` + an audit revision,
  `tests/test_verification_{service,api,admin,constraints,migration}.py`,
  `tests/e2e_db/test_verification_concurrency.py`, and a CI step for that
  module (existing pattern).
- **Backend:**
  - technical design 3.3: tables, constraints, transaction order;
  - transitions T1–T11 with the guards (PD-2, PD-4, PD-5, PD-7, PD-9,
    PD-10, PD-18, PD-22, PD-23, PD-24);
  - the server-side conflict-of-interest check on T3–T6, T8–T11 (TD-16);
  - the PD-24 rule for staff edits of verified factories;
  - the per-org event counter and the display-state derivation
    (technical design 3.6);
  - the request-scoped staff download;
  - the legacy switch: buyer unchanged, factory 409, `deprecated`;
  - override (staff owner);
  - `migrated` grants for verified factories, then the constraints.
- **Tests:**
  - every T1–T11 row × actor (allowed → expected request, grant, audit and
    recipients; all others → 403/409);
  - the direct-SQL list of T-3;
  - the concurrency list of T-4;
  - locking T-5;
  - event sequence and display-state precedence (T-4), including T9 vs T10,
    rollback and migrated grants;
  - conflict of interest on every staff verification action (T-12);
  - staff catalog edits on verified factories (T-17, per PD-24);
  - migration of verified factories and buyers;
  - the characterization diff for the legacy switch.
- **Acceptance:**
  - a full cycle through the API: submit → changes → resubmit → approve →
    locked edit (PD-7) → revoke;
  - `organizations.verified` correct at every point;
  - every direct-SQL attempt refused.
- **Commits:** (1) models + migration + constraints, (2) transition service +
  unit tests, (3) factory routes, (4) staff routes + download, (5) locking,
  (6) legacy switch + override, (7) concurrency tests + CI step, (8) types.

### 4.5 Notifications, metrics, runbooks
- **Files:** `notifications/service.py`, `runtime/email/templates.py`,
  `core/metrics.py`, `docs/operations/verification.md`, tests.
- **Work:** the kinds and category (PD-11); templates without tenant text;
  metrics; the optional reconciliation query (TD-12); the
  migration/rollback runbook (technical design 9).
- **Tests:** recipients per transition; T-14; metric values; scanner-down
  alert rule documented.

### 4.6 Frontend foundations
- **Files:** `features/{files,factory,verification,vocabulary}/*`,
  `components/{FileDropzone,ChipSelect,Checklist,StatusTimeline}.tsx`,
  `lib/messages.ts`, `app/nav.ts`, `eslint.config.js` (`react/no-danger`),
  tests.
- **Tests:** vitest and axe per component; every new backend error code has
  a message (coverage test).

### 4.7 Pages
- **Files:** `pages/factory/*`, `pages/admin/verification/*`,
  `pages/admin/vocabulary/*`, `app/router.tsx`, `OrgHomePage.tsx` (factory
  branch), `AdminOrganizationPage.tsx` (switch only on buyer orgs; workflow
  link on factory orgs), `e2e/factory-*.spec.ts`.
- **Work:** the requirements section 12 screens; dashboard cards per
  requirements section 6; all states; mobile layouts.
- **Tests:**
  - e2e for J1–J6;
  - an isolation e2e (another org's URL → not-found page);
  - axe on every page;
  - a 360 px run;
  - staff mapping of an unmapped value.

### 4.8 Final gate
- **Gate:**
  - ruff, format, mypy;
  - OpenAPI drift;
  - migration round trip and drift;
  - backend and frontend checks and build;
  - types diff;
  - Docker build and tests;
  - all three browsers;
  - dependency audit.
- **Review:** an adversarial review of T-1–T-17 against the code.
- **Docs:** README, PROGRESS, runbooks, the API-changes entry.
- **PR:** open it, wait for CI. **No merge.**

## 5. Testing strategy

### 5.1 Layers

| Layer | Content |
|---|---|
| Unit | vocabulary, validation, transition guards, overview computation |
| API | every route: validation, authorization, isolation, audit, idempotency, versions |
| Database constraints | direct-SQL tests for vocabulary typing, grants, request documents, files (T-3, T-13) |
| Concurrency | `packly_e2e` real transactions (T-4) |
| Migration | representative data (5.2), forward-only refusal, empty-database round trip |
| Characterization | staff catalog and legacy switch, before and after |
| Frontend unit | components, pages, messages, axe |
| Browser | J1–J6, isolation, mobile, axe (three browsers at the gate) |
| Scanner | EICAR, unavailable, timeout, production config (CI ClamAV service) |
| Release (staging, not CI) | benchmark 4.B; restore rehearsal (technical design 9) |

### 5.2 Representative legacy data for migration tests

Built as a fixture:
- exact codes and labels;
- case and whitespace variants;
- Arabic and English labels;
- aliases;
- misspellings (unmatched);
- arrays mixing matched and unmatched elements;
- empty arrays and duplicates;
- maximum-length strings;
- factories with and without an org;
- verified factories;
- verified buyers.

Assertions:
- archive rows equal the input values;
- mapping results as expected;
- the unmapped report content;
- rerunning the upgrade is a no-op;
- after a manual mapping, the source row is updated and the archive is
  unchanged;
- downgrade is refused after a write and allowed on an empty database;
- grants are created for verified factories only.

## 6. Acceptance criteria for Phase 4

1. The basic dashboard shows completeness, verification state, the
   capabilities summary, missing documents and required actions, with no
   Phase 5 figures.
2. A new user completes onboarding and submits in the Arabic UI, on desktop
   and at 360 px.
3. Staff can review, request changes, reject, approve, revoke and override
   (staff owner). Factories can correct and resubmit. Everything is audited
   and notified per the decided policies.
4. No factory is verified without an active grant created by an approval,
   an override, or the M4 migration of factories verified before Phase 4. The database refuses every direct-SQL attempt in T-3.
5. Locked fields cannot change while a request is open.
6. Every T-1–T-17 test passes; the isolation matrix covers every new route.
7. Migrations upgrade cleanly; downgrade is refused once data exists; no
   historical revision is edited; legacy values are archived; verified
   factories keep their status.
8. The full gate is green locally and in CI; no new paid or external
   service.
9. Not released until P1–P8 are met, including a passed 4.B benchmark and a
   staging restore rehearsal.
10. Every staff catalog write is audited in its transaction and meets
    requirements 8.7 S1–S8; no verified factory stays verified after a
    material identity change unless PD-24 permits it (T-17).
11. Conflict of interest is refused server-side on every staff verification
    action (T-12).
12. Display state is derived from the event sequence and is deterministic for
    every case in T-4.

## 7. Risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | Vocabulary wrong for the market | owner-approved seed (PD-12); labels editable; codes stable |
| R2 | Legacy data poorly mapped | archive + report + audited manual mapping; no fuzzy matching |
| R3 | Scanner too heavy or slow for the target host | Step 4.B before release; PD-17 alternatives |
| R4 | Verification policy has legal weight | the 4.4 blockers of section 9 decided before 4.4 |
| R5 | Phase 5 scope creep | out-of-scope list; dashboard limited to Phase 4 data |
| R6 | Phase 3 still undeployed | P1–P8 before release |
| R7 | Constraint design mistakes | direct-SQL tests for every constraint; migration tests |

## 8. Assumptions

Arabic-only; Egypt-only; one profile per factory org; never deployed (owner
statement, not provable from the repository); external consumers unknown.

## 9. Product decision register (approved 2026-12-08)

The owner approved every decision below on 2026-12-08 and delegated the
remaining defaults to the implementer. Where the approved text needed an
interpretation to become a rule, the interpretation is written in the third
column and is part of the approved baseline. The options considered during
Stage 4A are kept in the Git history of this file.

| ID | Approved decision | Implementation rule | Blocks |
|---|---|---|---|
| PD-1 | One controlled capability taxonomy shared by products and services; each entry states whether it is a product or a service | `capabilities.offering` (`product` or `service`); services use the same packaging/product-type vocabulary and the `service` list; no second taxonomy | 4.1, 4.2 |
| PD-2 | Common business-identity evidence for every factory, plus evidence by factory kind; configurable; visible before submission; Packly platform verification, not legal certification | required set in code configuration (`verification/requirements.py`): all kinds `commercial_register`, `tax_card`; kind `factory` adds `industrial_license`; kind `distributor` adds none; optional `iso_certificate`, `food_safety_certificate`, `other`. Served by `GET .../verification`; UI copy says "Packly verification" | 4.4, 4.7 |
| PD-3 | Lock legal name, kind, governorate, address and city while a request is pending | the locked set is `organizations.name` (factory orgs), `factories.name`, `kind`, `governorate_id`, `address`, `city`; changes go through withdraw and resubmit (owner) or are refused | 4.4, 4.7 |
| PD-4 | No product-level cooldown or submission quota at launch; existing rate limiting stays; future limits configurable | cool-down setting `VERIFICATION_RESUBMIT_COOLDOWN_HOURS` default 0 (off); submission routes use the existing per-user/per-IP `require_quota` defaults only | 4.4 |
| PD-5 | Finite reason codes for rejection and change requests, with a human-readable explanation; no internal notes exposed | code enums with DB CHECKs: changes requested `document_unreadable`, `document_expired`, `name_mismatch`, `wrong_document_type`, `missing_page`, `profile_incomplete`, `other`; rejection `not_a_manufacturer`, `fraudulent_documents`, `duplicate_account`, `outside_service_area`, `prohibited_activity`, `other`; revocation `licence_expired`, `fraud`, `quality_complaints`, `owner_request`, `other`. `other` requires the visible explanation | 4.4, 4.7 |
| PD-6 | No appeal workflow; correct and resubmit | no appeal tables or routes | none |
| PD-7 | Material identity changes trigger re-review; other fields stay editable; deterministic transitions and audit history | T7 as specified with approval keeping the grant and rejection revoking it (requirements 8.3); no `changes_requested` on a re-review; the factory cannot withdraw it | 4.4, 4.7 |
| PD-8 | Downstream effects (buyers, RFQs, quotes) deferred to Phase 5 | no Phase 4 code | none |
| PD-9 | Factories see the decision and its explanation; internal notes stay private | `staff_note` (factory-visible explanation) and `internal_note` (staff only, never in tenant models) | 4.4, 4.7 |
| PD-10 | Conflict of interest = current or former member of the org under review; server-side; audited | the check reads current memberships and the org's `membership.removed`, `membership.left` and `ownership.transferred` audit events for the actor; refusal 403 `conflict_of_interest`, logged (audit rows are written only for successful actions, by the existing rule) | 4.4 |
| PD-11 | Decision emails required; existing email jobs with retries; a delivery failure never undoes a committed decision | notification category `verification` is transactional (no opt-out); email is enqueued in the decision's transaction and delivered by the existing retrying job | 4.5 |
| PD-12 | Controlled reference data and units; seed from existing data and documented categories; no large invented taxonomy; unmapped values archived | seed: the 27 governorates; packaging types and materials from the `_1` design and the distinct values in existing rows only; units piece, sheet, kg, carton; lead time in days (weeks entered as 7 days) | 4.0, 4.2 |
| PD-13 | No factory-created vocabulary; missing values through support and staff | no suggestion route | none |
| PD-14 | Staff owners manage vocabulary; authorized and audited | admin vocabulary writes require staff owner | 4.0 |
| PD-15 | Keep existing validated limits; 10 MiB file limit unchanged; configurable limits explicit | settings `FACTORY_MAX_CAPABILITIES` default 200 and `FACTORY_MAX_GALLERY_IMAGES` default 20 (bounds against runaway use, not product limits); the existing 10 MiB upload and 1 GiB org quota unchanged | 4.1, 4.2, 4.3 |
| PD-16 | Backward-compatible evolution: keep field names, accept legacy text through exact or alias mapping, return stable codes and labels, 422 when unmapped, no fuzzy matching | staff catalog bodies keep `governorate`, `product_type`, `materials`, `printing` and accept a code or a mapped legacy text; responses keep those names with codes and add `*_label_ar`; unmapped → 422 `vocabulary_unknown` | 4.0, 4.1, 4.2 |
| PD-17 | Synchronous scanning only if the benchmark shows acceptable performance; otherwise the asynchronous fallback; always fail closed; never expose an unscanned file | 4.3 builds the synchronous pipeline behind `Scanner`; the release gate is the 4.B benchmark; if it fails, the asynchronous fallback is built before release | 4.B, release |
| PD-18 | Only the owner submits or withdraws; enforced on the backend | T1, T2 and the T7 locked-field edit on a verified factory require owner; members get 403 `verification_owner_required` | 4.4, 4.7 |
| PD-19 | Staff may link existing factory records after validating org existence, type, links, pending requests, permissions and audit | requirements 8.7 S5 | 4.1 |
| PD-20 | Machinery inventory deferred | none | none |
| PD-21 | Develop now; release blocked until P1–P8 and every security and performance gate | Stage 4B authorized; no deployment | — |
| PD-22 | Migrated and override factories must provide the applicable evidence at their next review; any exception is an explicit, audited staff action with a reason | a re-review of a factory whose grant is `migrated` or `override` requires the full PD-2 set; T7 on such a factory saves the edit and opens the re-review, which cannot be approved until the required documents are attached by an owner T1-style document update, unless staff approve with the reason `evidence_exception` and a note (audited) | 4.4, 4.7 |
| PD-23 | No invented re-review quotas or cool-downs; existing rate limits; configurable later | no re-review quota; same settings as PD-4 | 4.4 |
| PD-24 | Staff cannot change identity fields of a verified factory through catalog editing; clear conflict; use the verification workflow | 409 `verification_field_locked` on staff routes for the locked set and `org_id` when the factory's org (old or new) has an active grant or an open request | 4.1, 4.4 |
| PD-25 | Conflict checks are mandatory on relevant staff catalog writes, after the org locks | every staff catalog write on a factory linked to an org runs the PD-10 check | 4.1 |

Decided by the owner earlier:
- Buyers keep the legacy verification flag; factory verification is
  grant-backed.
- The architecture direction of the challenge review is approved.
- Staff catalog security (requirements 8.7 S1–S8) is mandatory.

### 9.1 Dependencies between decisions

| Decision | Depends on |
|---|---|
| PD-7 | PD-18 (who triggers), PD-22, PD-23 |
| PD-22 | PD-2 (the required set), PD-7 (only if a re-review exists) |
| PD-23 | PD-4 (numbers), PD-7, PD-18 |
| PD-24 | PD-3 (the field set), PD-7 (option c), PD-19 (linking) |
| PD-25 | PD-10 (the definition) |
| PD-15 | PD-4 (quota keys share the mechanism) |
| PD-17 | P1 (the host for 4.B) |
| PD-21 | none; gates everything |

Other gates: 4.B needs the host (P1); release needs P1–P8.

### 9.2 Legacy cross-references (earlier drafts only; not active IDs)

| Earlier draft | Now |
|---|---|
| F1 | PD-1 |
| F2 | TD-1 |
| F2a, F2d | PD-12 |
| F2b | PD-13 |
| F2c | PD-14 |
| F3 | TD-2 |
| F4 | PD-2 |
| F5 | PD-8 |
| F6, F6a, F11b | PD-7 (F6a's deadline is no longer proposed) |
| F7 | PD-18 |
| F8 | PD-20 |
| F9 | PD-15 |
| F10 | PD-19 |
| F11 | PD-4 |
| F11a | PD-5 |
| F11c | PD-6 |
| F12 | TD-9 |
| F13 | TD-5 |
| F14 | PD-9 |
| F15 | PD-11 |
| F16 | PD-17 |
| F17 | PD-10 |
| F18 | PD-21 |
| F19 | decided by the owner (buyers keep the legacy flag) |
| F20 | TD-4 |
| F21 | PD-16 |

## 10. Technical decisions (settled by the engineering design)

| ID | Decision |
|---|---|
| TD-1 | One `vocabulary_values` table with typed composite-FK references |
| TD-2 | Governorates as seeded read-only vocabulary values |
| TD-3 | MOQ and lead-time units as code enums plus DB CHECKs (values PD-12) |
| TD-4 | Optimistic concurrency with a `version` field in the body (not `If-Match`) |
| TD-5 | No DB trigger for the factory org type; the existing service check stays |
| TD-6 | Grant model: `verification_grant_id` + FK to `(id, organization_id, active)` + one-active-grant partial unique index + factory-only CHECKs; `verified` stays a plain column |
| TD-7 | Request history: statuses `submitted`, `approved`, `changes_requested`, `rejected`, `withdrawn`; kinds `review`, `re_review`; no stored org status; no `in_review` assignment |
| TD-8 | Locked fields: legal name (org and factory), kind, governorate, request documents (address/city per PD-3); checked under the org lock |
| TD-9 | Legacy switch buyer-only; factory 409; override is a separate staff-owner action |
| TD-10 | Forward-only migrations with the archive table and audited manual mapping; rollback by backup restore |
| TD-11 | Synchronous scanning behind `Scanner`, fail-closed, production startup gate; production readiness only after 4.B |
| TD-12 | No mandatory nightly job; an optional reconciliation query as defence in depth |
| TD-13 | Staff file access only through the request-scoped route, audited |
| TD-14 | Display-state precedence from a per-organization event counter, never from timestamps; T9 is one event |
| TD-16 | Conflict of interest enforced server-side on T3–T6 and T8–T11, after the org lock (definition PD-10) |
| TD-17 | Staff catalog writes: org lock(s) in id order, then the factory row; audit in the same transaction; link validation S5 (technical design 4.5) |
| TD-18 | Event values allocated by `UPDATE organizations ... RETURNING` under the org lock, not by a database SEQUENCE |
| TD-15 | Scanner runtime timeout configurable (`SCANNER_TIMEOUT_SECONDS`, default 30 s, not measured); the overall request timeout is set at the proxy (P1) |

## 11. Traceability

| Requirement | Design | Threats | Steps | Tests |
|---|---|---|---|---|
| R-ONB | 4.1 overview | T-1, T-2 | 4.1, 4.6, 4.7 | e2e J1 |
| R-PROF | 3.2, 4.1 | T-1, T-2, T-8, T-11 | 4.1 | profile, isolation, mass-assignment |
| R-CAP | 3.1, 3.2 | T-1, T-8, T-13 | 4.2 | capability, vocabulary |
| R-GAL | 3.4 | T-6, T-7 | 4.3 | gallery, purpose |
| R-DOC | 3.3, 3.4, 8 | T-5, T-6, T-7 | 4.3, 4.4 | request documents, scanner |
| R-DASH | 4.1 overview | T-1, T-11 | 4.1–4.4 data, 4.7 UI | two-org overview test; e2e |
| R-VOC | 3.1, 5.4 | T-13 | 4.0, 4.7 | constraints, permissions, deactivation |
| R-VER | 3.3, 4.1, 4.2 | T-3, T-4, T-5, T-17 | 4.4 | transition table, direct SQL, concurrency |
| R-LOCK | 3.3 locking | T-5 | 4.4 | locking tests |
| R-STAFF | 4.2, 4.5 | T-6, T-12, T-17 | 4.1, 4.4, 4.7 | staff matrix, e2e J3 |
| R-LEGACY | 6 | T-3 | 4.4, 4.7 | characterization diff, buyer/factory tests |
| R-SCAN | 8 | T-7, T-16 | 4.3, 4.B | scanner tests, benchmark |
| R-MIG | 9 | T-15 | 4.0 (archive and mapping tables), 4.1 (governorates), 4.2 (capability values), 4.4 (`migrated` grants), 4.5 (rollback runbook), release (restore rehearsal); not 4.3, whose M3 adds columns only | migration tests (5.2), restore rehearsal |
| R-NOTIF | 5.3 | T-14 | 4.5 | recipients, templates |
| R-AUD | 3.5, 4.5 | T-10, T-17 | every step | one audit row per write |
| R-ISO | 5.1 | T-1, T-6, T-11 | every step | isolation matrix |

## 12. Execution readiness (Stage 4B, not started)

**Parallel:** 4.6 with every backend step; 4.2 with 4.3 after 4.1 (their
migrations rebased in order); 4.B after 4.3, alongside 4.4–4.7, once the P1
host exists.

**Sequential:** M0 → M1 → M2 → M3 → M4; 4.0 → 4.1 → {4.2, 4.3} → 4.4 → 4.5;
4.7 after the APIs it uses; 4.8 last.

**Migrations before APIs:** in every step the migration commit comes first,
then the service and routes, then OpenAPI and types. M4 inserts `migrated`
grants before adding the org CHECKs and FK.

**Backend before frontend integration:** profile pages after 4.1; products
after 4.2; gallery and uploads after 4.3; verification, staff queue and
override after 4.4; notification views after 4.5. 4.6 builds components on
the generated types and mocks; no page calls an API that is not merged on
the branch.

**Mandatory tests before a step is complete** (one branch, one PR; each step
must be green before the next starts):

| Step | Must pass |
|---|---|
| 4.0 | characterization; seed integrity; T-13; downgrade refusal |
| 4.1 | T-1, T-2, T-8, T-10, T-17; profile migration; characterization diff |
| 4.2 | capability CRUD and limit concurrency; vocabulary validation; capability migration |
| 4.3 | T-6, T-7, T-16 (scanner tests against the CI ClamAV service); Phase 3 file tests unchanged |
| 4.4 | T-3 direct SQL; T-4 concurrency, sequence and display state; T-5; T-12; T-17 PD-24 cases; migration of verified factories |
| 4.5 | recipients; T-14; metrics |
| 4.6–4.7 | vitest and axe; error-code coverage; e2e J1–J6; isolation e2e; 360 px |
| 4.8 | the full gate (section 4.8), three browsers once |

**Before release:** acceptance criteria 1–12; P1–P8; PD-17 and PD-21;
4.B passed and recorded; restore rehearsal on staging.

**External infrastructure and credentials** (none available or read now):
hosting with TLS, PostgreSQL 16 with pgvector, Redis (P1); a backed-up
storage volume (P2); Resend domain, API key and webhook secret (P3); the
pinned ClamAV image with outbound `freshclam` (P6); a monitoring backend
(P7). CI needs only a ClamAV service container, no credentials.

**Deployment and rollback:** the Phase 4 PR deploys nothing. At release:
database backup, then storage snapshot; deploy; on failure restore both and
redeploy the previous image (technical design 9). Migrations are
forward-only.
