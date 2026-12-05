# Phase 2 characterization tests and test-change register

Created in Phase 2 Step 2.0, on unchanged production code (base `77af054`).

## Rules

- `test_char_*.py` record the application's **current** behavior. They are not
  a statement that the behavior is correct.
- A test named `test_characterization_*` records behavior that a later Phase 2
  step deliberately changes. That step must invert or replace the test **in the
  same diff** as the production change, and say so in its review.
- A test without that prefix describes a **lasting guarantee**. A Phase 2 step
  may only change it with an explicit, reviewed reason.
- No `xfail` or `skip` markers: every test passes on the code it describes.
- `test_char_routes.py::ROUTES` must be updated in the same diff as any route
  change, with an explicit access class.

## Characterization tests in this folder

| Test | Current behavior | Step | Required change |
|---|---|---|---|
| `test_char_catalog.py::test_characterization_any_staff_role_can_write_catalog[viewer]` | Staff viewer can write the catalog | 2.7 | 403 on every write; database unchanged (`owner`/`member` cases stay allowed) |
| `test_char_identity.py::test_characterization_any_role_in_a_staff_org_is_staff` | Any role in any of several staff orgs = staff | 2.3, 2.7 | 2.3: one staff organization only; 2.7: graded staff roles |
| `test_char_identity.py::test_characterization_names_are_unique_but_case_sensitive` | Org names globally unique (case-sensitive) | 2.3 | Names not unique (Q2) |
| `test_char_identity.py::test_characterization_address_is_required` | Address mandatory | 2.3, 2.4 | Optional (Q12) |
| `test_char_identity.py::test_characterization_identity_schemas_ignore_unknown_fields` | Unknown fields silently dropped | 2.4, 2.5, 2.6 | 422 for unknown fields |
| `test_char_identity.py::test_characterization_database_accepts_any_type_and_role_text` | No CHECK on `type`/`role` | 2.3 | Inserts rejected by CHECK constraints |
| `test_char_identity.py::test_characterization_owner_can_add_a_member_directly_as_owner` | Direct add, any role, no consent | 2.6 | Invitations, member/viewer only |

## Done in Step 2.1 (same diff as the production change)

| Former test | Outcome |
|---|---|
| `test_characterization_access_token_carries_oldest_org_and_role` | Inverted: `test_access_token_has_a_session_id_and_no_org_or_role` |
| `test_characterization_login_without_memberships_has_no_org_claim` | Folded into the test above (user without memberships) |
| `test_characterization_login_into_a_foreign_organization_is_refused` | Deleted with organization selection at sign-in; guarantee moved to `tests/identity/test_access_layers.py::test_non_member_gets_404` |
| `test_characterization_me_reports_the_token_role_not_the_database` | Inverted: `test_me_reads_memberships_from_the_database` |
| `test_characterization_refresh_reissues_the_role_claim_from_the_database` | Replaced: `test_access_layers.py::test_role_change_and_removal_apply_on_the_next_request` |
| `test_characterization_refresh_after_removal_silently_drops_the_org` | Replaced: same test (removed member gets 404) |
| `test_characterization_access_token_survives_logout` | Inverted: `test_access_token_dies_with_logout` (401) |
| `test_characterization_access_token_survives_loss_of_email_verification` | Inverted: `test_email_change_ends_every_session` (401 on `/me` and `/v1/admin`, refresh refusal kept) plus `test_update_user_cannot_change_the_email` |
| `test_characterization_deleted_users_token` | Inverted: `test_deleted_users_token_gets_401_everywhere` (`/v1/admin` now 401) |
| `tests/identity/test_auth.py` (whole file) | Removed; every case re-expressed for the cookie and `sid` model in `test_sessions.py` (`/me`, expired token, rotation, reuse now revokes one session per D3, unknown token, logout) and `test_access_layers.py` (`require_role` replaced by `OrgAccess`) |
| `tests/identity/test_security.py` access-token tests | Rewritten for the claims of design 5.1 (T1) |
| `tests/identity/test_router.py` organization selection at verify (2 tests) | Replaced by `test_verify_rejects_an_organization_id` (422) |
| `tests/identity/test_router.py` refresh tests and body-token readers | Now read the cookie; reuse is tested after the recovery window closes (D19) |
| `tests/identity/test_repository.py` session tests | Rewritten for `sessions` + `refresh_tokens`; `test_user_update_refuses_email` added |
| `tests/identity/test_service.py::test_login_refuses_an_unverified_account` | Now calls `SessionService.login(user_id)` |
| `tests/test_email_identity_migration.py` | Re-checked with `7a3e9c1b5d20` as head: passes unchanged |
| `test_char_catalog.py` | `_login` uses `SessionService`; the forged-claims test forges `org`/`role` claims on a live-session token (still 403) |
| `test_char_routes.py` | `POST /v1/auth/logout-all` added (authenticated); T3 cookie-alone test added |

Fixture note: `test_char_catalog.py::staff_user` (and the helpers that create
staff organizations in `test_char_identity.py`) create a new staff
organization per call. Step 2.3 introduces the single-staff-organization index
and must adapt them to reuse the one staff organization.

## Existing tests outside this folder that later steps must update

| Test | Depends on | Step |
|---|---|---|
| `tests/identity/test_service.py::test_create_organization_duplicate_name` | Unique organization names | 2.3 / 2.4 |
| `tests/identity/test_service.py::test_add_member_success`, `test_add_member_rejects_non_owner`, `test_add_member_unknown_email`, `test_add_member_duplicate` | Direct member add (`MemberAdd`) under test | 2.6 |
| `tests/identity/test_service.py::test_change_member_role_success`, `test_change_member_role_rejects_non_owner`, `test_remove_member_success`, `test_list_members_success` | `add_member(MemberAdd)` used as setup | 2.6 (re-seed memberships another way; assertions stay) |

Other tests that call `create_access_token`, `login(..., organization_id)` or
`MemberAdd` must be re-checked by the step that changes those interfaces.
