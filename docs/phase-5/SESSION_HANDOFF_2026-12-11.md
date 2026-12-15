# Phase 5 session handoff — 2026-12-11

> **Superseded (2026-12-15).** Historical checkpoint of 2026-12-11, kept as a
> record. Its open items (the reminder fix, the Firefox crash, the cross-browser
> gate) were resolved later; the current state is `PROGRESS.md`, section
> "Phase 5 closure".

Checkpoint written to pause Phase 5 (weekly usage limit). **Phase 5 is not complete.**
Nothing in this worktree is committed; no push, PR, merge or deployment was made.

## 1. Repository state at the checkpoint

### Phase 5 implementation worktree (`Packly-phase5`, a sibling worktree)
- Branch `feat/phase-5-rfq-quotation-orders`, HEAD `a178c83ff01ea86423d7aab4e1b28abedc7c8a0b` (Phase 4's Step 4.8 commit; no Phase 5 commit exists).
- Staged: none.
- Unstaged tracked changes: 47 files (`git diff --shortstat`: 24339 insertions, 7319 deletions).
- Untracked: 114 files before this report (113 at the session-start backup, plus `frontend/src/pages/factory/factoryDashboardRegions.test.tsx` from the applied `f2d73d6` patch); 115 with this report.
- Untracked files by directory: docs/operations 1, docs/phase-5 11 (+ this report), frontend/e2e 8, frontend/src/features 2, features/orders 2, features/quotations 5, features/rfq 2, frontend/src/lib 1, pages/admin/sourcing 2, pages/factory 2, pages/orders 5, pages/organizations 1, pages/rfq 13, pages/rfq-invitations 3, frontend/src/test 1, packly/migrations/versions 5, modules/orders 8, modules/sourcing 19, packly/tests/phase5 23.
- Tracked modified files: `.github/workflows/ci.yml`, `PROGRESS.md`, `frontend/e2e/helpers.ts`, `frontend/playwright.config.ts`, `frontend/src/api/{http.ts,schema.d.ts}`, `frontend/src/app/{nav.ts,router.tsx}`, `frontend/src/components/phase4-components.test.tsx`, `frontend/src/features/notifications/{labels.ts,labels.test.ts}`, `frontend/src/lib/messages.ts`, `frontend/src/pages/admin/{AdminOrganizationPage.tsx,admin.test.tsx}`, `frontend/src/pages/factory/{FactoryDashboard.tsx,FactoryProfilePage.tsx}`, `frontend/src/pages/organizations/{MembersPage.tsx,OrgLayout.tsx}`, `packly/README.md`, `packly/migrations/env.py`, `packly/openapi.json`, `packly/scripts/e2e_server.py`, `packly/src/packly/core/{audit.py,config.py,idempotency.py}`, `packly/src/packly/main.py`, `packly/src/packly/modules/catalog/{factory_router.py,models.py,vocabulary/router.py}`, `packly/src/packly/modules/files/{models.py,router.py}`, `packly/src/packly/modules/identity/models.py`, `packly/src/packly/modules/notifications/{router.py,service.py}`, `packly/src/packly/runtime/email/templates.py`, `packly/src/packly/runtime/jobs/{kinds.py,maintenance.py,schedule.py}`, and tests `packly/tests/characterization/test_char_routes.py`, `packly/tests/phase4/test_vocabulary.py`, `packly/tests/test_{admin_organizations,audit,config,e2e_seed,notifications,org_migration,tls}.py`.

### Phase 5 design worktree (`Packly-phase5-design`, a sibling worktree)
- Branch `docs/phase-5-rfq-quotation-order-planning`, HEAD `1971d5f`, 11 modified files (526 insertions, 293 deletions), unchanged during this session's later work and during this checkpoint.

### Phase 4 and PR #16
- Phase 4 worktree: branch `feat/phase-4-factory-self-service`, HEAD `2acf2cd` (= origin), clean.
- PR #16: open, not draft, head `2acf2cd`, GitHub reports MERGEABLE; last updated 2026-12-11T02:24:53Z.
- CI on `2acf2cd` (read-only check earlier today): all six checks succeeded; the browser job ran 123/123 (41 each in Chromium, Firefox, WebKit), including the two Phase 4 Firefox regressions (`factory.spec.ts:80`, `organizations.spec.ts:85`).
- **Open decision for the founder:** the PR #16 description still says CI on `2acf2cd` "was in progress". It has not been updated, because a later instruction said to keep PR #16 untouched. Not merged.

## 2. Legitimate Phase 5 changes made in this session and their status

| Change | Files | Verification (recorded) |
|---|---|---|
| D4: a deleted file is not downloadable on any route (E10 `file_not_found`; E20/E32/E41/E48 `not_found`; same body as a random id; no audit or reference change) | `packly/tests/phase5/test_award.py` | Passed (part of "4 passed" below) |
| D5: order-document delete guard, direct test (409 `file_in_use`, "This file is an order document.", non-document returns None) and API test with only the order guard registered (409, rolled back, still downloadable), parametrized | `packly/tests/phase5/test_award.py` | `pytest tests/phase5/test_award.py -k "deleted_file_is_not_downloadable or order_document"` → 4 passed. Mutation (order guard disabled; active filter widened) → 3 failed, 1 passed, as expected; `orders/service.py` restored byte-identical |
| Reminder scan pagination fix (section 3) | `packly/src/packly/modules/sourcing/reminders.py` | See section 3 |
| Reminder regression tests: `test_every_due_invitation_beyond_one_batch` (BATCH=1) and `test_more_than_500_due_invitations` (510) | `packly/tests/phase5/test_deadline_reminders.py` | See section 3 |
| Phase 4 Firefox fix `f2d73d6` applied (unstaged) so Phase 5 includes it | `frontend/src/pages/factory/FactoryDashboard.tsx`, `frontend/src/pages/factory/factoryDashboardRegions.test.tsx` | Firefox `factory.spec.ts:80` 3/3 and `organizations.spec.ts:85` 3/3 passed locally |

The Variant A experiment (aria-label on three RFQ pages) was **reverted**; the seven pages are byte-identical to their pre-Variant-A backups.

## 3. Reminder pagination fix and its evidence

### Defect
`deadline_reminders` read only the first `BATCH` (500) due invitations, so invitations beyond 500 were never reminded.

### Fix (actual diff against the session-start copy, ignoring line endings)
- Imports `tuple_`; the module docstring says it reads in pages of `BATCH` in deadline and id order.
- `deadline_reminders` loops: each page is `_due(now).order_by(Rfq.quote_deadline, RfqInvitation.id).limit(BATCH)`, restricted after the first page by `tuple_(Rfq.quote_deadline, RfqInvitation.id) > after` (keyset: starts after the previous page's last row, so already queued, still-due invitations never hide later ones). Each page is read in one session and enqueued in its own transaction. It stops on an empty page or a page shorter than `BATCH`, and returns `{"candidates": <total>}`.
- **Line-ending discrepancy (reported, not changed):** `reminders.py` now has CRLF line endings (153 CRLF, 0 LF), while the session-start version and its neighbour `closing.py` use LF only. A plain `diff` therefore shows every line changed; `diff --strip-trailing-cr` shows only the intended change. The repository has `core.autocrlf=true`. Normalise to LF before any commit.

### Regression test `test_more_than_500_due_invitations`
- Setup: 30 factory organizations; 17 RFQs × 30 invitations = 510 due invitations; three shared deadlines (`soon(20/21/22)`) so ties cross the page boundary. Only for setup, the per-user daily quotas `RFQ_INVITE` and `RFQ_WRITE` are monkeypatched to 100 000 per day (restored automatically by `monkeypatch`).
- Pages run in savepoints (`join_transaction_mode="create_savepoint"`), standing in for production's per-page transactions.
- A wrapper around `reminders.enqueue` fails at call 505 (inside the second page).
- Asserts: the failed scan leaves exactly 500 distinct queued invitations, equal (as sorted lists) to the first 500 calls; the rerun returns `{"candidates": 510}`, reads in strict (deadline, id) order with 510 distinct ids, and the queued set equals the 510 expected; a further scan adds none.
- Two corrections to the test made today (neither weakens it):
  1. Setup: the invite endpoint accepts at most 20 `factory_org_ids` per request (`schemas.py:321`; at most 30 active per RFQ, `invitation_service.py:47`). The first run failed with 422. Each RFQ's 30 invitations are now sent as 20 + 10.
  2. Comparison: `_queued_sends` selects jobs without `ORDER BY`, so comparing it to the call order as lists depended on unspecified row order (the second run failed at index 30). It now asserts exactly 500 distinct ids, and `sorted(first_page) == sorted(calls[:500])`.

### Recorded results (isolated database, 127.0.0.1:5435)
| Command | Result |
|---|---|
| `pytest tests/phase5/test_deadline_reminders.py -k more_than_500` (before correction 1) | failed: 422 `too_long` (setup) |
| same (before correction 2) | failed: list order at index 30 |
| same, 3 consecutive runs after both corrections | **1 passed** each time (22.01 s, 24.22 s, 22.54 s) |
| `pytest tests/phase5/test_deadline_reminders.py` | **6 passed** (28.22 s) |
| `pytest tests/phase5/test_closing_job.py tests/phase5/test_sourcing_notifications.py tests/phase5/test_invitations.py` | **23 passed** (24.99 s) |
| `ruff check`, `ruff format --check`, `mypy` on `test_deadline_reminders.py` and `reminders.py` | all clean |

### Mutation checks (each restored byte-for-byte and verified with `cmp`)
| Mutation | Result |
|---|---|
| M1: original single-pass `reminders.py` (session-start copy), tests `more_than_500` and `beyond_one_batch` | fails (`assert [] == [{'invitation_id': ...}]`) |
| M2: keyset `>` changed to `>=`, both tests | the BATCH=1 test never ends (re-reads the same row forever); the run was stopped after 600 s and `reminders.py` restored manually and verified |
| M2, 510 test only, `timeout 300` | fails: `{'candidates': 511} != {'candidates': 510}` (the boundary row is read twice) |

Limitation: under M2 the BATCH=1 test detects the defect only by hanging; the 510 test detects it by assertion.

## 4. Firefox investigation (Windows, Playwright Firefox, isolated infrastructure)

### Failing tests
Before investigation, with `f2d73d6` applied and `--repeat-each=3`:
- `award.spec.ts:26`: 3/3 "Page crashed" in the axe scan at line 96 ("buyer quotation with history").
- `quotations.spec.ts:17`: 3/3 "Page crashed" at line 87, waiting for the draft-saved notice right after the axe scan at line 85 and the save click.
- `rfq.spec.ts:32`: 3/3 "Page crashed" inside axe (`frame.evaluate`, `axe.runPartial`) at line 55 ("RFQ editor").

### Variant A (reverted)
`aria-label` instead of `aria-labelledby` on `BuyerQuotationPage`, `RfqEditorPage` and `FactoryInvitationPage`:
- award: 3/3 passed;
- rfq: 3/3 crashed later, at line 97 (`not.toHaveURL` after "نسخ كمسودة جديدة"; no scan at that line);
- quotations: 3/3 crashed unchanged at line 87.

Accessible names were not inspected. Reverted.

### Axe on vs off (`PACKLY_DIAG_SKIP_AXE`, temporary)
| Spec | Axe | Result |
|---|---|---|
| rfq | on | 3/3 crashed in axe at line 55 |
| quotations | on | 3/3 crashed at line 87 |
| rfq | off | 5/5 passed |
| quotations | off | 5/5 passed |

- Free memory never fell below 4.1 GB, and the passing axe-off runs used as much Firefox memory or more. No minidumps were written.
- "RenderCompositorSWGL failed mapping default framebuffer" appears at every launch, including passing runs.
- "Script terminated by timeout" in React Router's `persistAppliedTransitions` appears after the crash, during context close.

### Axe rules
68 rules selected by the existing tags `wcag2a`, `wcag2aa`, `wcag21aa` (axe-core 4.14.1). The temporary hook kept the tags and added `disableRules()` with the complement of the subset under test, for the scan labelled "RFQ editor" only (or every scan where stated). Every result below is 3 repetitions.

**Bisection with all rules** (all consistent):
- all 68 → crash;
- 34 → crash; 17 → crash;
- 8 (`area-alt aria-allowed-attr aria-braille-equivalent aria-command-name aria-conditional-attr aria-deprecated-role aria-hidden-body aria-hidden-focus`) → crash;
- 4 → crash; 2 (`area-alt aria-allowed-attr`) → crash;
- `area-alt` alone → editor scan passes, then crash at line 97;
- `aria-allowed-attr` alone → crash.

**Necessity:**
- editor scan with 67 rules (all except `aria-allowed-attr`) → 3/3 crash in axe at line 55;
- every rfq scan without `aria-allowed-attr` → 3/3 crash at line 55; the later scans and line 97 were never reached.

Conclusion: `aria-allowed-attr` is **sufficient but not necessary**. Quotations was not run, because its precondition (the rfq crash removed) was not met.

**Bounded delta debugging** (`aria-allowed-attr` excluded; a run counts as a crash only if the editor scan crashes 3/3):

| Run | Enabled at the editor scan | Result | Valid |
|---|---|---|---|
| r01 | all 67 | crash ×3 | yes |
| r02 | 33: `area-alt` … `aria-roles` | crash ×3 | yes |
| r03 | 34: `aria-tab-name` … `video-caption` | crash ×3 | yes |
| r04 | 16: `area-alt aria-braille-equivalent aria-command-name aria-conditional-attr aria-deprecated-role aria-hidden-body aria-hidden-focus aria-input-field-name aria-meter-name aria-progressbar-name aria-prohibited-attr aria-required-attr aria-required-children aria-required-parent aria-roledescription aria-roles` | crash ×3 | yes |
| r05 | 17: `aria-tab-name aria-toggle-field-name aria-tooltip-name aria-valid-attr aria-valid-attr-value audio-caption autocomplete-valid avoid-inline-spacing blink button-name bypass color-contrast css-orientation-lock definition-list dlitem document-title duplicate-id-aria` | editor passed ×3; then crash at line 97 ×3 | yes |
| r06 | 8: `area-alt aria-braille-equivalent aria-command-name aria-conditional-attr aria-deprecated-role aria-hidden-body aria-hidden-focus aria-input-field-name` | crash ×3 | yes |
| r07 | 8: `aria-meter-name aria-progressbar-name aria-prohibited-attr aria-required-attr aria-required-children aria-required-parent aria-roledescription aria-roles` | no results: the machine slept 05:31–08:31 during the web-server start (Playwright webServer 60 s timeout) | **invalid** |
| r08 | same 8 as r07 (rerun) | crash ×3 | yes |
| r09 | 4: `area-alt aria-braille-equivalent aria-command-name aria-conditional-attr` | crash ×3 | yes |
| r10 | 4: `aria-deprecated-role aria-hidden-body aria-hidden-focus aria-input-field-name` | editor passed ×3; then crash at line 97 ×2, failure at line 95 ×1 (element not found, not a crash) | yes (editor verdict) |
| r11 | 2: `area-alt aria-braille-equivalent` | three different failures: crash at line 97; failed `e2e_server.py seed-membership`; worker exit `0xC0000142`; then stopped by Claude Code for low system memory | **invalid** |

**Findings:**
- At least three disjoint rule sets each crash the editor scan on their own:
  - `aria-allowed-attr`;
  - something in r09's set;
  - something in r08's set.
  
  No single rule is the trigger, so excluding one rule cannot fix this.
- Every rule known to be involved is an ARIA-attribute or role rule. Hypothesis, untested: a Firefox defect when axe reads ARIA attributes on this page.

### Remaining Firefox candidates
- **From r09:** `aria-braille-equivalent`, `aria-command-name`, `aria-conditional-attr` (`area-alt` alone is known not to crash), alone or combined.
- **From r08:** `aria-meter-name`, `aria-progressbar-name`, `aria-prohibited-attr`, `aria-required-attr`, `aria-required-children`, `aria-required-parent`, `aria-roledescription`, `aria-roles`.
- **After that:** check whether, with every sufficient rule excluded, the editor scan passes 3/3.

### Unresolved
- **rfq line 97:** a crash at `await expect(p).not.toHaveURL(...)` after "copy as new draft", whenever the editor scan passes. No scan runs there, but the earlier scans (lines 61 and 78) ran all rules. Not isolated. r10 also had one non-crash failure at line 95.
- **quotations line 87 and award line 96:** not investigated beyond the axe on/off result. Quotations is to start only after the RFQ findings are reviewed.

### Limitations
- 3 repetitions per subset; Windows only; no native crash signature.
- Linux has never run the Phase 5 specs, although PR #16's Linux CI passes the comparable Phase 4 tests.

## 5. WebKit status
Not investigated in this session. Earlier evidence in PROGRESS.md: on Windows WebKit, access B-C, layout B-E and quotations B-A time out at 90 s, with clicks 8–10× slower. The repository's convention is `test.setTimeout(...)` with the comment "Windows WebKit is slow" (`factory.spec.ts:81`, `staff.spec.ts:25`). No timeout may be increased without measured evidence.

## 6. At-least-once reminder delivery
The design worktree's architecture §6 now states:

> "Delivery is at least once, as for every job of the Phase 3 runtime: the send job commits the notification in its own transaction and the worker records the job's success afterwards, so a worker crash between the two re-runs the job, which sends the reminder again if the invitation is still due."

The assessment against the product requirements is **pending**: is a duplicate deadline reminder acceptable, or must the notification and the job completion be made atomic? The shared Phase 3 runtime must not change without an impact analysis.

## 7. Isolation, cleanup and backups

### Infrastructure
| Container | Address | Image | Label | State at checkpoint |
|---|---|---|---|---|
| `packly-p5-postgres-test` | 127.0.0.1:5435 | pgvector/pgvector:pg16 | `purpose=phase5-disposable-test` | Up; databases `packly_p5_test` and an isolated `packly_e2e` |
| `packly-p5-redis-test` | 127.0.0.1:6381 | redis:7-alpine | `purpose=phase5-disposable-test` | Up |

- `p5env.sh` points tests at `postgresql+asyncpg://…@127.0.0.1:5435/packly_p5_test` and `redis://127.0.0.1:6381/0`. The e2e server logs "serve on 127.0.0.1:5435/packly_e2e".
- **Original test container** `packly-postgres-test-1` (5434): `packly_e2e` and `packly_test` are both at revision `d5e1a7c3f9b4` with 29 tables, matching the record taken before Phase 5 work. Not touched.
- **Dev containers** (`packly-postgres-1`, `packly-redis-1`, `packly-backend-1`, and so on): not touched.
- **Containers left running:** the isolated ones are left running for resumption. Remove them only with founder approval.

### Processes
- At the checkpoint, no Firefox, Playwright, pytest, e2e-server, sampler, keep-awake or diagnostic process is running.
- No session is left open on `packly_p5_test`.

### Temporary changes and their restoration
- **`frontend/e2e/helpers.ts`:**
  - no diagnostic hook (0 matches for `PACKLY_DIAG`, `TEMPORARY DIAGNOSTIC`, `diag-axe`);
  - byte-identical to the pre-experiment backup (sha256 prefix `9ed2e1dbe486`);
  - its `git diff` equals the pre-experiment diff, which is the Phase 5 change adding `seedVerifiedFactory`.
  - One run was killed under memory pressure before its restore step; the file was then restored from backup manually and verified.
- **`reminders.py`:** byte-identical to the fixed copy after both mutation checks; no mutation is active (0 matches for `>= after`).
- **Seven RFQ pages:** byte-identical to their pre-Variant-A backups.

### Backups (session scratchpad; may be cleared by a reboot)
- **Folder:** the session scratchpad folder `p5final` (outside the repository)
- **Worktree backups:** `Packly-phase5\` and `Packly-phase5-design\`, each with `HEAD.txt`, `status.txt`, `tracked.patch`, `untracked.tar` and `fingerprint.txt`, taken before this session's work.
- **Other copies:** `reminders.py.orig` and `reminders.py.fixed`, `aria_orig\`, `diag\helpers.ts.orig`.
- **Diagnostic logs:**
  - `diag\` (axe on/off, with memory CSVs);
  - `diag\bisect\bisect.log`;
  - `diag\necessity\log.txt`;
  - `diag\dd\dd.part1.log` and `diag\dd\dd.log`.

### Keep-awake helper
The scratchpad script `keepawake.ps1` originally failed: PowerShell 5.1 reads `0x80000001` as a negative Int32. That is why the machine slept during r07. It was fixed to use `[Convert]::ToUInt32('80000001',16)`, then stopped by Claude Code under memory pressure. It is not running.

## 8. Recommended next steps, in priority order
1. **Before any commit:** normalise `reminders.py` to LF line endings (section 3).
2. **Firefox, which blocks the final gate:**
   1. with memory headroom and a working keep-awake, finish the RFQ delta debugging over r09's 3 and r08's 8 candidates;
   2. confirm that excluding every sufficient rule makes the editor scan pass 3/3;
   3. isolate the line-97 crash;
   4. report, then the quotations and award investigation.
   
   A fix needs founder approval. It must not remove or permanently disable axe rules, and must not change markup without evidence.
3. **WebKit:** measure the three timing-out tests individually before any timeout change.
4. **Product decision:** assess at-least-once reminder delivery against the product requirements (section 6).
5. **Gates on the isolated infrastructure:** backend (full pytest, ruff, mypy), frontend (types, lint, unit tests, build), migrations (up and down), and integration.
6. **One full Chromium + Firefox + WebKit suite,** only after all targeted browser fixes pass.
7. **Final documentation:** design status, Phase 5 PROGRESS, the test-plan S-06/S-07 mapping, and TM-07/INV-18.
8. **Final report:** files, commands, results, DB isolation evidence, fingerprints, remaining risks.
9. **PR #16:** separately, the founder decides whether to update its description with the green CI result on `2acf2cd`, and whether to merge.
