# Phase 6A decision record

**Status:** working record, uncommitted until the Phase 6 gate.

**Sources:**
- Section 1 is copied **exactly** from the founder decision register (section 7 of the G-Design review, `phase-6a-g-design-review.md`, sha256 `1fc0b323f40f7b659dddbf659be150c326486e1800b036b08394d14b31a98463`). No entry has been moved between categories.
- Section 2 records events after that register was written. They are kept separate so that section 1 stays an exact copy.

**Rules for this record:**
- A recommendation is **not** an approval.
- Nothing that depends on a "Recommended, not approved" or "Unresolved" entry is implemented until the founder decides it.
- CP@5 is report-only, and no pooled acceptance threshold exists in code.

---

## 1. Decision register (copied exactly; four categories; nothing moved upward)

### 1.1 Founder-approved (explicit only)

| # | Approval | Limits |
|---|---|---|
| A-1 | P0 hotfix implementation scope, under the stated restrictions | No commit, push, PR or merge |
| A-2 | Phase 6 working agreement | No commits, push or PR until all of Phase 6 is done; 6A deterministic only; D4a and D8 design approval before code |
| A-3 | P0 merges with green CI on `main` before Phase 6 implementation | "Do not start Phase 6 implementation." |
| A-4 | v1: the user "accepted the architecture and sequence as planning direction; implementation is NOT approved" | **Not implementation approval** |
| A-5 | v2: "The user accepted v2 as planning direction only (NOT implementation approval)" | **Not implementation approval** |

### 1.2 Provisionally approved (the user's wording)

| # | Wording |
|---|---|
| P-1 | "D4a: choose option (b), with the exact four-key ranking definition… PT10 must pin R4′. Do not describe (b) as eliminating R4′." |
| P-2 | "D8-A3: provisionally choose CP@5 as the primary metric, with R₂-band reporting and true P@5 as a descriptive metric. Verify the interpretation and consequences before finalizing." |
| P-3 | "D8-C2: provisionally approve the lower confidence bound guard for C̄." |
| P-4 | "D8-D1: revise the simulation criteria so the claimed power guarantee matches what its confidence bound actually certifies." |
| P-5 | "D8-D2: use per-metric power guarantees and report joint power separately. Never claim 90% joint power unless the simulation supports it." |
| P-6 | "D8 remaining corrections: keep them provisional until their mathematical definitions and simulation behavior have been independently checked." |

### 1.3 Recommended, not approved

**From v1 and v2:** D1, D2, D3, D5, D6, D7, D9, D11; E1–E4; E5 (per-process L = 2, no global lease); E7 (503 `suggestions_unavailable`, Retry-After 2); E8 (benchmark protocol, provisional targets); E9 (CP@5 mix targets and capped post-stratification); E10 (power acceptance rules).

**New in this note:**

| # | Recommendation |
|---|---|
| E6′ | Isolation via `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY` + `SET LOCAL statement_timeout` after `ROLLBACK`. Replaces v2's execution-option form |
| E11 | Guard before the rollback: no pending ORM changes, and `pg_current_xact_id_if_assigned()` IS NULL |
| E12 | Collation option A (the database is the sole authority; same as the directory). Record the production collation before enabling |
| T-LIFE | Test set L1–L6 |
| D12b | Unresolved material legacy turns `not_listed_by_factory` into `not_stated_by_factory`. **[FA]**: buyer-visible |
| D13a | Inactive values compared by ID on both sides. **[FA]** as a matching rule |
| D14a + D14d | Best single capability per item; each RFQ item counts. **[FA]** as matching rules |
| E13 | CP@5 timeline T1–T8 with custody log, role separation and sealed held-out labels. If no bar is approved by T5, CP@5 is report-only |
| E14 | k determined per claim type from the frozen cell list; Bonferroni per family; claims only on fresh-seed re-simulation at the selected K |

### 1.4 Unresolved or open

