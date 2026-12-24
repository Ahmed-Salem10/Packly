"""Step 2.8 (B2): repository tenant-scoping inventory.

Every public repository method is listed here. In the repositories that read
or write tenant data (memberships, invitations) each method must take the
organization id, except the listed user-scoped methods, each with its reason:
they are keyed on the signed-in user's own id, never on an id from the URL.
``AdminRepository`` is the documented exception: staff reads across tenants,
behind ``StaffAccess`` (tests/test_admin_organizations.py).

Adding, removing or renaming a method fails ``test_inventory_is_exact`` until
it is classified here, in the same diff.
"""

import inspect

from packly.modules.catalog import repository as catalog
from packly.modules.identity import repository as identity

ORG_PARAMS = {"org_id", "organization_id"}
TENANT_REPOSITORIES = {"InvitationRepository", "MembershipRepository"}

USER_SCOPED = {
    ("InvitationRepository", "find_for_invitee"): "the caller's own invitations",
    ("InvitationRepository", "list_for_invitee"): "the caller's own invitations",
    ("MembershipRepository", "get_user_memberships"): "the caller's own memberships",
    ("MembershipRepository", "list_for_me"): "the caller's own memberships",
    (
        "MembershipRepository",
        "owned_types",
    ): "one-organization rule: every org a user owns",
    ("MembershipRepository", "user_is_platform_staff"): "staff check for the caller",
}

INVENTORY = {
    "AdminRepository": {
        "get_tenant",
        "list_audit_events_page",
        "list_tenants_page",
        "lock_tenant",
    },
    "InvitationRepository": {
        "count_live_pending",
        "create",
        "find_for_invitee",
        "get",
        "is_member_email",
        "list_for_invitee",
        "list_pending_page",
        "lock_for_invitee",
        "pending_for_email",
        "set_status",
    },
    "MembershipRepository": {
        "count_members",
        "count_owners",
        "create_membership",
        "delete_member",
        "delete_membership",
        "get_membership",
        "get_organization_memberships",
        "get_user_memberships",
        "list_for_me",
        "list_members_page",
        "member_list_row",
        "membership_row",
        "owned_types",
        "set_role",
        "update_membership",
        "user_is_platform_staff",
    },
    "OrganizationRepository": {
        "create_organization",
        "delete_organization",
        "get_organization_by_id",
        "get_organization_for_update",
        "get_user_organizations",
        "list_member_organizations",
        "update_organization",
    },
    "SessionRepository": {
        "clear_all_expired_recovery",
        "clear_expired_recovery",
        "create_session",
        "create_token",
        "delete_ended_sessions",
        "find_token",
        "is_session_live",
        "lock_session",
        "lock_successor",
        "lock_token",
        "lock_user",
        "mark_used",
        "password_hash",
        "revoke_all_for_user",
        "revoke_session",
        "set_password_hash",
        "touch_session",
        "transaction_isolation",
        "user_verified_at",
    },
    "UserRepository": {
        "create_user",
        "delete_user",
        "get_credentials",
        "get_user_by_email",
        "get_user_by_google_subject",
        "get_user_by_id",
        "get_user_by_phone",
        "link_google",
        "set_email_unverified",
        "update_user",
    },
    # Phase 4, Step 4.2: capability writes moved to catalog.capabilities.
    "CapabilityRepository": {"get_by_id"},
    "FactoryRepository": {
        "create_factory",
        "get_by_id",
        "get_by_org_id",
        "get_by_wa_phone",
        "get_with_capabilities",
        "list_query",
        "update_factory",
    },
}


def _methods() -> dict[str, dict[str, list[str]]]:
    found: dict[str, dict[str, list[str]]] = {}
    for module in (identity, catalog):
        for name, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ != module.__name__ or not name.endswith("Repository"):
                continue
            found[name] = {
                method: [p for p in inspect.signature(fn).parameters if p != "self"]
                for method, fn in inspect.getmembers(cls, inspect.isfunction)
                if not method.startswith("_")
            }
    return found


def test_inventory_is_exact():
    assert {cls: set(methods) for cls, methods in _methods().items()} == INVENTORY


def test_tenant_repositories_always_take_the_organization():
    unscoped = {
        (cls, method)
        for cls, methods in _methods().items()
        if cls in TENANT_REPOSITORIES
        for method, params in methods.items()
        if not ORG_PARAMS & set(params)
    }
    assert unscoped == set(USER_SCOPED)


def test_user_scoped_methods_take_the_user():
    methods = _methods()
    for cls, method in USER_SCOPED:
        assert "user_id" in methods[cls][method], (cls, method)
