"""Route inventory: every HTTP operation the app serves, with its access class.

The inventory is built from the REGISTERED route tree (``app.routes``,
descending into included routers), not from the OpenAPI schema, so routes
hidden from the schema (``include_in_schema=False``, such as the framework's
documentation pages) are covered too. An unknown kind of route entry (a
mount, a websocket route, a new router wrapper) fails the test instead of
being skipped silently.

Any added, removed or reclassified operation makes this test fail, so a new
endpoint cannot ship without an explicit access decision. Phase 2 steps update
ROUTES in the same diff that changes the routes.

Access classes:
* public: no authentication.
* authenticated: any valid access token.
* staff_viewer / staff_member: platform staff with at least that staff
  role (``StaffAccess``, from the database; non-staff and lower roles get
  403). Graded since Step 2.7 (formerly one ``staff`` class).
* org_viewer / org_owner: a membership with at least that role in the
  organization named in the path (``OrgAccess``, from the database; others
  get 404, or 403 for a role too low). Since Step 2.4. On routes marked
  ``+staff_org`` the staff organization's own members also pass, with their
  staff role (Step 2.7, U8); elsewhere the staff organization is 404.
* org_viewer_self_or_owner: ``OrgAccess(viewer)``, then the service allows
  the caller on their own membership (leave) and owners on anyone else's;
  others get 403. Since Step 2.5 (member removal).
* staff_owner: platform staff owners only (Phase 4, vocabulary writes).
* factory_org_viewer / factory_org_member: ``FactoryOrgAccess``, a
  membership with at least that role in the path organization AND that
  organization is a factory; non-members and non-factory orgs get 404, a
  role too low 403. Since Phase 4, Step 4.1.
* buyer_org_viewer / buyer_org_member: ``BuyerOrgAccess`` (Phase 5), the
  same rule for buyer organizations; owner-only actions check the owner role
  in the router (403 ``owner_required``, PD5-53). Since Step 5.1.
* party_org_viewer: a membership with at least the viewer role in the path
  organization AND that organization is the order's buyer or factory
  (``orders.router.party_access``); others get 404. Since Step 5.3.
* party_org_side: party_org_viewer, and the path organization must be the
  side that has the transition (``orders.router.SideParty``; the other side
  gets 404, the matrix's "—"); roles are checked in the service (a viewer
  403, a member on an owner-only transition 403 ``owner_required``).
  Cancel is open to both sides. Since Step 5.4.
* flagged_buyer_org_member: a feature flag first (off: 404 for everyone,
  before authentication and without a database session, exactly like an
  unknown path), then buyer_org_member. The anonymous checks below run these
  routes with the flag on; ``tests/phase6/test_suggestions_api.py`` checks
  the flag-off answer. Since Phase 6A.5 (E1, decision record A-9.3).

Note: the framework documentation routes are listed because this inventory
is built from the test app. Production does not register them (Step 2.8, H3:
tests/test_api_docs.py).
"""

from typing import Any

import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient
from starlette.routing import BaseRoute, Route

from packly.core.config import get_settings
from packly.main import app

