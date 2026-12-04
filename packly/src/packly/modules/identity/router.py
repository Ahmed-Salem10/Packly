import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from redis.exceptions import RedisError

from packly.core.config import get_settings
from packly.core.errors import AppError
from packly.core.ratelimit import limiter
from packly.modules.identity.deps import CurrentUser, current_user, get_identity_service
from packly.modules.identity.email_sender import (
    EmailDeliveryError,
    EmailSender,
    get_email_sender,
)
from packly.modules.identity.schemas import (
    CurrentUserResponse,
    EmailOTPRequest,
    EmailOTPVerify,
    LogoutRequest,
    OTPRequestResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserCreate,
)
from packly.modules.identity.service import (
    EmailNotVerifiedError,
    IdentityService,
    InvalidRefreshTokenError,
    PermissionDeniedError,
    UserAlreadyExistsError,
    UserNotFoundError,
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


router = APIRouter(prefix="/v1/auth/email/otp", tags=["Email OTP Authentication"])


# ==========================================
# POST /v1/auth/email/otp/request
# ==========================================
@router.post(
    "/request",
    response_model=OTPRequestResponse,
    status_code=status.HTTP_202_ACCEPTED,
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
@router.post("/verify", response_model=TokenResponse)
@limiter.limit("5/minute")
async def verify_email_otp(
    payload: EmailOTPVerify,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
):
    """Sign in with a code sent to the account's email address."""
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

    try:
        tokens = await service.login(user, payload.organization_id)
    except EmailNotVerifiedError:
        logger.warning("Sign-in refused for account %s: email not verified", user.id)
        raise AppError(
            "email_not_verified",
            "This account's email address is not verified, so it cannot sign in.",
            status=403,
        ) from None
    except PermissionDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc

    return TokenResponse(
        access_token=tokens.access_token, refresh_token=tokens.refresh_token
    )


auth_router = APIRouter(prefix="/v1/auth", tags=["Auth"])


@auth_router.post("/refresh", response_model=TokenResponse)
@limiter.limit("20/minute")
async def refresh(
    payload: RefreshRequest,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
):
    try:
        tokens = await service.refresh_tokens(payload.refresh_token)
    except InvalidRefreshTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    return TokenResponse(
        access_token=tokens.access_token, refresh_token=tokens.refresh_token
    )


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("20/minute")
async def logout(
    payload: LogoutRequest,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
):
    await service.logout(payload.refresh_token)


me_router = APIRouter(prefix="/v1", tags=["Me"])


@me_router.get("/me", response_model=CurrentUserResponse)
async def me(
    user: Annotated[CurrentUser, Depends(current_user)],
    service: Annotated[IdentityService, Depends(get_identity_service)],
):
    try:
        db_user = await service.get_current_user(user.id)
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    return CurrentUserResponse(
        id=db_user.id,
        name=db_user.name,
        email=db_user.email,
        phone=db_user.phone,
        organization_id=user.org_id,
        role=user.role,
    )


@auth_router.post(
    "/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit("5/minute")
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    service: Annotated[IdentityService, Depends(get_identity_service)],
):
    """Create an account. The email OTP is checked (and used up) first."""
    await _check_code(email_subject(payload.email), payload.code, consume=True)

    try:
        user = await service.register_user(
            UserCreate(email=payload.email, name=payload.name, phone=payload.phone),
            email_verified=True,
        )
    except UserAlreadyExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    tokens = await service.login(user)
    return TokenResponse(
        access_token=tokens.access_token, refresh_token=tokens.refresh_token
    )
