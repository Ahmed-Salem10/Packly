"""Sign-in with Google: the two redirects and the new-account form's API.

``start`` and ``callback`` are GET navigations, so the CSRF middleware does
not apply: the state cookie does that job (``google.finish``). Failures return
to the sign-in page with a fixed code, never with Google's text.
"""

import logging
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from redis.exceptions import RedisError

from packly.core.config import get_settings
from packly.core.db_errors import service_unavailable
from packly.core.errors import AppError, NotFound
from packly.core.ratelimit import limiter
from packly.modules.identity import google
from packly.modules.identity.cookies import set_refresh_cookie
from packly.modules.identity.deps import get_identity_service, get_session_service
from packly.modules.identity.router import (
    CSRF_OPENAPI,
    _no_store,
    _start_session,
)
from packly.modules.identity.schemas import (
    AccessTokenResponse,
    GooglePending,
    GoogleRegister,
    OrganizationCreate,
    SignInOptions,
    UserCreate,
)
from packly.modules.identity.service import (
    IdentityService,
    PermissionDeniedError,
    UserAlreadyExistsError,
)
from packly.modules.identity.sessions import AccountNotVerifiedError, SessionService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/auth", tags=["Google sign-in"])


def _cookie_name(purpose: str) -> str:
    prefix = "__Host-" if get_settings().cookie_secure else ""
    return f"{prefix}packly_google_{purpose}"


def _set_cookie(response: Response, purpose: str, value: str, max_age: int) -> None:
    # Lax: Google's redirect back is a cross-site navigation.
    response.set_cookie(
        _cookie_name(purpose),
        value,
        max_age=max_age,
        path="/",
        secure=get_settings().cookie_secure,
        httponly=True,
        samesite="lax",
    )


def _redirect(location: str) -> RedirectResponse:
    response = RedirectResponse(location, status_code=status.HTTP_303_SEE_OTHER)
    _no_store(response)
    return response


def _failed(code: str) -> RedirectResponse:
    response = _redirect(f"/login?google={code}")
    _set_cookie(response, "state", "", 0)
    return response


def _require_enabled() -> None:
    if not google.enabled():
        raise NotFound("Not found")


@router.get("/options", response_model=SignInOptions)
async def sign_in_options(response: Response) -> SignInOptions:
    """Which optional ways to sign in this deployment offers."""
    _no_store(response)
    return SignInOptions(google=google.enabled())


@router.get("/google/start", status_code=303, response_class=RedirectResponse)
@limiter.limit("20/minute")
async def google_start(request: Request, response: Response, next: str | None = None):
    _require_enabled()
    try:
        state, location = await google.begin(next)
    except RedisError:
        logger.warning("Google sign-in state store unavailable")
        return _failed("unavailable")
    redirect = _redirect(location)
    _set_cookie(redirect, "state", state, google.STATE_TTL)
    return redirect


@router.get("/google/callback", status_code=303, response_class=RedirectResponse)
@limiter.limit("20/minute")
async def google_callback(
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
    sessions: Annotated[SessionService, Depends(get_session_service)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    _require_enabled()
    if error:
        # The person pressed Cancel, or Google refused; its text is not kept.
        return _failed("cancelled")
    try:
        identity, next_path = await google.finish(
            code=code, state=state, cookie=request.cookies.get(_cookie_name("state"))
        )
        user_id = await service.user_for_google(identity.subject, identity.email)
        if user_id is None:
            pending = await google.store_pending(identity)
            suffix = "" if next_path == "/" else f"&next={quote(next_path, safe='')}"
            redirect = _redirect(f"/register?google=1{suffix}")
            _set_cookie(redirect, "state", "", 0)
            _set_cookie(redirect, "pending", pending, google.PENDING_TTL)
            return redirect
        tokens = await sessions.login(user_id)
    except google.GoogleEmailUnprovenError:
        return _failed("email")
    except google.GoogleSignInError as exc:
        logger.warning("Google sign-in refused: %s", exc)
        return _failed("failed")
    except (PermissionDeniedError, AccountNotVerifiedError):
        logger.warning("Google sign-in refused: the account cannot be linked")
        return _failed("account")
    except RedisError:
        logger.warning("Google sign-in state store unavailable")
        return _failed("unavailable")
    redirect = _redirect(next_path)
    _set_cookie(redirect, "state", "", 0)
    set_refresh_cookie(redirect, tokens.refresh_token, tokens.refresh_expires_at)
    return redirect


async def _pending(request: Request) -> tuple[str, google.GoogleIdentity]:
    _require_enabled()
    token = request.cookies.get(_cookie_name("pending"))
    try:
        identity = await google.read_pending(token)
    except RedisError:
        raise service_unavailable() from None
    if token is None or identity is None:
        raise AppError("google_expired", "Start again with Google sign-in.", status=404)
    return token, identity


@router.get("/google/pending", response_model=GooglePending)
@limiter.limit("30/minute")
async def google_pending(request: Request, response: Response):
    """The name and address for the new-account form."""
    _, identity = await _pending(request)
    _no_store(response)
    return GooglePending(email=identity.email, name=identity.name)


@router.post(
    "/google/register",
    response_model=AccessTokenResponse,
    status_code=status.HTTP_201_CREATED,
    openapi_extra=CSRF_OPENAPI,
)
@limiter.limit("5/minute")
async def google_register(
    payload: GoogleRegister,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
    sessions: Annotated[SessionService, Depends(get_session_service)],
):
    """Create the account of a proven Google identity. No emailed code."""
    token, identity = await _pending(request)
    new = payload.organization
    try:
        user = await service.register_user(
            UserCreate(email=identity.email, name=payload.name, phone=payload.phone),
            email_verified=True,
            google_subject=identity.subject,
            organization=None
            if new is None
            else OrganizationCreate(name=new.name, type=new.type),
        )
    except UserAlreadyExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    result = await _start_session(sessions, user.id, response)
    try:
        await google.drop_pending(token)
    except RedisError:
        logger.warning("Google sign-in state store unavailable; entry expires")
    _set_cookie(response, "pending", "", 0)
    return result
