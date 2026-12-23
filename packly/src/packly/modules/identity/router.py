import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from redis.exceptions import RedisError

from packly.core.auth_ratelimit import check_refresh_limits
from packly.core.config import get_settings
from packly.core.db_errors import is_db_unavailable, service_unavailable
from packly.core.errors import AppError, error_response
from packly.core.ratelimit import limiter
from packly.core.security import hash_refresh_token
from packly.modules.identity.cookies import (
    clear_refresh_cookie,
    read_refresh_cookie,
    set_refresh_cookie,
)
from packly.modules.identity.deps import (
    CurrentPrincipal,
    get_identity_service,
    get_session_service,
)
from packly.modules.identity.email_sender import (
    EmailDeliveryError,
    EmailSender,
    get_email_sender,
)
from packly.modules.identity.passwords import (
    clear_attempts,
    count_attempt,
    hash_password,
    password_problem,
    verify_password,
)
from packly.modules.identity.schemas import (
    AccessTokenResponse,
    EmailOTPRequest,
    EmailOTPVerify,
    MeResponse,
    OrganizationCreate,
    OTPRequestResponse,
    PasswordLogin,
    PasswordReset,
    RegisterRequest,
    UserCreate,
)
from packly.modules.identity.service import (
    IdentityService,
    UserAlreadyExistsError,
    UserNotFoundError,
)
from packly.modules.identity.sessions import (
    AccountNotVerifiedError,
    InvalidRefreshTokenError,
    IssuedTokens,
    PasswordChangedError,
    RefreshSupersededError,
    SessionService,
)
from packly.modules.identity.utils.email import mask_email
from packly.modules.identity.utils.otp import (
    SendRefused,
    email_subject,
    generate_otp,
    issue_otp,
    release_cooldown,
    reserve_send,
    verify_otp,
)

logger = logging.getLogger(__name__)

# Same message whatever the address: the response never says whether an
# account exists.
OTP_SENT_MESSAGE = "If this address can receive email, a sign-in code has been sent."


_SEND_REFUSED_DETAIL = {
    "cooldown": "Please wait before requesting another code.",
    "hourly": "Too many codes requested for this address. Try again later.",
    "daily": "Too many codes requested for this address. Try again later.",
}


def _invalid_code() -> HTTPException:
    # One answer for wrong, expired, replaced, used-up and exhausted codes.
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired code"
    )


def _invalid_credentials() -> AppError:
    # One answer for an unknown address, a wrong password and an account that
    # has no password yet.
    return AppError(
        "invalid_credentials", "The email or the password is wrong.", status=401
    )


def _checked_password(password: str, email: str) -> str:
    problem = password_problem(password, email)
    if problem:
        raise AppError("weak_password", problem, status=422)
    return password


def _otp_store_unavailable() -> AppError:
    return AppError(
        "otp_unavailable",
        "Sign-in is temporarily unavailable. Try again later.",
        status=503,
    )


async def _check_code(subject: str, code: str, *, consume: bool) -> None:
    """Raise 401 unless the code is correct; 503 if Redis is unavailable."""
    try:
        valid = await verify_otp(subject, code, consume=consume)
    except RedisError:
        logger.warning("OTP store unavailable during verification")
        raise _otp_store_unavailable() from None
    if not valid:
        raise _invalid_code()


# OpenAPI documentation of what AuthCsrfMiddleware enforces (design 5.11): the
# middleware is outside routing, so FastAPI cannot infer it.
CSRF_OPENAPI: dict = {
    "parameters": [
        {
            "name": "X-Packly-CSRF",
            "in": "header",
            "required": True,
            "schema": {"type": "string", "enum": ["1"]},
            "description": "Must be exactly 1. Origin must also be an allowed origin.",
        }
    ],
    "responses": {
        "403": {
            "description": "csrf_rejected (Origin or X-Packly-CSRF missing or "
            "invalid), or another 403 listed for this operation."
        }
    },
}
REFRESH_COOKIE_SECURITY: dict = {"security": [{"RefreshCookie": []}]}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _unavailable(exc: BaseException) -> bool:
    if is_db_unavailable(exc):
        logger.warning("Authentication database unavailable: %s", type(exc).__name__)
        return True
    return False