ROUTES: dict[tuple[str, str], str] = {
    # FastAPI documentation (hidden from the OpenAPI schema)
    ("GET", "/openapi.json"): "public",
    ("HEAD", "/openapi.json"): "public",
    ("GET", "/docs"): "public",
    ("HEAD", "/docs"): "public",
    ("GET", "/docs/oauth2-redirect"): "public",
    ("HEAD", "/docs/oauth2-redirect"): "public",
    ("GET", "/redoc"): "public",
    ("HEAD", "/redoc"): "public",
    # Provider webhook (Phase 3, Step 3.4): no session; authenticated by the
    # Svix signature (tests/runtime/test_email.py), 404 while unconfigured.
    # Hidden from the OpenAPI schema: it is not part of the frontend contract.
    ("POST", "/v1/webhooks/resend"): "public",
    # Health
    ("GET", "/healthz"): "public",
    ("GET", "/readyz"): "public",
    # Sign-in (Phase 1)
    ("POST", "/v1/auth/email/otp/request"): "public",
    ("POST", "/v1/auth/email/otp/verify"): "public",
    ("POST", "/v1/auth/register"): "public",
    ("POST", "/v1/auth/login"): "public",
    ("POST", "/v1/auth/password/reset"): "public",
    ("GET", "/v1/auth/options"): "public",
    ("GET", "/v1/auth/google/start"): "public",
    ("GET", "/v1/auth/google/callback"): "public",
    ("GET", "/v1/auth/google/pending"): "public",
    ("POST", "/v1/auth/google/register"): "public",
    # Refresh cookie, no bearer token (Step 2.1); CSRF-guarded like every
    # unsafe method under /v1/auth.
    ("POST", "/v1/auth/refresh"): "public",
    ("POST", "/v1/auth/logout"): "public",
    ("POST", "/v1/auth/logout-all"): "authenticated",
    # Current user
    ("GET", "/v1/me"): "authenticated",
    # Organizations (Step 2.4)
    ("POST", "/v1/organizations"): "authenticated",
    ("GET", "/v1/organizations"): "authenticated",
    ("GET", "/v1/organizations/{org_id}"): "org_viewer+staff_org",
    ("PATCH", "/v1/organizations/{org_id}"): "org_owner",
    # Members (Step 2.5)
    ("GET", "/v1/organizations/{org_id}/members"): "org_viewer+staff_org",
    ("PATCH", "/v1/organizations/{org_id}/members/{user_id}"): "org_owner+staff_org",
    ("DELETE", "/v1/organizations/{org_id}/members/{user_id}"): (
        "org_viewer_self_or_owner+staff_org"
    ),
    ("POST", "/v1/organizations/{org_id}/ownership-transfers"): "org_owner+staff_org",
    # Invitations (Step 2.6)
    ("POST", "/v1/organizations/{org_id}/invitations"): "org_owner+staff_org",
    ("GET", "/v1/organizations/{org_id}/invitations"): "org_owner+staff_org",
    (
        "DELETE",
        "/v1/organizations/{org_id}/invitations/{invitation_id}",
    ): "org_owner+staff_org",
    ("GET", "/v1/me/invitations"): "authenticated",
    # Notifications (Phase 3, Step 3.5): the caller's own rows only
    ("GET", "/v1/me/notifications"): "authenticated",
    ("GET", "/v1/me/notifications/unread-count"): "authenticated",
    ("POST", "/v1/me/notifications/{notification_id}/read"): "authenticated",
    ("POST", "/v1/me/notifications/read-all"): "authenticated",
    ("GET", "/v1/me/notification-preferences"): "authenticated",
    ("PUT", "/v1/me/notification-preferences"): "authenticated",
    # Operations (Phase 3, Step 3.7): members of the job's organization;
    # cancel: owners. Everything else is the same 404.
    ("GET", "/v1/operations/{operation_id}"): "authenticated",
    ("POST", "/v1/operations/{operation_id}/cancel"): "authenticated",
    # Files: OrgAccess (viewer reads; member uploads; owner or uploader deletes).
    ("GET", "/v1/organizations/{org_id}/files"): "authenticated",
    ("POST", "/v1/organizations/{org_id}/files"): "authenticated",
    ("GET", "/v1/organizations/{org_id}/files/{file_id}"): "authenticated",
    ("DELETE", "/v1/organizations/{org_id}/files/{file_id}"): "authenticated",
    ("GET", "/v1/organizations/{org_id}/files/{file_id}/content"): "authenticated",
    ("PUT", "/v1/organizations/{org_id}/logo"): "authenticated",
    ("POST", "/v1/me/invitations/{invitation_id}/accept"): "authenticated",
    ("POST", "/v1/me/invitations/{invitation_id}/decline"): "authenticated",
    # Staff catalog (graded in Step 2.7)
    ("POST", "/v1/admin/factories"): "staff_member",
    ("GET", "/v1/admin/factories"): "staff_viewer",
    ("GET", "/v1/admin/factories/{factory_id}"): "staff_viewer",
    ("PATCH", "/v1/admin/factories/{factory_id}"): "staff_member",
    ("POST", "/v1/admin/factories/{factory_id}/capabilities"): "staff_member",
    ("PATCH", "/v1/admin/capabilities/{capability_id}"): "staff_member",
    # Staff on tenant organizations (Step 2.7)
    ("GET", "/v1/admin/organizations"): "staff_viewer",
    ("GET", "/v1/admin/organizations/{org_id}"): "staff_viewer",
    ("GET", "/v1/admin/organizations/{org_id}/members"): "staff_viewer",
    ("PUT", "/v1/admin/organizations/{org_id}/verification"): "staff_member",
    ("GET", "/v1/admin/audit-events"): "staff_viewer",
    # Staff account controls and subscriptions (modules/accounts)
    ("GET", "/v1/admin/organizations/{org_id}/controls"): "staff_viewer",
    ("PUT", "/v1/admin/organizations/{org_id}/suspension"): "staff_member",
    ("PUT", "/v1/admin/organizations/{org_id}/rfq-block"): "staff_member",
    ("POST", "/v1/admin/organizations/{org_id}/subscriptions"): "staff_member",
    (
        "POST",
        "/v1/admin/organizations/{org_id}/subscriptions/{subscription_id}/cancel",
    ): "staff_member",
    ("DELETE", "/v1/admin/organizations/{org_id}"): "staff_owner",
    # Vocabulary (Phase 4, Step 4.0): any signed-in user reads the lists;
    # staff viewers read the admin views; only staff owners write (PD-14).
    ("GET", "/v1/vocabulary"): "authenticated",
    ("GET", "/v1/admin/vocabulary/unmapped"): "staff_viewer",
    ("POST", "/v1/admin/vocabulary/unmapped/{archive_id}/map"): "staff_owner",
    ("GET", "/v1/admin/vocabulary/{list_name}"): "staff_viewer",
    ("POST", "/v1/admin/vocabulary/{list_name}"): "staff_owner",
    ("PATCH", "/v1/admin/vocabulary/{list_name}/{value_id}"): "staff_owner",
    # Factory self-service profile (Phase 4, Step 4.1): FactoryOrgAccess,
    # members of a factory organization only (viewer reads, member writes);
    # everyone else, including buyer and staff orgs, gets the same 404.
    ("GET", "/v1/organizations/{org_id}/factory"): "factory_org_viewer",
    ("PUT", "/v1/organizations/{org_id}/factory"): "factory_org_member",
    # Phase 4, Step 4.2: capabilities and the dashboard overview.
    ("GET", "/v1/organizations/{org_id}/factory/overview"): "factory_org_viewer",
    # Step 4.3: the gallery.
    ("GET", "/v1/organizations/{org_id}/factory/gallery"): "factory_org_viewer",
    ("PUT", "/v1/organizations/{org_id}/factory/gallery"): "factory_org_member",
    # Step 4.4: verification. Writes on the factory side are owner-only in
    # the service (PD-18: a member gets 403 verification_owner_required).
    ("GET", "/v1/organizations/{org_id}/factory/verification"): "factory_org_viewer",
    (
        "POST",
        "/v1/organizations/{org_id}/factory/verification/requests",
    ): "factory_org_member",
    (
        "POST",
        "/v1/organizations/{org_id}/factory/verification/requests/{request_id}/documents",
    ): "factory_org_member",
    (
        "POST",
        "/v1/organizations/{org_id}/factory/verification/requests/{request_id}/withdraw",
    ): "factory_org_member",
    ("GET", "/v1/admin/verification/requests"): "staff_viewer",
    ("GET", "/v1/admin/verification/requests/{request_id}"): "staff_viewer",
    (
        "GET",
        "/v1/admin/verification/requests/{request_id}/documents/{file_id}/content",
    ): "staff_viewer",
    (
        "POST",
        "/v1/admin/verification/requests/{request_id}/documents/{file_id}/review",
    ): "staff_member",
    ("POST", "/v1/admin/verification/requests/{request_id}/approve"): "staff_member",
    (
        "POST",
        "/v1/admin/verification/requests/{request_id}/request-changes",
    ): "staff_member",
    ("POST", "/v1/admin/verification/requests/{request_id}/reject"): "staff_member",
    ("GET", "/v1/admin/verification/organizations/{org_id}"): "staff_viewer",
    ("POST", "/v1/admin/verification/organizations/{org_id}/revoke"): "staff_member",
    ("POST", "/v1/admin/verification/organizations/{org_id}/override"): "staff_owner",
    ("GET", "/v1/organizations/{org_id}/factory/capabilities"): "factory_org_viewer",
    ("POST", "/v1/organizations/{org_id}/factory/capabilities"): "factory_org_member",
    (
        "PATCH",
        "/v1/organizations/{org_id}/factory/capabilities/{capability_id}",
    ): "factory_org_member",
    (
        "DELETE",
        "/v1/organizations/{org_id}/factory/capabilities/{capability_id}",
    ): "factory_org_member",
    # Phase 5, Step 5.1: the buyer's RFQs (E01-E11). Publish, close and
    # cancel are owner-only (403 owner_required).
    ("GET", "/v1/organizations/{org_id}/rfqs"): "buyer_org_viewer",
    ("POST", "/v1/organizations/{org_id}/rfqs"): "buyer_org_member",
    ("GET", "/v1/organizations/{org_id}/rfqs/{rfq_id}"): "buyer_org_viewer",
    ("PUT", "/v1/organizations/{org_id}/rfqs/{rfq_id}"): "buyer_org_member",
    ("DELETE", "/v1/organizations/{org_id}/rfqs/{rfq_id}"): "buyer_org_member",
    ("POST", "/v1/organizations/{org_id}/rfqs/{rfq_id}/publish"): "buyer_org_member",
    ("POST", "/v1/organizations/{org_id}/rfqs/{rfq_id}/deadline"): "buyer_org_member",
    ("POST", "/v1/organizations/{org_id}/rfqs/{rfq_id}/close"): "buyer_org_member",
    ("POST", "/v1/organizations/{org_id}/rfqs/{rfq_id}/cancel"): "buyer_org_member",
    (
        "POST",
        "/v1/organizations/{org_id}/rfqs/{rfq_id}/duplicate",
    ): "buyer_org_member",
    (
        "GET",
        "/v1/organizations/{org_id}/rfqs/{rfq_id}/attachments/{file_id}/content",
    ): "buyer_org_viewer",
    # Step 5.2: directory, invitations, quotations (E12-E27, E42). Submit,
    # withdraw and the listing are owner-only (403 owner_required).
    ("GET", "/v1/organizations/{org_id}/buyer-dashboard"): "buyer_org_member",
    ("GET", "/v1/organizations/{org_id}/factory-directory"): "buyer_org_member",
    (
        "GET",
        "/v1/organizations/{org_id}/factory-directory/{factory_org_id}",
    ): "buyer_org_member",
    (
        "GET",
        "/v1/organizations/{org_id}/factory-directory/{factory_org_id}/photos/{file_id}/content",
    ): "buyer_org_member",
    (
        "GET",
        "/v1/organizations/{org_id}/factory-directory/{factory_org_id}/logo/{file_id}/content",
    ): "buyer_org_member",
    # Packaging design tool.
    ("GET", "/v1/organizations/{org_id}/designs"): "buyer_org_viewer",
    ("POST", "/v1/organizations/{org_id}/designs"): "buyer_org_member",
    ("GET", "/v1/organizations/{org_id}/designs/{design_id}"): "buyer_org_viewer",
    ("PUT", "/v1/organizations/{org_id}/designs/{design_id}"): "buyer_org_member",
    ("DELETE", "/v1/organizations/{org_id}/designs/{design_id}"): "buyer_org_member",
    # Packly Studio: frozen versions, counts and the brand kit.
    ("GET", "/v1/organizations/{org_id}/designs/stats"): "buyer_org_viewer",
    (
        "GET",
        "/v1/organizations/{org_id}/designs/versions/{version_id}",
    ): "buyer_org_viewer",
    ("GET", "/v1/organizations/{org_id}/designs/{design_id}/versions"): (
        "buyer_org_viewer"
    ),
    ("POST", "/v1/organizations/{org_id}/designs/{design_id}/versions"): (
        "buyer_org_member"
    ),
    ("POST", "/v1/organizations/{org_id}/designs/{design_id}/restore"): (
        "buyer_org_member"
    ),
    ("GET", "/v1/organizations/{org_id}/brand-kit"): "buyer_org_viewer",
    ("PUT", "/v1/organizations/{org_id}/brand-kit"): "buyer_org_member",
    # Phase 6A.5: factory suggestions (E1 flag, then BuyerMember).
    (
        "GET",
        "/v1/organizations/{org_id}/rfqs/{rfq_id}/factory-suggestions",
    ): "flagged_buyer_org_member",
    ("GET", "/v1/organizations/{org_id}/rfqs/{rfq_id}/invitations"): "buyer_org_viewer",
    (
        "POST",
        "/v1/organizations/{org_id}/rfqs/{rfq_id}/invitations",
    ): "buyer_org_member",
    (
        "POST",
        "/v1/organizations/{org_id}/rfqs/{rfq_id}/invitations/{invitation_id}/revoke",
    ): "buyer_org_member",
    ("PUT", "/v1/organizations/{org_id}/factory/rfq-listing"): "factory_org_member",
    ("GET", "/v1/organizations/{org_id}/subscription"): "factory_org_viewer",
    ("GET", "/v1/organizations/{org_id}/rfq-invitations"): "factory_org_viewer",
    (
        "GET",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}",
    ): "factory_org_viewer",
    (
        "POST",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/accept",
    ): "factory_org_member",
    (
        "POST",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/decline",
    ): "factory_org_member",
    (
        "GET",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/attachments/{file_id}/content",
    ): "factory_org_viewer",
    (
        "GET",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/quotation",
    ): "factory_org_viewer",
    (
        "PUT",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/quotation/draft",
    ): "factory_org_member",
    (
        "DELETE",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/quotation/draft",
    ): "factory_org_member",
    (
        "POST",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/quotation/draft/from-current",
    ): "factory_org_member",
    (
        "POST",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/quotation/submit",
    ): "factory_org_member",
    (
        "POST",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/quotation/withdraw",
    ): "factory_org_member",
    (
        "GET",
        "/v1/organizations/{org_id}/rfq-invitations/{invitation_id}/quotation/revisions/{revision_id}",
    ): "factory_org_viewer",
    # Step 5.3: the buyer's quotations, comparison and award (E28-E33; the
    # award is owner-only, 403 owner_required), and orders (E34, E35, E41).
    ("GET", "/v1/organizations/{org_id}/rfqs/{rfq_id}/quotations"): "buyer_org_viewer",
    (
        "GET",
        "/v1/organizations/{org_id}/rfqs/{rfq_id}/quotations/{quotation_id}",
    ): "buyer_org_viewer",
    (
        "GET",
        "/v1/organizations/{org_id}/rfqs/{rfq_id}/quotations/{quotation_id}/revisions/{revision_id}",
    ): "buyer_org_viewer",
    (
        "GET",
        "/v1/organizations/{org_id}/rfqs/{rfq_id}/quotations/{quotation_id}/revisions/{revision_id}/attachments/{file_id}/content",
    ): "buyer_org_viewer",
    ("GET", "/v1/organizations/{org_id}/rfqs/{rfq_id}/comparison"): "buyer_org_viewer",
    ("POST", "/v1/organizations/{org_id}/rfqs/{rfq_id}/award"): "buyer_org_member",
    ("GET", "/v1/organizations/{org_id}/orders"): "party_org_viewer",
    ("GET", "/v1/organizations/{org_id}/orders/{order_id}"): "party_org_viewer",
    (
        "GET",
        "/v1/organizations/{org_id}/orders/{order_id}/documents/{file_id}/content",
    ): "party_org_viewer",
    # Step 5.4: order transitions (E36-E40, E43; workflows section 7).
    ("POST", "/v1/organizations/{org_id}/orders/{order_id}/confirm"): "party_org_side",
    ("POST", "/v1/organizations/{org_id}/orders/{order_id}/decline"): "party_org_side",
    ("POST", "/v1/organizations/{org_id}/orders/{order_id}/start"): "party_org_side",
    ("POST", "/v1/organizations/{org_id}/orders/{order_id}/complete"): "party_org_side",
    ("POST", "/v1/organizations/{org_id}/orders/{order_id}/cancel"): "party_org_side",
    (
        "POST",
        "/v1/organizations/{org_id}/orders/{order_id}/request-completion",
    ): "party_org_side",
    # Messages between the two parties; a viewer reads, a member writes.
    ("GET", "/v1/organizations/{org_id}/order-messages/unread"): "party_org_viewer",
    ("GET", "/v1/organizations/{org_id}/orders/{order_id}/messages"): (
        "party_org_viewer"
    ),
    ("POST", "/v1/organizations/{org_id}/orders/{order_id}/messages"): (
        "party_org_viewer"
    ),
    ("POST", "/v1/organizations/{org_id}/orders/{order_id}/messages/seen"): (
        "party_org_viewer"
    ),
    (
        "GET",
        "/v1/organizations/{org_id}/orders/{order_id}/messages/files/{file_id}/content",
    ): "party_org_viewer",
    # The Packly owner follows the work: audited, read-only.
    ("GET", "/v1/admin/activity"): "staff_owner",
    ("GET", "/v1/admin/activity/orders"): "staff_owner",
    ("GET", "/v1/admin/activity/orders/{order_id}"): "staff_owner",
    ("GET", "/v1/admin/activity/orders/{order_id}/messages"): "staff_owner",
    (
        "GET",
        "/v1/admin/activity/orders/{order_id}/messages/files/{file_id}/content",
    ): "staff_owner",
    ("GET", "/v1/admin/activity/organizations/{org_id}"): "staff_owner",
    # Phase 5, Step 5.5: audited, read-only staff support (PD5-14, PD5-56):
    # every staff role reads; no write route exists.
    ("GET", "/v1/staff/sourcing/search"): "staff_viewer",
    ("GET", "/v1/staff/sourcing/rfqs/{rfq_id}"): "staff_viewer",
    ("GET", "/v1/staff/sourcing/rfqs/{rfq_id}/quotations/{quotation_id}"): (
        "staff_viewer"
    ),
    ("GET", "/v1/staff/sourcing/orders/{order_id}"): "staff_viewer",
    ("GET", "/v1/staff/sourcing/rfqs/{rfq_id}/files/{file_id}/content"): (
        "staff_viewer"
    ),
}