| # | Question |
|---|---|
| O-1 | Pooled CP@5 gate: whether it exists, and its bar. **UNAPPROVED** |
| O-2 | D7a: should a factory's re-save clear legacy "unverified"? (Needs a migration) |
| O-3 | Production capacity facts (section 6). Blocks enabling the flag |
| O-4 | Production database collation (to be recorded; section 2) |
| O-5 | Cell list and k (section 5) |
| O-6 | D10 pilot design |
| O-7 | Labellers, adjudicator, budget, authoring capacity |
| O-8 | Benchmark host and an isolated benchmark database |
| O-9 | Named evaluation lead and data custodian (section 4) |
| O-10 | FastAPI per-request dependency caching and the timing of yield-dependency teardown for the pinned version (affects how long the connection is held). Verified by T-LIFE in 6A.5 |
| O-11 | Founder choice between D12a, D12b and D12c; D13a–c; D14a/b/c and D14d/e |
| O-12 | Whether option B or C collation is wanted instead of A (buyer-visible; would also change the directory) |

"Section N" and "this note" above refer to the G-Design review (`phase-6a-g-design-review.md`); the text is unchanged from it.

---

## 2. Events after the register (2026-12-15)

| # | Event | Category | Limits (founder's words where quoted) |
|---|---|---|---|
| A-3 status | PR #19 (the P0 hotfix) merged as `0cc3fb8`. Post-merge CI on `main` green in every job: Packly CI run 49616545086 (backend, frontend, scanner, image and TLS, three browser jobs) and Dependency audit run 49616545033 | Condition of A-3 met | — |
| A-6 | **Phase 6A implementation authorization**: "I am authorizing you to begin Phase 6A execution. This is implementation authorization within the boundaries below. Do not treat unresolved product decisions as implicitly approved." | **Founder-approved** | Only work that encodes no unresolved decision. "Recommended defaults are proposals, not approvals." "Do not invent a pooled CP@5 acceptance threshold. Until the evaluation protocol is approved and frozen, CP@5 must remain report-only." "Do not implement any blocked stage by making assumptions or choosing defaults on my behalf." Not authorized: commit, push, PR, merge, deployment, production feature-flag activation, database changes outside the local test environment, changes to the planning files |
| A-6 controls | Before 6A.2, existing behaviour is captured by characterization tests on the unchanged baseline. 6A.2 counts as behaviour-preserving only with demonstrated before/after parity | Founder-approved (part of A-6) | "Do not silently change query semantics, ordering, access behavior, or conflict-of-interest handling." |

A-6 does **not** approve any entry in 1.2, 1.3 or 1.4. Those entries keep their categories.

### 2.1 Founder decisions for 6A.3 (2026-12-15)

**A-7.** The founder approved the following. They move from 1.2, 1.3 or 1.4 to approved; section 1 is left as the exact copy it is.

| # | Decision | Approved behaviour (founder's wording, condensed) |
|---|---|---|
| A-7.1 | **D1** as written | Lead time and size are informational and do not affect matching. A material the factory does not list does not exclude the factory; it gives `not_listed_by_factory`. A different product type excludes that capability |
| A-7.2 | **D5** | Factories that cover no RFQ item are hidden (I5) |
| A-7.3 | **D7** | A legacy MOQ (migrated from before the unit field existed) is `unverified` until explicitly re-confirmed |
| A-7.4 | **D12b** | Capabilities awaiting mapping take part normally (NULL packaging never matches). If the capability's material is awaiting staff mapping, `not_listed_by_factory` is shown as `not_stated_by_factory` |
| A-7.5 | **D13a** | Retired vocabulary values compare by ID, as in the directory |
| A-7.6 | **D14a + D14d** | Each RFQ item uses the factory's single best capability; different items may use different capabilities; repeated RFQ lines count independently. Duplicate capabilities are not merged, and one capability is not required to cover every item |
| A-7.7 | **D4a** (P-1 finalized) | Order: K1, K1+U, K1+U+B, C (all descending), then name, then ID. PT10 pins the R4′ residual |
| A-7.8 | **O-2** | A factory's explicit re-save of the capability with an explicit MOQ unit clears legacy `unverified`. Viewing, or editing unrelated fields, must not clear it. **Needs a migration/provenance mechanism: not part of 6A.3; a separate dependency for a later step** (it changes how "legacy MOQ" is computed, which 6A.4 reads) |
| A-7.9 | **E2** | Property tests use a deterministic, seeded in-house generator. No new dependencies |

Still open after A-7 (unchanged): O-1, O-3 to O-10, O-12, E12 (collation), and every other entry in 1.3. The oracle does not encode collation: the caller supplies the name order (see `matching/rules.py`).

### 2.2 Founder decisions for 6A.4 preparation (2026-12-15)

