# Phase 5 hardening review (Step 5.5)

Each threat of `phase-5-security-threat-model.md` checked against the code
and the tests that prove its mitigation. "Tests" name files under
`packly/tests/` (backend) and `frontend/e2e/` (browser). Reviewed on the
final Step 5.5 tree; results of every suite are in PROGRESS.md.

| Threat | Mitigation found in code | Evidence | Verdict |
|---|---|---|---|
| TM-01 cross-tenant read or write | `BuyerOrgAccess`, `FactoryOrgAccess`, `party_access`; every service query joins the path organization; composite tenant FKs | `phase5/test_route_sweep.py` (every Phase 5 route × 9 non-member identities, real ids, plus own-path reads; added in 5.5); per-module 404 tests in `test_rfq.py`, `test_award.py`, `test_orders.py`; `test_rfq_constraints.py::test_db02_*`; `e2e/access.spec.ts` | closed |
| TM-02 competitor data | factory routes read only through the factory's own invitation; no invitee count on factory routes | `test_quotations.py::test_other_factory_cannot_see_quotation`; route sweep (losing factory `g` and uninvited `h`); `e2e/access.spec.ts` | closed |
| TM-03 non-invited or revoked factory | invitation must exist and not be revoked, also for downloads | `test_invitations.py::test_revoke`, `::test_attachment_download_is_audited`; route sweep (`h`) | closed |
| TM-04 privilege escalation | owner checks in the routers (`require_owner`, 403 `owner_required`); order roles per transition in the service | `test_rfq.py::test_viewer_is_read_only`, `::test_member_allowed_and_owner_only_actions`; `test_quotations.py::test_submit_and_withdraw_are_owner_only`; `test_orders.py::test_role_and_side_sweep`; `e2e/access.spec.ts` (member award disabled, viewer without order actions) | closed |
| TM-05 staff change or unaccountable read | no staff write route; staff routes are GET only, require a reason and audit before data; audit failure fails the read | `phase5/test_staff_support.py` (I-STF-01–05, S-05, S-14), route sweep (three staff roles on every organization route); characterization route inventory (5 staff routes, `staff_viewer`) | closed |
| TM-06 mixing ids across parents | parent-scoped queries; composite FKs | `test_quotation_constraints.py::test_db06_*`, `::test_db11_*`; `test_award_constraints.py::test_db14_*`; `test_orders.py::test_no_transition_reaches_another_partys_order`; route sweep own-path test | closed |
| TM-07 file bypass | composite FKs to `files(id, organization_id)`; purpose and scan checks; `ensure_downloadable` | `test_rfq.py` (scan, `file_in_use`), `test_quotations.py::test_quotation_files`, `test_rfq_constraints.py::test_db18_*`; route sweep: a real and a random file id answer the same 404 (no existence oracle) | closed |
| TM-08 tampering with offers or orders | immutability triggers, append-only events | `test_quotation_constraints.py::test_db08_*`, `test_award_constraints.py::test_db15_*`, `::test_db16_*` | closed |
| TM-09 client totals | server computes; line CHECK and submit trigger re-verify | `test_money.py`, `test_quotations.py::test_amount_too_large_and_server_totals`, `test_quotation_constraints.py::test_db09_*` | closed |
| TM-10 races | lock order key → org → RFQ → invitation → quotation → award → order; versions; partial uniques; `UNIQUE(award_id)` | `test_sourcing_concurrency.py` (C-01–C-13), `test_order_concurrency.py` (C-07 and two more); 20/20 repeated runs (Step 5.4 gate) | closed |
| TM-11 replays | user-scoped keys; replay after the access check | `test_award.py` (S-13, I-AWD-06), `test_sourcing_concurrency.py::test_c06_*`, `test_invitations.py::test_invite_is_idempotent` | closed |
| TM-12 directory scraping | buyer member or owner only; verified and listed factories; public field list; quota | `test_directory.py` (S-09 public fields), `phase5/test_quotas.py` (`factory_directory`) | closed |
| TM-13 invitation spam | ≤ 20 per request, ≤ 30 active per RFQ, `rfq_invite` quota | `test_invitations.py::test_invitation_cap`, `::test_invite_quota_counts_invitations` | closed |
| TM-14 price harvesting by a fake buyer | opt-in listing; acceptance; buyer name shown; quotas | — | **residual** (accepted in design) |
| TM-15 insider in both organizations | refusal at invitation and award under both organizations' share locks | `test_invitations.py::test_conflict_of_interest`; `test_sourcing_concurrency.py::test_c12_*` | closed |
| TM-16 sensitive data in email, notifications, logs, audit | UUID-only notification data; templates without prices; audit CHECK allowlist; id-only logs | `phase5/test_sourcing_notifications.py` (S-08 over a full scenario, captured logs); `test_order_constraints.py` and `test_staff_support_constraints.py` (allowlist CHECK); `test_audit.py` samples | closed |
| TM-17 stored XSS | React escapes text; no HTML rendering of user text; `attachment` disposition and `nosniff` | header asserts in `test_rfq.py`, `test_award.py`, `test_staff_support.py`; no `dangerouslySetInnerHTML` in `frontend/src` (searched) | closed |
| TM-18 oversized payloads | field limits, list caps, `extra = forbid` (`StrictIn`) | `test_rfq.py`, `test_quotations.py::test_draft_validation` | closed |
| TM-19 CSRF | bearer-only on every protected route | `characterization/test_char_routes.py::test_refresh_cookie_alone_never_authenticates` (every route, Phase 5 included; S-12) | closed |
| TM-20 notification failure corrupting state | notification and email rows in the business transaction; delivery writes no business tables | `phase5/test_sourcing_notifications.py` (OP-01, OP-02) | closed |
| TM-21 replay bodies kept forever | 7-day retention job purges bodies | `phase5/test_idempotency_tombstone.py` (OP-06) | closed |
| TM-22 verification revoked during invite or award | eligibility under the organization share lock | `test_sourcing_concurrency.py::test_c09_*` | closed |
| TM-23 late submission through a lock wait | database clock read after the locks; submit trigger | `test_sourcing_concurrency.py::test_c11_*`, `test_quotation_constraints.py::test_db21_*` | closed |
| TM-24 price shopping during an open round | factories never see each other's data; revisions kept | — | **accepted business risk** (design) |
| TM-25 early close favouring a factory | early close notified to every invitee and audited; no revision after close | `test_invitations.py::test_close_and_cancel_notify_invitees_once` | closed |
| TM-26 declined factory keeps reading | by design for the RFQ's life; revocation removes access | `test_invitations.py::test_revoke` | **residual** (design, PD5-01) |
| TM-27 completion-request pressure | once per order; factory member or owner; `order_write` quota | `test_orders.py::test_completion_request*`; `phase5/test_quotas.py` (`order_write`) | closed |
| TM-28 hidden VAT assumptions | excluding-VAT prices; declared VAT; both totals shown | `test_quotation_constraints.py::test_db10_*`; `frontend/src/pages/rfq/award.test.tsx` | closed |
| TM-29 partial quotation looks cheaper | "not quoted" never zero; coverage flags; excluded items in the award dialog | `test_quotations.py::test_partial_quotation_marks_not_quoted`; `award.test.tsx` | closed |
| TM-30 superseded revision mistaken for active | `is_current`, labels; stale-award guard | `test_quotations.py::test_revise_supersedes`; `test_sourcing_concurrency.py::test_c02_*`; `e2e/award.spec.ts` | closed |
| TM-31 staff responses expose too much | identifiers and enums only; exact-number search; drafts never shown | `phase5/test_staff_support.py` (S-14, drafts 404) | closed |
| TM-32 late retry after retention | permanent tombstone answers `idempotency_key_expired` | `phase5/test_idempotency_tombstone.py` (OP-08 on E02, E11, admin factories, capability create) | closed |

## Findings of the review

1. **S-01 coverage was per module.** Added `phase5/test_route_sweep.py`,
   driven by the route inventory so a future Phase 5 route is swept
   automatically.
2. **S-09 covered two of eight quota keys.** Added `phase5/test_quotas.py`
   for the other six keys (eight routes); each refusal writes nothing.
3. **File content routes answer 404 `file_not_found`, not `not_found`.**
   This is the download code shared with the Phase 3 files routes, and the
   lookup is one query for every missing combination; the sweep proves a
   real and a random file id give the same body. No change; recorded as a
   deviation from S-01's wording ("the not-found body").

No new vulnerability was found. Residual risks TM-14, TM-24 and TM-26 stay
as accepted in the design.