_ZERO_ID = "00000000-0000-0000-0000-000000000000"


def _flag_on_for(method: str, path: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Flagged routes are checked with their flag on (off they are 404)."""
    if ROUTES[(method, path)].startswith("flagged_"):
        monkeypatch.setattr(get_settings(), "factory_suggestions_enabled", True)


def _walk(routes: list[BaseRoute], prefix: str = "") -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for route in routes:
        if isinstance(route, APIRoute | Route):
            for method in route.methods or ():
                found.add((method, prefix + route.path))
        elif (
            getattr(route, "original_router", None) is not None
            and getattr(route, "include_context", None) is not None
        ):
            # FastAPI's wrapper for app.include_router(): the included router's
            # routes already carry the router prefix; the include call may add
            # one more.
            included: Any = route
            extra = included.include_context.prefix or ""
            found |= _walk(included.original_router.routes, prefix + extra)
        else:
            raise AssertionError(
                f"Unknown route entry {type(route).__name__!r}: classify it "
                "explicitly in this inventory"
            )
    return found


def _registered_operations() -> set[tuple[str, str]]:
    return _walk(app.routes)


def test_route_inventory_is_complete():
    assert _registered_operations() == set(ROUTES)


def test_every_documented_operation_is_registered():
    """Cross-check: the OpenAPI schema lists nothing the route walk missed."""
    documented = {
        (method.upper(), path)
        for path, ops in app.openapi()["paths"].items()
        for method in ops
    }
    assert documented <= _registered_operations()
    hidden = _registered_operations() - documented
    assert {path for _, path in hidden} == {
        "/openapi.json",
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
        "/v1/webhooks/resend",
    }


@pytest.mark.parametrize(
    ("method", "path"),
    sorted(key for key, access in ROUTES.items() if access != "public"),
)
async def test_protected_routes_reject_anonymous_requests(
    client: AsyncClient, method: str, path: str, monkeypatch: pytest.MonkeyPatch
):
    _flag_on_for(method, path, monkeypatch)
    concrete = path.replace("{factory_id}", _ZERO_ID)
    concrete = concrete.replace("{capability_id}", _ZERO_ID)
    concrete = concrete.replace("{org_id}", _ZERO_ID)
    concrete = concrete.replace("{user_id}", _ZERO_ID)
    concrete = concrete.replace("{invitation_id}", _ZERO_ID)
    concrete = concrete.replace("{archive_id}", _ZERO_ID)
    concrete = concrete.replace("{value_id}", _ZERO_ID)
    concrete = concrete.replace("{list_name}", "packaging_type")
    r = await client.request(method, concrete, json={})
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"
    assert r.headers.get("WWW-Authenticate") == "Bearer"


@pytest.mark.parametrize(
    ("method", "path"),
    sorted(key for key, access in ROUTES.items() if access != "public"),
)
async def test_refresh_cookie_alone_never_authenticates(
    client: AsyncClient,
    db_session,
    make_user,
    method: str,
    path: str,
    monkeypatch: pytest.MonkeyPatch,
):
    """T3 (P5): a valid refresh cookie without a bearer token gets 401 on
    every protected route, and so does the cookie with an invalid token."""
    _flag_on_for(method, path, monkeypatch)
    from packly.modules.identity.sessions import SessionService

    user_id = (await make_user()).id
    issued = await SessionService(db_session).login(user_id)
    concrete = path.replace("{factory_id}", _ZERO_ID)
    concrete = concrete.replace("{capability_id}", _ZERO_ID)
    concrete = concrete.replace("{org_id}", _ZERO_ID)
    concrete = concrete.replace("{user_id}", _ZERO_ID)
    concrete = concrete.replace("{invitation_id}", _ZERO_ID)
    concrete = concrete.replace("{archive_id}", _ZERO_ID)
    concrete = concrete.replace("{value_id}", _ZERO_ID)
    concrete = concrete.replace("{list_name}", "packaging_type")
    cookie = {"Cookie": f"__Host-packly_rt={issued.refresh_token}"}
    for headers in (cookie, {**cookie, "Authorization": "Bearer invalid"}):
        client.cookies.clear()
        r = await client.request(method, concrete, json={}, headers=headers)
        assert r.status_code == 401
        assert r.json()["code"] == "unauthorized"