**A-8.** Decisions on the 6A.4 preparation findings. **They authorize preparation only, not 6A.4 implementation**, which needs a separate explicit approval.

| # | Decision | Approved behaviour (founder's wording, condensed) |
|---|---|---|
| A-8.1 | **O-2 sequencing** | 6A.4 computes legacy MOQ from the immutable archive: preferably the capability's `product_type` archive row, **provided a parity test proves it equivalent to DT-14 ("any archive row")** under the migration invariants. Legacy MOQ stays `unverified` until a future explicit re-confirmation mechanism exists. The provenance migration, write semantics, frontend payload and any audit-history backfill are a separate scope needing approval. Confirmation is never inferred from viewing, unrelated edits or a defaulted `moq_unit` |
| A-8.2 | **D12b, case R-3** | An unmatched, unmapped `materials` archive row means "material awaiting mapping". A factory re-saving its own materials does not close that row; only a staff mapping does. So a missing material can keep showing `not_stated_by_factory` after a factory re-save until staff map it. A dedicated oracle case and SQL parity case pin this. No new provenance and no catalog change in 6A.4 |
| A-8.3 | **Shared eligibility module (narrow)** | `conflicted_organizations` and `active_invitations` may also accept a SQL subquery of factory organization IDs, besides their list input. List callers keep identical runtime semantics: the invitation path's compiled SQL is shown identical before and after. The generic type is verified against the installed SQLAlchemy and mypy, not guessed. Phase 5 invitation, directory, characterization, parity and concurrency regressions are run |
| A-8.4 | **Directory and catalog: no change** | `directory_service.py` and `catalog/capabilities.py` are not modified. The governorate rule (I2) and the D12b predicate stay local to the matcher; I2 is cross-checked against the directory's behaviour |
| A-8.5 | **Collation: option A (E12; closes O-12)** | Names order by the database's default collation, then organization ID, as in the directory. Parity tests compare the ranking keys exactly and use the same database's name order for ties. **Before production or pilot enablement**, record the production collation provider, collation name, character type and library version. Test, CI and production are not assumed to have the same collation (O-4 stays open until recorded) |
| A-8.6 | **Parity tests** | Tier 1: deterministic SQL decision-table and edge-case parity in the ordinary test suite. Tier 2: at least 2,000 seeded SQL/oracle worlds in the isolated `e2e_db` suite, local-only at first. **No CI workflow change approved.** After implementation approval, time a 50-world sample and report the measured and projected 2,000-world runtime before choosing batching or how to run it |

**Status of open items after A-8** (the register in section 1 and the A-7 note above are kept as written; this records what changed):

| Item | Status before A-8 | Status after A-8 |
|---|---|---|
| O-12 (option B or C collation instead of A) | Open | **Resolved by A-8.5**: option A, the database default collation, then organization ID |
| E12 (collation option A) | Recommended, not approved | **Approved by A-8.5** |
| O-4 (production database collation, to be recorded) | Open | **Still open** until the production collation provider, collation name, character type and library version are recorded, before pilot or production enablement |
| O-2 (clearing legacy MOQ) | Approved in principle by A-7.8 | Sequenced by A-8.1: 6A.4 uses the archive predicate; the provenance mechanism is a separate later scope |


### 2.3 Founder decisions for 6A.5, 6A.6 and 6A.7 (2026-12-16)

**A-9.** The founder approved the following recommendations from the decision matrix. They move from 1.3 or 1.4 to approved; section 1 is left as the exact copy it is. A-9 also authorizes implementing 6A.5, 6A.6 and 6A.7 in sequence.