def _issue(response: Response, tokens: IssuedTokens) -> AccessTokenResponse:
    set_refresh_cookie(response, tokens.refresh_token, tokens.refresh_expires_at)
    _no_store(response)
    return AccessTokenResponse(
        access_token=tokens.access_token,
        expires_in=get_settings().access_token_expire_seconds,
    )


def _not_verified() -> AppError:
    return AppError(
        "email_not_verified",
        "This account's email address is not verified, so it cannot sign in.",
        status=403,
    )


async def _start_session(
    sessions: SessionService,
    user_id,
    response: Response,
    *,
    checked_password_hash: str | None = None,
) -> AccessTokenResponse:
    try:
        tokens = await sessions.login(
            user_id, checked_password_hash=checked_password_hash
        )
    except PasswordChangedError:
        raise _invalid_credentials() from None
    except AccountNotVerifiedError:
        logger.warning("Sign-in refused: email not verified")
        raise _not_verified() from None
    except Exception as exc:
        if _unavailable(exc):
            raise service_unavailable() from None
        raise
    return _issue(response, tokens)


router = APIRouter(prefix="/v1/auth/email/otp", tags=["Email OTP Authentication"])


# ==========================================
# POST /v1/auth/email/otp/request
# ==========================================
@router.post(
    "/request",
    response_model=OTPRequestResponse,
    status_code=status.HTTP_202_ACCEPTED,
    openapi_extra=CSRF_OPENAPI,
)
@limiter.limit("3/minute")
async def request_email_otp(
    payload: EmailOTPRequest,
    request: Request,
    response: Response,
    sender: Annotated[EmailSender, Depends(get_email_sender)],
):
    """Send a sign-in code to the address, whether or not an account exists.

    Order: reserve (cooldown and per-address quotas, atomically), send, then
    store the code. A code is stored only once it was handed to the provider,
    so a failed delivery leaves any previous code valid.
    """
    email = payload.email
    subject = email_subject(email)

    try:
        await reserve_send(subject)
    except SendRefused as refused:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=_SEND_REFUSED_DETAIL[refused.reason],
            headers={"Retry-After": str(refused.retry_after)},
        ) from None
    except RedisError:
        logger.warning("OTP store unavailable; no code sent")
        raise _otp_store_unavailable() from None

    otp = generate_otp()
    try:
        await sender.send_otp(email, otp, get_settings().otp_ttl)
    except EmailDeliveryError as exc:
        await _release_cooldown_quietly(subject)
        logger.warning("Sign-in code not delivered to %s: %s", mask_email(email), exc)
        raise AppError(
            "email_unavailable",
            "The sign-in code could not be sent. Try again later.",
            status=503,
        ) from None
    except Exception:
        await _release_cooldown_quietly(subject)
        raise

    try:
        await issue_otp(subject, otp)
    except RedisError:
        # The email went out but its code could not be stored: it will not work.
        logger.warning("OTP store unavailable; delivered code was not stored")
        raise _otp_store_unavailable() from None

    return OTPRequestResponse(message=OTP_SENT_MESSAGE)


async def _release_cooldown_quietly(subject: str) -> None:
    try:
        await release_cooldown(subject)
    except RedisError:
        logger.warning("OTP store unavailable; cooldown not released")


# ==========================================
# POST /v1/auth/email/otp/verify
# ==========================================
@router.post("/verify", response_model=AccessTokenResponse, openapi_extra=CSRF_OPENAPI)
@limiter.limit("5/minute")
async def verify_email_otp(
    payload: EmailOTPVerify,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
    sessions: Annotated[SessionService, Depends(get_session_service)],
):
    """Sign in with a code sent to the account's email address.

    Sets the refresh cookie; the access token is returned in the body only.
    """
    email = payload.email
    subject = email_subject(email)
    user = await service.get_user_by_email(email)

    if user is None:
        # A correct code proves control of the address, so only its owner
        # learns that no account exists. The code is kept for /register.
        await _check_code(subject, payload.code, consume=False)
        raise AppError(
            "registration_required",
            "No account uses this email. Register with the same code.",
            status=404,
        )

    await _check_code(subject, payload.code, consume=True)
    return await _start_session(sessions, user.id, response)


