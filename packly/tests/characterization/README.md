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
| `test_char_identity.py::test_characterization_access_token_carries_oldest_org_and_role` | Token has `org`/`role` from the oldest membership; no `sid` | 2.1 | No `org`/`role` claims; `sid` present |
| `test_char_identity.py::test_characterization_login_without_memberships_has_no_org_claim` | `org`/`role` claims are null | 2.1 | Claims absent |
| `test_char_identity.py::test_characterization_login_into_a_foreign_organization_is_refused` | `login(user, organization_id)` refuses a foreign org | 2.1 | Delete with organization selection at sign-in; guarantee moves to org routes (non-member → 404) |
| `test_char_identity.py::test_characterization_me_reports_the_token_role_not_the_database` | `/me` echoes token org/role | 2.1 | `/me` lists memberships read from the database |
| `test_char_identity.py::test_characterization_refresh_reissues_the_role_claim_from_the_database` | Refresh re-issues `role` from the DB | 2.1 | Replace: role change applies on the next org request |
| `test_char_identity.py::test_characterization_refresh_after_removal_silently_drops_the_org` | Refresh after removal succeeds with no org | 2.1 | Replace: tokens carry no org authority; removed member gets 404 on org routes |
| `test_char_identity.py::test_characterization_access_token_survives_logout` | Access token works after logout | 2.1 | **401** (sid + per-request session check) |
| `test_char_identity.py::test_characterization_access_token_survives_loss_of_email_verification` | Access token works after email verification is lost; refresh refused | 2.1 | Access token **401** (to be confirmed in the 2.1 auth design); refresh refusal **preserved** |
| `test_char_identity.py::test_characterization_deleted_users_token` | `/me` 401, `/v1/admin` 403 for a deleted user | 2.1 | `/me` 401 **preserved**; `/v1/admin` becomes **401** |
| `test_char_identity.py::test_characterization_any_role_in_a_staff_org_is_staff` | Any role in any of several staff orgs = staff | 2.3, 2.7 | 2.3: one staff organization only; 2.7: graded staff roles |
| `test_char_identity.py::test_characterization_names_are_unique_but_case_sensitive` | Org names globally unique (case-sensitive) | 2.3 | Names not unique (Q2) |
| `test_char_identity.py::test_characterization_address_is_required` | Address mandatory | 2.3, 2.4 | Optional (Q12) |
| `test_char_identity.py::test_characterization_identity_schemas_ignore_unknown_fields` | Unknown fields silently dropped | 2.4, 2.5, 2.6 | 422 for unknown fields |
| `test_char_identity.py::test_characterization_database_accepts_any_type_and_role_text` | No CHECK on `type`/`role` | 2.3 | Inserts rejected by CHECK constraints |
| `test_char_identity.py::test_characterization_owner_can_add_a_member_directly_as_owner` | Direct add, any role, no consent | 2.6 | Invitations, member/viewer only |

Fixture note: `test_char_catalog.py::staff_user` (and the helpers that create
staff organizations in `test_char_identity.py`) create a new staff
organization per call. Step 2.3 introduces the single-staff-organization index
and must adapt them to reuse the one staff organization.

## Existing tests outside this folder that later steps must update

| Test | Depends on | Step |
|---|---|---|
| `tests/identity/test_auth.py::test_me_returns_user_and_role` | `/me` `role`/`organization_id` from the token | 2.1 |
| `tests/identity/test_auth.py::test_wrong_role_is_403` | `require_role` (token-trusting, removed) | 2.1 |
| `tests/identity/test_auth.py::test_me_expired_token_is_401` | `create_access_token(user_id, org_id, role)` signature | 2.1 |
| `tests/identity/test_security.py::test_access_token_roundtrip` | `org`/`role` claims | 2.1 |
| `tests/identity/test_security.py::test_access_token_without_org` | `org` claim | 2.1 |
| `tests/identity/test_security.py::test_expired_token_rejected` | `create_access_token` signature | 2.1 |
| `tests/identity/test_router.py::test_verify_with_an_organization_the_user_is_not_in_is_403` | `organization_id` at OTP verify | 2.1 |
| `tests/identity/test_router.py::test_verify_selects_the_requested_membership` | `organization_id` at OTP verify; `org`/`role` claims | 2.1 |
| `tests/identity/test_service.py::test_create_organization_duplicate_name` | Unique organization names | 2.3 / 2.4 |
| `tests/identity/test_service.py::test_add_member_success`, `test_add_member_rejects_non_owner`, `test_add_member_unknown_email`, `test_add_member_duplicate` | Direct member add (`MemberAdd`) under test | 2.6 |
| `tests/identity/test_service.py::test_change_member_role_success`, `test_change_member_role_rejects_non_owner`, `test_remove_member_success`, `test_list_members_success` | `add_member(MemberAdd)` used as setup | 2.6 (re-seed memberships another way; assertions stay) |
| `tests/test_email_identity_migration.py` (rolled-back `upgrade()`/`downgrade()` of `5f1c2a9e7d40`) | Phase 1 migration run while the database is at head | 2.3 (re-check once a newer head exists) |

Other tests that call `create_access_token`, `login(..., organization_id)` or
`MemberAdd` must be re-checked by the step that changes those interfaces.
