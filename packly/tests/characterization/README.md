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

None remain: every Phase 2 characterization test has been inverted or
replaced by the step that changed its behavior (sections below).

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

## Done in Step 2.3 (same diff as the production change)

| Former test | Outcome |
|---|---|
| `test_characterization_names_are_unique_but_case_sensitive` | Inverted: `test_organization_names_are_not_unique` (service and repository accept repeated names, any case) |
| `test_characterization_database_accepts_any_type_and_role_text` | Inverted: `test_database_rejects_unknown_type_and_role_text` (CHECK constraints) |
| `test_characterization_any_role_in_a_staff_org_is_staff` | Renamed `test_characterization_any_role_in_the_staff_org_is_staff` (one staff organization; still changes in 2.7) plus the lasting `test_only_one_staff_organization_can_exist` |
| `test_char_catalog.py::staff_user`, `test_char_identity.py::_staff_member` | Reuse the single staff organization (created on first use) |
| `tests/identity/test_service.py::test_create_organization_duplicate_name` | Inverted: `test_create_organization_allows_duplicate_names`; `OrganizationAlreadyExistsError` and the name pre-check removed |
| `tests/identity/test_repository.py::test_organization_create_and_get` | Lookup by name removed with `get_organization_by_name` (ambiguous once names repeat) |

## Done in Step 2.4 (same diff as the production change)

| Former test | Outcome |
|---|---|
| `test_characterization_address_is_required` | Inverted: `test_address_is_optional` (schema; API in `tests/test_organizations.py`) |
| `test_characterization_identity_schemas_ignore_unknown_fields` | Split: the organization part inverted as `test_organization_schemas_reject_unknown_fields` (422; also `OrganizationUpdate`) plus `test_organization_create_refuses_other_types`; the member part kept as `test_characterization_member_schemas_ignore_unknown_fields` (2.5, 2.6) |
| `tests/identity/test_service.py::test_create_organization_rejects_staff` | The schema now refuses `staff` (422); the test builds the request with `model_construct` to prove the service refuses it again |
| `test_char_routes.py::ROUTES` | Four organization routes added (classes `authenticated`, `org_viewer`, `org_owner`) |

## Done in Step 2.5 (same diff as the production change)

| Former test | Outcome |
|---|---|
| `test_characterization_member_schemas_ignore_unknown_fields` | Split: the `MemberRoleUpdate` half inverted as `test_member_role_update_rejects_unknown_fields` (422; API in `tests/test_members.py`); the `MemberAdd` half kept as `test_characterization_member_add_ignores_unknown_fields` (2.6) |
| `test_char_routes.py::ROUTES` | Four member routes added (classes `org_viewer`, `org_owner` and the new `org_viewer_self_or_owner` for DELETE); the anonymous and refresh-cookie tests also substitute `{user_id}` |
| `tests/test_organizations.py::test_matrix_covers_every_actor_and_org_route` | `org_*` routes now equal the 2.4 matrix plus `tests/test_members.py::MEMBER_ROUTES` (assertion otherwise unchanged) |
| `test_owner_of_a_cannot_manage_or_list_members_of_b`, `test_owner_of_a_cannot_reach_a_member_of_b_through_org_a`, `test_a_member_cannot_remove_other_members`, `test_owner_can_demote_another_owner_while_one_remains` | Pass unchanged on the rewritten `change_member_role` / `remove_member` (`ActorNotMemberError` is a `PermissionDeniedError`) |

## Existing tests outside this folder that later steps must update

| Test | Depends on | Step |
|---|---|---|
| `tests/identity/test_service.py::test_add_member_success`, `test_add_member_rejects_non_owner`, `test_add_member_unknown_email`, `test_add_member_duplicate` | Direct member add (`MemberAdd`) under test | 2.6 |
| `tests/identity/test_service.py::test_change_member_role_success`, `test_change_member_role_rejects_non_owner`, `test_remove_member_success`, `test_list_members_success` | `add_member(MemberAdd)` used as setup | 2.6 (re-seed memberships another way; assertions stay) |

Other tests that call `create_access_token`, `login(..., organization_id)` or
`MemberAdd` must be re-checked by the step that changes those interfaces.

## Done in Step 2.6 (same diff as the production change)

The direct add (`IdentityService.add_member`, `MemberAdd`) had no HTTP route
and is removed; people join only by accepting an invitation.

| Former test | Outcome |
|---|---|
| `test_char_identity.py::test_characterization_member_add_ignores_unknown_fields` | Inverted: `test_invitation_create_rejects_unknown_fields` (HTTP 422 in `tests/test_invitations.py`) |
| `test_char_identity.py::test_characterization_owner_can_add_a_member_directly_as_owner` | Inverted: `test_there_is_no_direct_add_and_invitations_never_grant_owner` |
| `tests/identity/test_service.py::test_add_member_success` | Replaced: `test_accepted_invitation_creates_the_membership` |
| `tests/identity/test_service.py::test_add_member_rejects_non_owner` | Replaced: `test_invitation_rejects_non_owner` |
| `tests/identity/test_service.py::test_add_member_unknown_email` | Replaced: `test_invitation_to_an_unregistered_address_is_pending` (by design an invitation does not reveal whether an address is registered) |
| `tests/identity/test_service.py::test_add_member_duplicate` | Replaced: `test_invitation_refuses_an_existing_member` |
| `test_service.py::test_change_member_role_success`, `…_rejects_non_owner`, `test_remove_member_success`, `test_list_members_success`; `test_char_identity.py::test_owner_can_demote_another_owner_while_one_remains`, the `two_orgs` fixture | Re-seeded through `MembershipRepository.create_membership`; assertions unchanged. The cross-organization refusal now uses `InvitationService.create` (still `PermissionDeniedError`) |

## Done in Step 2.7 (same diff as the production change)

| Former test | Outcome |
|---|---|
| `test_char_catalog.py::test_characterization_any_staff_role_can_write_catalog` | Inverted: `test_staff_viewer_gets_403_on_every_catalog_write` (403, nothing written); `member`/`owner` kept as `test_staff_member_and_owner_can_write_catalog` |
| `test_char_identity.py::test_characterization_any_role_in_the_staff_org_is_staff` | Inverted: `test_staff_permissions_are_graded_by_role` |
| `tests/identity/test_members_service.py::test_staff_organization_is_not_found_for_every_mutation` (U8, Step 2.5) | Inverted: `test_staff_organization_follows_the_same_member_rules` |
| `tests/test_members.py::test_outsider_unknown_and_staff_orgs_answer_the_same_not_found` | Staff case now uses a non-staff caller (still 404); staff members: `tests/test_staff_team.py` |
| `tests/test_invitations.py::test_staff_organization_is_unreachable` | Now `…_for_non_staff` (tenant owner, 404); staff owners invite: `tests/test_staff_team.py` |
| `tests/test_organizations.py::test_unknown_and_foreign_ids_answer_the_same` | Staff organization: a tenant owner still gets 404; its own members may `GET` it (S4); `PATCH` stays 404 |
