from fastapi import FastAPI
from slowapi import _rate_limit_exceeded_handler as _slowapi_429
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware

from packly.core.config import Settings, get_settings
from packly.core.csrf import AuthCsrfMiddleware
from packly.core.errors import register_exception_handlers
from packly.core.health import router as health_router
from packly.core.lifecycle import lifespan
from packly.core.logging import setup_logging
from packly.core.middleware import (
    BodySizeLimitMiddleware,
    RequestIdMiddleware,
    access_log_middleware,
)
from packly.core.ratelimit import limiter
from packly.modules.accounts.router import admin_router as accounts_admin_router
from packly.modules.accounts.router import router as subscription_router
from packly.modules.catalog.capability_router import router as capability_router
from packly.modules.catalog.factory_router import router as factory_router
from packly.modules.catalog.gallery import router as gallery_router
from packly.modules.catalog.router import router as catalog_router
from packly.modules.catalog.vocabulary.router import (
    admin_router as vocabulary_admin_router,
)
from packly.modules.catalog.vocabulary.router import router as vocabulary_router
from packly.modules.designs.router import brand_router
from packly.modules.designs.router import router as designs_router
from packly.modules.files.logo import router as logo_router
from packly.modules.files.router import UPLOAD_PATH_PATTERN
from packly.modules.files.router import router as files_router
from packly.modules.identity.admin_router import router as admin_router
from packly.modules.identity.google_router import router as google_router
from packly.modules.identity.invitations_router import router as invitations_router
from packly.modules.identity.members_router import router as members_router
from packly.modules.identity.organizations_router import router as orgs_router
from packly.modules.identity.router import auth_router, me_router, router
from packly.modules.notifications.router import router as notifications_router
from packly.modules.operations.router import router as operations_router
from packly.modules.orders.messages_router import router as order_messages_router
from packly.modules.orders.router import router as orders_router
from packly.modules.sourcing.buyer_router import (
    dashboard_router as buyer_dashboard_router,
)
from packly.modules.sourcing.buyer_router import (
    directory_router as rfq_directory_router,
)
from packly.modules.sourcing.buyer_router import router as rfq_router
from packly.modules.sourcing.factory_router import router as rfq_factory_router
from packly.modules.sourcing.owner_router import router as activity_router
from packly.modules.sourcing.staff_router import router as sourcing_staff_router
from packly.modules.verification.admin_router import (
    router as verification_admin_router,
)
from packly.modules.verification.router import router as verification_router
from packly.runtime.email.webhook import router as webhook_router

# Path prefix -> body limit for routes that accept larger bodies (Step 3.F).
BODY_LIMIT_OVERRIDES: dict[str, int] = {}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    # Step 2.8 (H3, D4): no interactive documentation or schema endpoint in
    # production. app.openapi() still builds the schema (tests/test_openapi.py
    # writes packly/openapi.json from it), so the frontend contract is intact.
    production = settings.is_production
    app = FastAPI(
        title="Packly",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    setup_logging(level="INFO")
    app.state.limiter = limiter

    app.add_exception_handler(
        RateLimitExceeded,
        _rate_limit_exceeded_handler,  # type: ignore[arg-type]
    )
    # Starlette runs the LAST registered middleware first. Execution order:
    # RequestIdMiddleware, access log, AuthCsrfMiddleware, routing. The CSRF
    # guard therefore sees the request id and its refusals are logged.
    app.add_middleware(AuthCsrfMiddleware)
    app.add_middleware(BaseHTTPMiddleware, dispatch=access_log_middleware)
    # Phase 3, Step 3.0: after the request id (so a 413 carries it), before
    # anything reads the body.
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_request_body_bytes,
        overrides={
            **BODY_LIMIT_OVERRIDES,
            UPLOAD_PATH_PATTERN: settings.max_upload_bytes,
        },
    )
    app.add_middleware(RequestIdMiddleware)
    register_exception_handlers(app)
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(google_router)  # sign-in with Google
    app.include_router(me_router)
    app.include_router(orgs_router)
    app.include_router(members_router)
    app.include_router(invitations_router)
    app.include_router(admin_router)
    app.include_router(accounts_admin_router)  # suspend, block, subscriptions
    app.include_router(subscription_router)
    app.include_router(catalog_router)
    app.include_router(vocabulary_router)  # Phase 4, Step 4.0
    app.include_router(vocabulary_admin_router)
    app.include_router(factory_router)  # Phase 4, Step 4.1
    app.include_router(capability_router)  # Phase 4, Step 4.2
    app.include_router(gallery_router)  # Phase 4, Step 4.3
    app.include_router(verification_router)  # Phase 4, Step 4.4
    app.include_router(verification_admin_router)
    app.include_router(rfq_router)  # Phase 5, Step 5.1
    app.include_router(buyer_dashboard_router)
    app.include_router(designs_router)  # packaging design tool
    app.include_router(brand_router)  # packaging design tool
    app.include_router(rfq_directory_router)  # Step 5.2
    app.include_router(rfq_factory_router)  # Step 5.2
    app.include_router(orders_router)  # Step 5.3
    app.include_router(order_messages_router)
    app.include_router(activity_router)  # the Packly owner only, audited
    app.include_router(sourcing_staff_router)  # Step 5.5: audited staff reads
    app.include_router(notifications_router)  # Step 3.5
    app.include_router(operations_router)  # Step 3.7
    app.include_router(files_router)  # file storage
    app.include_router(logo_router)
    app.include_router(webhook_router)  # Step 3.4: signature-authenticated
    app.include_router(health_router)  # /healthz (liveness), /readyz (readiness)

    _add_security_schemes(app)
    return app


def _rate_limit_exceeded_handler(request, exc):
    """slowapi's own 429 response, unchanged, plus the refusal metric."""
    from packly.core.metrics import RATE_LIMITED

    RATE_LIMITED.inc(limiter="ip")
    return _slowapi_429(request, exc)


def _add_security_schemes(app: FastAPI) -> None:
    """Document the refresh cookie as an apiKey scheme (design 5.11)."""
    build = app.openapi

    def openapi() -> dict:
        if app.openapi_schema is None:
            schema = build()
            schemes = schema.setdefault("components", {}).setdefault(
                "securitySchemes", {}
            )
            schemes["RefreshCookie"] = {
                "type": "apiKey",
                "in": "cookie",
                "name": "__Host-packly_rt",
                "description": "HttpOnly refresh cookie (packly_rt only in "
                "development with AUTH_COOKIE_SECURE=false).",
            }
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]


app = create_app()