auth_router = APIRouter(prefix="/v1/auth", tags=["Auth"])


def _refresh_refused() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


@auth_router.post(
    "/refresh",
    response_model=AccessTokenResponse,
    responses={
        401: {"description": "unauthorized; the cookie is cleared"},
        409: {
            "description": (
                "refresh_superseded: this cookie was already rotated past and "
                "its window is open; nothing changed and the cookie is kept. "
                "Retry with the current cookie."
            )
        },
    },
    openapi_extra={**CSRF_OPENAPI, **REFRESH_COOKIE_SECURITY},
)
async def refresh(
    request: Request,
    response: Response,
    sessions: Annotated[SessionService, Depends(get_session_service)],
):
    """Rotate the refresh cookie (design 7.2) or replay its successor (7.3).

    401 clears the cookie; 409 (design 7.5), 429 and 503 keep it.
    """
    token = read_refresh_cookie(request)
    token_hash = hash_refresh_token(token) if token else None
    client_ip = request.client.host if request.client else "unknown"
    try:
        limit = await check_refresh_limits(token_hash, client_ip)
    except RedisError:
        logger.warning("Rate-limit store unavailable during refresh")
        raise service_unavailable() from None
    if not limit.allowed:
        raise AppError(
            "rate_limited",
            "Too many requests. Try again later.",
            status=429,
            headers={"Retry-After": str(limit.retry_after)},
        )

    try:
        tokens = await sessions.refresh(token)
    except InvalidRefreshTokenError:
        # Returned, not raised: the error response itself must clear the cookie.
        refused = error_response(
            request,
            401,
            "unauthorized",
            "Not authenticated",
            headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
        )
        clear_refresh_cookie(refused)
        return refused
    except RefreshSupersededError:
        # Returned, not raised: no Set-Cookie at all, neither a new token nor
        # a clearing one; the browser keeps whatever cookie it holds now.
        return error_response(
            request,
            409,
            "refresh_superseded",
            "This session was refreshed elsewhere. Try again.",
            headers={"Cache-Control": "no-store"},
        )
    except Exception as exc:
        if _unavailable(exc):
            raise service_unavailable() from None
        raise
    return _issue(response, tokens)


@auth_router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    openapi_extra={**CSRF_OPENAPI, **REFRESH_COOKIE_SECURITY},
)
@limiter.limit("20/minute")
async def logout(
    request: Request,
    response: Response,
    sessions: Annotated[SessionService, Depends(get_session_service)],
):
    """Revoke the cookie's session (used token or not) and clear the cookie."""
    try:
        await sessions.logout(read_refresh_cookie(request))
    except Exception as exc:
        if _unavailable(exc):
            raise service_unavailable() from None
        raise
    clear_refresh_cookie(response)
    _no_store(response)


@auth_router.post(
    "/logout-all",
    status_code=status.HTTP_204_NO_CONTENT,
    openapi_extra=CSRF_OPENAPI,
)
@limiter.limit("5/minute")
async def logout_all(
    request: Request,
    response: Response,
    principal: CurrentPrincipal,
    sessions: Annotated[SessionService, Depends(get_session_service)],
):
    """Revoke every session of the caller, on every browser (D15)."""
    try:
        await sessions.logout_all(principal.user_id)
    except Exception as exc:
        if _unavailable(exc):
            raise service_unavailable() from None
        raise
    clear_refresh_cookie(response)
    _no_store(response)


me_router = APIRouter(prefix="/v1", tags=["Me"])


@me_router.get("/me", response_model=MeResponse)
async def me(
    principal: CurrentPrincipal,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
):
    """The caller, their organizations and staff role: read from the database."""
    try:
        result = await service.me(principal.user_id)
    except UserNotFoundError:
        raise _refresh_refused() from None
    except Exception as exc:
        if _unavailable(exc):
            raise service_unavailable() from None
        raise
    _no_store(response)
    return result


