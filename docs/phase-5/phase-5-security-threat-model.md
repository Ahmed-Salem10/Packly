# Phase 5: RFQ, quotations, award and orders — security threat model (Phase 5A, revision 4)

Planning only. Test IDs refer to `phase-5-test-plan.md`; invariants (INV-nn)
to `phase-5-data-model.md` section 4. Written to the founder decisions
approved on 2026-12-09 (decision register sections 1 and 2; none open),
including PD5-13 and PD5-53 roles, PD5-21 open quotations, PD5-20 and PD5-54
partial quotations, PD5-35 conflict of interest, PD5-42 VAT, PD5-14 and
PD5-56 staff read-only, PD5-55 tombstones and PD5-57 history.

## 1. Assets, boundaries, actors

**Assets:** RFQ specifications and attachments (buyer confidential);
quotation prices, terms and attachments (factory confidential and
competitively sensitive); award decisions and orders; the invitation list
(the buyer's supplier choices); factory directory data; audit and order
history; idempotency replay bodies.

**Trust boundaries:** browser ↔ API (bearer token); buyer ↔ factory
organization (data crosses only through an invitation, a submitted revision,
or an order); factory ↔ factory (nothing crosses); staff ↔ tenants (read-only,
audited support routes); API ↔ worker; API ↔ file storage and scanner.

**Actors:** buyer and factory users by role (PD5-13); other tenants; staff
(read-only, audited support access, PD5-14); anonymous callers; the worker.

## 2. Threats, mitigations, tests

| ID | Threat | Mitigation | Tests |
|---|---|---|---|
| TM-01 | Cross-tenant read or write (IDOR by guessing UUIDs) | typed access dependencies; queries join the organization from the dependency; 404 for foreign resources; composite tenant FKs (INV-02) | S-01, S-10 |
| TM-02 | A factory reads a competitor's invitation, quotation, prices or identity | factory routes reach data only through the factory's own invitation; comparison and quotation reads exist only on buyer routes; no invitee counts on factory routes | S-02, S-03 |
| TM-03 | A non-invited or revoked factory reads an RFQ or its attachments | invitation must exist and not be revoked (404), also for downloads | S-03, S-06 |
| TM-04 | Privilege escalation: a viewer or member performs a binding action (publish, close or cancel an RFQ; submit, revise or withdraw a quotation; award; confirm, decline, complete or cancel an order) | role per transition (workflows section 7, PD5-13, PD5-53); `owner_required` on every owner-only route; the frontend hides nothing the server allows and allows nothing the server refuses | S-04, U-05 |
| TM-05 | Staff change commercial data, or read it without accountability | no staff write route (FR-STF-03); `OrgAccess` keeps staff out of organization routes; read-only staff routes for every staff role, with a support reason and an audit event per read committed before the response; a read that cannot be audited fails (PD5-14, PD5-56) | S-05, S-14, I-STF-01–05 |
| TM-06 | Mixing IDs across parents | parent-scoped queries; composite FKs (INV-06, INV-11, INV-13, INV-14) | S-10, DB-06, DB-11 |
| TM-07 | File bypass: unscanned download, another organization's file, deleting a referenced file, wrong purpose, a superseded or withdrawn revision's file | composite FKs to `files(id, organization_id)`; purpose check; scan check; buyer downloads only of submitted or superseded revisions of submitted or withdrawn quotations, never drafts; FK RESTRICT + `DELETE_HOOKS` (INV-18) | S-06, S-07, DB-18 |
| TM-08 | Tampering with submitted offers or agreed orders | immutability triggers (INV-08, INV-15), append-only events (INV-16) | DB-08, DB-15, DB-16 |
| TM-09 | Client-supplied totals manipulated | server computes totals; line CHECKs and the submit trigger re-verify (INV-09) | U-01–U-03, DB-09 |
| TM-10 | Races: two winners, two orders, confirmation after cancellation | lock order, version guards, partial uniques, `UNIQUE(award_id)` | C-01, C-02, C-06, C-07 |
| TM-11 | Replay or duplicate requests | user-scoped idempotency keys on creates; versions on transitions; replay only after the access check | I-AWD-06, C-06, S-13 |
| TM-12 | Directory scraping | member or owner of a buyer organization only; listed, verified factories only; public field list enforced by the response schema; quota; no contact details | S-09, I-DIR-02, I-DIR-03 |
| TM-13 | Invitation spam to factories | ≤ 20 per request, ≤ 30 active per RFQ, `rfq_invite` quota; factories opt in (PD5-40) and can unlist | S-09, I-INV-04 |
| TM-14 | Price harvesting by a fake buyer | opt-in listing; factories choose to accept; buyer name shown; quotas; **residual**, larger without sealed bidding | — |
| TM-15 | Insider with membership in both organizations | refusal at invitation and at award (including re-awards) for shared **current** members (PD5-35), checked under both organizations' share locks so a concurrent membership addition is serialised; a member who joins after the invitation is caught at award; former members (memberships are hard-deleted) and members who join after the award are not checked — **accepted residual risk** (PD5-35); with open quotations an insider can see competing prices during the round (accepted with PD5-21) | I-INV-06, I-AWD-04, C-12 |
| TM-16 | Sensitive data in email, notifications, logs or audit | UUID-only notification data; templates without prices or terms; identifier-only audit metadata (CHECK); ID-only logs | S-08, S-11 |
| TM-17 | Stored XSS through free text and file names | React escapes text; no HTML rendering of user text; email templates escape; `Content-Disposition: attachment`, `nosniff` | F-07, S-06 |
| TM-18 | Oversized payloads | field limits, list caps, `extra = forbid` | I-RFQ-02, I-QUO-02 |
| TM-19 | CSRF on new writes | bearer-only authentication on Phase 5 routes | S-12 |
| TM-20 | Notification failure corrupting business state | notifications and email jobs written in the business transaction; delivery runs later; delivery writes no business tables | OP-01, OP-02 |
| TM-21 | Replay bodies with commercial data kept forever | 7-day retention (PD5-31) | OP-06 |
| TM-22 | Verification revoked during invitation or award | eligibility checked under the organization share lock, which serialises with the revocation's `FOR UPDATE` | C-09 |
| TM-23 | Late submission through a lock wait (a transaction that started before the deadline commits after it) | database clock read after the locks (PD5-43); submit trigger sets and checks `submitted_at` (INV-21) | C-11, DB-21 |
| TM-24 | Price shopping during an open round: a buyer passes one factory's price to another while revisions are possible | factories never see each other's data in Packly (TM-02); every revision is kept and visible to the buyer; **accepted business risk** of open bidding (PD5-21); sealed bidding recorded as a post-launch experiment | S-02 |
| TM-25 | Early close to cut a round short in favour of one factory | early close is visible to every invitee (notification, audit); after close no factory can revise, including the favoured one | I-RFQ-08 |
| TM-26 | A declined factory keeps reading the buyer's specifications | by design for the life of the RFQ (PD5-01: history of what it declined); revocation removes access at once; **residual** (the buyer may revoke only pending or accepted invitations) | S-03 |
| TM-27 | Completion-request spam or pressure on the buyer | once per order, factory member or owner only, quota `order_write`; the buyer is never forced to complete | I-ORD-11 |
| TM-28 | Hidden price assumptions (VAT included or not) mislead the buyer | prices and charges always excluding VAT; VAT treatment declared by the factory and checked for consistency (not verified); totals excluding and including VAT side by side; no tax claim (PD5-42) | I-QUO-12, I-AWD-01, F-04 |
| TM-29 | A partial quotation looks cheaper than a complete one | omitted items shown "not quoted", never zero; coverage and `like_for_like` flags kept in every sort; the award dialog lists excluded items (PD5-20, PD5-54) | U-09, I-AWD-01, I-AWD-11, F-05 |
| TM-30 | A superseded or withdrawn revision is mistaken for an active offer | `is_current`, `offer_state` and "superseded" / "withdrawn" labels; the comparison and the award use only the current revision; the stale-award guard (`revision_superseded`) | I-AWD-03, I-AWD-12, F-05 |
| TM-31 | Staff audit or support responses expose more than needed | audit metadata identifiers and enums only (CHECK); no query text; drafts never shown; staff reads limited to exact-number search and the named records | S-11, S-14 |
| TM-32 | A late retry after key retention creates a duplicate (E02, E11, capability create) | permanent minimal tombstone: the key row is kept without its body and answers `idempotency_key_expired`, never re-executing (PD5-55) | OP-06, OP-08 |

## 3. Residual risks

- Price harvesting by a determined fake buyer (TM-14) is limited, not prevented; buyer verification is a future feature.
- Former members and memberships created after an award are not checked (TM-15) — accepted by the founder (PD5-35).
- Open quotations allow price shopping during the round (TM-24) — accepted by the founder (PD5-21).
- Staff of every role, viewers included, can read commercial data for support; misuse is detectable through the audit trail, not prevented (TM-05, PD5-56).
- Owner-only binding actions make an organization depend on its owners' availability (PD5-53); members cannot submit, publish or complete in their absence.
- Permanent idempotency tombstones keep user IDs, keys and request hashes indefinitely, without commercial content (PD5-55).
- Tax treatment is not validated by a professional; only VAT is modelled (PD5-42).
- A buyer may share prices outside Packly after the round; the product cannot prevent it.
- A buyer may never complete a delivered order; the factory can only request completion (PD5-50) or cancel, and has no other recourse in Packly (PD5-30).
- Unilateral cancellation after confirmation has no consequence inside Packly beyond its permanent, visible record (PD5-29).

## 4. Critical risk analysis (assignment section 12)

| ID | Scenario | Business impact | Prevention | Detection | Recovery | Automated test |
|---|---|---|---|---|---|---|
| RK-01 | A factory submits after the deadline | unfair advantage; dispute | locks, then the database clock in a separate statement (PD5-43); submit trigger (INV-21); effective status independent of the job | `packly_submissions_refused_total{reason}`; every `submitted_at` < deadline | none needed: the write never happens | I-QUO-05, C-03, C-11, DB-21 |
| RK-02 | Buyer changes specifications after quotations exist | quotes no longer match | published RFQs frozen by trigger (INV-03); only deadline extension | trigger exceptions logged as 500 alarms | cancel and duplicate | DB-03, I-RFQ-06 |
| RK-03 | A factory changes a quotation after submission | award on different terms | immutable revisions (INV-08); new revisions only, before close | revision history (factory), revision numbers (buyer) | award names the revision | DB-08, I-QUO-07 |
| RK-04 | Buyer awards a stale revision | order on replaced terms | award requires `revision_id` = current; after close no new revision can appear | `awards_total{result="conflict"}` | client reloads | I-AWD-03, C-02 |
| RK-05 | Two awards race | two winners | RFQ exclusive lock; partial unique; `UNIQUE(quotation_id)` | second request 409 | none needed | C-01, DB-12 |
| RK-06 | Revocation races a submission | a revoked factory's quote counted | both lock the invitation; revoke refuses after a submission (PD5-33); submit requires `accepted` | audit order | the loser gets 409 | C-08 |
| RK-07 | Notification job retried, duplicates sent | spam | notifications written once per transaction; email dedupe and provider key (existing) | delivery records | none needed | OP-02 |
| RK-08 | Email fails after an award | factory unaware | award committed independently; in-app notification exists; email retried 8 times; dead jobs visible | email-delivery alerts | operator requeues; in-app and order list remain | OP-01 |
| RK-09 | Order created twice after a retry | duplicate obligation | one transaction; `UNIQUE(award_id)`; idempotent replay | constraint violation as 500 alarm | none needed | C-06, DB-14 |
| RK-10 | Source quotation changes after the order | disagreement | immutable revisions; typed copies and hash; the order never reads its source | snapshot hash check | none needed | DB-15, I-ORD-05, U-07 |
| RK-11 | Cross-tenant access to RFQs or quotations | breach | TM-01, TM-06 | 404s; access logs | revoke sessions; incident process | S-01, S-10 |
| RK-12 | A factory reads another factory's data | competitive breach | TM-02 | — | as RK-11 | S-02 |
| RK-13 | A buyer reads another buyer's order | breach | order routes require the path organization to be a party | — | as RK-11 | S-01 |
| RK-14 | Commercial commitment without permission | unauthorised obligation | owner-only binding actions (PD5-13, PD5-53); matrix sweep | audit shows actor | cancel the order with a reason | S-04 |
| RK-15 | A migration fails part-way | broken schema | one transaction per migration; no backfill; downgrades refuse with data | CI up/down/up and `alembic check` | rollback; production restore from backup (Phase 4 P8) | OP-04, OP-05 |
| RK-16 | Rounding produces inconsistent totals | disputes | one rule, Decimal only, database re-checks | submit trigger refusals | new revision | U-01–U-03, DB-09 |
| RK-17 | File access bypasses authorisation or scanning | malware, leak | scoped routes, scan and purpose checks, composite FKs, delete refusal | scanner metrics; audit of cross-organization views | remove the file | S-06, S-07, DB-18 |
| RK-18 | Deadline close and submission race | dispute | RFQ lock serialisation and the clock rule (architecture section 4.3) | audit timestamps | none needed | C-03, C-11 |
| RK-19 | The factory declines or cancels an awarded order | buyer loses the supplier | the award ends and the RFQ returns to `closed` (PD5-39); the buyer may award another eligible quotation | `order.declined` / `order.cancelled` notifications, audit | award another or cancel the RFQ | I-ORD-03, I-ORD-09 |
| RK-20 | RFQ cancelled after quotations were submitted | wasted effort | reason required; every invited factory notified; quotations frozen | audit `rfq.cancelled` | duplicate to re-issue | I-RFQ-09 |
| RK-21 | The buyer never completes a delivered order | factory's work unrecorded | completion request with timestamp and notification (PD5-50) | `order.completion_requested` events without completion (runbook query) | outside Packly; either owner may cancel with reason and note | I-ORD-11 |
| RK-22 | VAT stated inconsistently between factories | wrong award decision | declared VAT treatment, rate consistency CHECK, totals excluding and including VAT | comparison labels | new revision before close | I-QUO-12, U-02 |
| RK-23 | Duplicate drafts or capabilities after idempotency expiry | clutter, duplicate profile data | tombstone (PD5-55) | `idempotency_key_expired` responses | delete the duplicate draft | OP-08 |
| RK-24 | Staff reads data without a support need | confidentiality breach | read-only routes, reason code, audit fails closed, rate limit | audit `staff.sourcing_*` review | revoke the staff membership | I-STF-01–05, S-14 |
| RK-25 | An award misses a submission that was still committing at the deadline | unfair award | award records the close under the RFQ exclusive lock, which waits for the submission's shared lock | — | none needed | C-13 |

## 5. Deployment prerequisites inherited

Phase 5 adds no infrastructure. It inherits the open Phase 4 release
conditions P1–P8 (hosting, file volume backups, real Resend, image check,
limiter decision, scanner deployment and benchmark, alerting, restore
rehearsal); the Phase 5 tables join the backup scope of P2 and the restore
rehearsal of P8. Phase 4 itself is not production-ready.