| # | Decision | Approved behaviour (founder's wording, condensed) |
|---|---|---|
| A-9.1 | **D2** | The private response field set exactly as recommended: `DirectoryEntry` (FR-DIR-03) plus the summary and per-item statuses. Never capability IDs or indexes, echoed capability values, exclusion reasons or counts, `offering`, or a legacy reason |
| A-9.2 | **D3** | Accept the documented residual inference of `offering` for v1, controlled through E3 and monitoring. DT-01 is not reopened |
| A-9.3 | **E1** | Flag `PACKLY_FACTORY_SUGGESTIONS_ENABLED`, off by default everywhere; when off, 404 before authentication. Production stays off (O-3b and G-Eval open) |
| A-9.4 | **3b** (flag discovery) | The frontend calls the endpoint and hides the panel on 404, provided the RFQ page has already established access |
| A-9.5 | **E3** | Dedicated quota `factory_suggestions`, 60 requests/hour per user, initial value, through the existing fail-closed quota mechanism |
| A-9.6 | **E5** | L = 2 in-flight requests per process; no global Redis lease; immediate refusal without queueing; the revisit trigger (W·L > 10% of `max_connections`, or W > 4). **No** optional startup budget check |
| A-9.7 | **E6′** | The G-Design §1.2 transaction-scoped `REPEATABLE READ, READ ONLY` approach with `SET LOCAL statement_timeout = '2000ms'` |
| A-9.8 | **E7** | The v2 §3.5 response mapping and `Retry-After: 2`, exactly as documented |
| A-9.9 | **E11** | Before the rollback: no pending ORM changes, and `pg_current_xact_id_if_assigned()` IS NULL |
| A-9.10 | **O-3a** | The code-level concurrency policy. **O-3b (production facts) stays open** and is a prerequisite for enabling the feature in production |
| A-9.11 | **T-LIFE L6, option (a)** | Accept the residual cancellation risk, bounded by the 2000 ms statement timeout, **conditional on tests proving**: no writes; the slot is released; the pool connection is released or discarded safely; the backend query ends within the bound; no persistent leaked connections or unbounded database work. If these cannot be proven, stop and report. No switch to (b) or (c) |
| A-9.12 | **D6** | An Arabic factory-facing note about leaving the product type empty, in principle; **the exact wording goes to the founder for review**. The product type is not made mandatory. The staff-only SQL monitoring report is documentation, not an endpoint |
| A-9.13 | **E8** | The v2 §4.1 benchmark protocol. The provisional targets become **final G-Perf pass/fail criteria on the approved benchmark host only**: p95 ≤ 300 ms at 1,000 factories; p95 ≤ 1 s at 10,000; the worst case never reaches the 2 s timeout. Never presented as proof of production capacity. Cold runs and CP@5 stay report-only |
| A-9.14 | **O-8b, option (a)** | A dedicated local benchmark container, **subject to a resource review first**: host CPU, RAM and disk inspected; conservative limits proposed; exact container name, image digest, port and volume name stated; isolation from the development and test databases confirmed. **Nothing is created, restarted or removed until the founder approves those exact values** |

**Still open after A-9:** O-3b, O-4 (both before production enablement), O-1, O-5 to O-7, O-9, and the O-2 provenance mechanism (separate scope).

---

## 3. Stage gates under A-6

| Stage | May proceed? | Blocking entries |
|---|---|---|
| 6A.0 worktree and baseline | Yes | — |
| 6A.1 this record | Yes. Specification text that encodes recommendations waits | — |
| 6A.2 shared eligibility (no behaviour change) | Yes, with parity evidence | — |
| 6A.3 Python oracle | **Yes** (A-7, 2026-12-15) | — (was: D1, D4a final, D5, D7 and O-2, D12/D13/D14, E2; all decided by A-7) |
| 6A.4 SQL matcher and parity | **No: awaiting explicit implementation approval** (design blockers decided by A-8) | Implementation approval only. Earlier entry (superseded by A-8.1 and A-8.5): "E12 or O-12 (tie order); the O-2 provenance mechanism (migration, separate approval) before 'legacy MOQ' is computed in SQL". The O-2 provenance mechanism is now a separate later scope and does not block 6A.4 |
| 6A.5 API, service and controls | **Yes** (A-9, 2026-12-16) | — (was: D2, D3, E1, E3, E5, E6′, E7, E11; T-LIFE). L6 is conditional (A-9.11) |
| 6A.6 frontend | **Yes, after 6A.5 passes** (A-9) | 6A.5 acceptance (D6 decided by A-9.12) |
| 6A.7 benchmark | Preparation **yes**; timed runs **only on the approved container** | O-8b resource approval (A-9.14); 6A.5 and 6A.6 acceptance |
| 6A.8a evaluation utilities | Yes, in plain Python, with no thresholds and CP@5 report-only | E4 only if numpy or scipy is wanted |
| 6A.8b simulation and claims | **No** for claims | E10, E14, O-5 |
| 6A.9 final gate | After the stages above | — |