@auth_router.post(
    "/register",
    response_model=AccessTokenResponse,
    status_code=status.HTTP_201_CREATED,
    openapi_extra=CSRF_OPENAPI,
)
@limiter.limit("5/minute")
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
    sessions: Annotated[SessionService, Depends(get_session_service)],
):
    """Create an account, and optionally the person's first organization.

    The email OTP is checked first. It is used up only once the account
    exists, so a taken phone number can be corrected with the same code.
    """
    password = (
        None
        if payload.password is None
        else _checked_password(payload.password.get_secret_value(), payload.email)
    )
    subject = email_subject(payload.email)
    await _check_code(subject, payload.code, consume=False)

    new = payload.organization
    try:
        user = await service.register_user(
            UserCreate(email=payload.email, name=payload.name, phone=payload.phone),
            email_verified=True,
            password_hash=None if password is None else await hash_password(password),
            organization=None
            if new is None
            else OrganizationCreate(name=new.name, type=new.type),
        )
    except UserAlreadyExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    user_id = user.id
    await _use_up_code(subject, payload.code)

    return await _start_session(sessions, user_id, response)


async def _use_up_code(subject: str, code: str) -> None:
    try:
        await verify_otp(subject, code, consume=True)
    except RedisError:
        logger.warning("OTP store unavailable; a used code expires on its own")


@auth_router.post(
    "/login",
    response_model=AccessTokenResponse,
    responses={401: {"description": "invalid_credentials"}},
    openapi_extra=CSRF_OPENAPI,
)
@limiter.limit("20/minute")
async def login(
    payload: PasswordLogin,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
    sessions: Annotated[SessionService, Depends(get_session_service)],
):
    """Sign in with the account's email address and password."""
    subject = email_subject(payload.email)
    try:
        wait = await count_attempt(subject)
    except RedisError:
        logger.warning("Sign-in attempt store unavailable")
        raise service_unavailable() from None
    if wait:
        raise AppError(
            "rate_limited",
            "Too many attempts. Try again later.",
            status=429,
            headers={"Retry-After": str(wait)},
        )
    try:
        found = await service.credentials(payload.email)
    except Exception as exc:
        if _unavailable(exc):
            raise service_unavailable() from None
        raise
    user_id, stored = found or (None, None)
    if not await verify_password(stored, payload.password.get_secret_value()):
        logger.info("Password sign-in refused")
        raise _invalid_credentials()
    result = await _start_session(
        sessions, user_id, response, checked_password_hash=stored
    )
    try:
        await clear_attempts(subject)
    except RedisError:
        logger.warning("Sign-in attempt store unavailable; counter not cleared")
    return result


@auth_router.post(
    "/password/reset",
    response_model=AccessTokenResponse,
    responses={404: {"description": "registration_required"}},
    openapi_extra=CSRF_OPENAPI,
)
@limiter.limit("5/minute")
async def reset_password(
    payload: PasswordReset,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
    sessions: Annotated[SessionService, Depends(get_session_service)],
):
    """Set a password with an emailed code; ends every session, then signs in.

    Also how an account from before passwords gets its first one.
    """
    password = _checked_password(payload.password.get_secret_value(), payload.email)
    subject = email_subject(payload.email)
    found = await service.credentials(payload.email)
    if found is None:
        # Only the owner of the address, who has the code, learns this.
        await _check_code(subject, payload.code, consume=False)
        raise AppError(
            "registration_required", "No account uses this email.", status=404
        )
    await _check_code(subject, payload.code, consume=True)
    user_id = found[0]
    new_hash = await hash_password(password)
    try:
        await sessions.reset_password(user_id, new_hash)
    except AccountNotVerifiedError:
        raise _not_verified() from None
    except Exception as exc:
        if _unavailable(exc):
            raise service_unavailable() from None
        raise
    result = await _start_session(sessions, user_id, response)
    try:
        await clear_attempts(subject)
    except RedisError:
        logger.warning("Sign-in attempt store unavailable; counter not cleared")
    return result
