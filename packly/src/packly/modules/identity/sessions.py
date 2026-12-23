"""Browser sessions: sign-in, refresh rotation with recovery, logout.

Authoritative specification: Step 2.1 design, sections 5.6, 5.8, 7 and 9.2.
The service owns commits and rollbacks; the repository only executes.
Every method runs in one transaction on the request's database session.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog

from packly.core.config import get_settings
from packly.core.recovery_crypto import (
    RecoveryOpenError,
    open_successor,
    seal_successor,
)
from packly.core.security import (
    REFRESH_TOKEN_MAX_LENGTH,
    create_access_token,
    create_refresh_token,
    hash_refresh_token,
)
from packly.modules.identity.repository import (
    LockedSession,
    SessionRepository,
    Successor,
    TokenRef,
)

log = structlog.get_logger("auth")


class SessionError(Exception):
    """Base class for session errors."""


class InvalidRefreshTokenError(SessionError):
    """Refresh refused. ``reason`` is for logs and tests only, never the API."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class RefreshSupersededError(SessionError):
    """A used token whose successor was consumed, inside its own window.

    Raised instead of confirmed reuse while ``now < used_at + window``, where
    ``used_at`` is the presented token's own rotation time (design 7.5). Nothing
    is issued, written or revoked; the client retries with its current cookie.
    After the window the same request is confirmed reuse.
    """


class AccountNotVerifiedError(SessionError):
    """Sign-in refused: the account's email is not verified (or is missing)."""


class PasswordChangedError(SessionError):
    """The password that was just checked is no longer the account's password."""


class IsolationError(RuntimeError):
    """The rotation transaction is not READ COMMITTED (design 9.2 rule 3)."""


@dataclass(frozen=True)
class IssuedTokens:
    """Result of a sign-in or a refresh.

    ``replayed`` is True when an idempotent recovery returned the existing
    successor instead of rotating (design 7.3).
    """

    access_token: str
    refresh_token: str
    refresh_expires_at: datetime
    session_id: uuid.UUID
    replayed: bool = False


def _now() -> datetime:
    return datetime.now(UTC)


class SessionService:
    def __init__(self, session):
        self.db = session
        self.repo = SessionRepository(session)

    # ───────────────────────── sign-in ─────────────────────────
    async def login(
        self, user_id: uuid.UUID, *, checked_password_hash: str | None = None
    ) -> IssuedTokens:
        """Create a session for a verified user (design 5.6).

        ``checked_password_hash``: the hash a password sign-in was checked
        against, compared again under the user lock so that a concurrent
        reset cannot leave a session opened with the old password.
        """
        settings = get_settings()
        now = _now()
        try:
            try:
                verified_at = await self.repo.lock_user(user_id, share=True)
            except LookupError:
                raise AccountNotVerifiedError("user not found") from None
            if verified_at is None:
                raise AccountNotVerifiedError("email not verified")
            if (
                checked_password_hash is not None
                and await self.repo.password_hash(user_id) != checked_password_hash
            ):
                raise PasswordChangedError("password changed during sign-in")

            session_expires = now + timedelta(days=settings.session_absolute_days)
            session_id = await self.repo.create_session(user_id, session_expires, now)
            refresh = create_refresh_token()
            token_expires = min(
                now + timedelta(days=settings.session_idle_days), session_expires
            )
            await self.repo.create_token(
                token_id=uuid.uuid4(),
                session_id=session_id,
                token_hash=hash_refresh_token(refresh),
                expires_at=token_expires,
            )
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            raise
        log.info("auth.signed_in")
        return IssuedTokens(
            access_token=create_access_token(user_id, session_id),
            refresh_token=refresh,
            refresh_expires_at=token_expires,
            session_id=session_id,
        )

    # ───────────────────────── refresh ─────────────────────────
    async def refresh(self, token: str | None) -> IssuedTokens:
        """Rotate the presented token once, or replay its successor (design 7.2, 7.3).

        Raises ``InvalidRefreshTokenError`` for every refusal. Revocations are
        committed before the error is raised.
        """
        if not token or len(token) > REFRESH_TOKEN_MAX_LENGTH:
            raise InvalidRefreshTokenError("missing")
        now = _now()
        try:
            isolation = await self.repo.transaction_isolation()
            if isolation != "read committed":
                raise IsolationError(isolation)

            ref = await self.repo.find_token(hash_refresh_token(token))
            if ref is None:
                raise InvalidRefreshTokenError("unknown")

            session = await self.repo.lock_session(ref.session_id)  # lock 1
            if (
                session is None
                or session.revoked_at is not None
                or session.expires_at <= now
            ):
                raise InvalidRefreshTokenError("session_ended")

            await self.repo.clear_expired_recovery(session.id, now)

            current = await self.repo.lock_token(ref.id)  # lock 2
            if current is None:  # deleted by a concurrent cascade
                raise InvalidRefreshTokenError("unknown")

            if current.used_at is not None:
                replay, detail = await self._try_recover(token, ref, session, now)
                if replay is not None:
                    await self.db.commit()
                    log.info("auth.refresh_replayed")
                    return replay
                if detail == "reuse_successor_used" and _within_own_window(
                    current.used_at, now
                ):
                    # Design 7.5: a late duplicate of a rotation that has
                    # already moved on. Every earlier check (unknown token,
                    # ended session) has passed; tampered recovery data can
                    # only exist on an unused successor, so it is not here.
                    if await self.repo.user_verified_at(session.user_id) is None:
                        detail = "email_unverified"
                    else:
                        raise RefreshSupersededError()
                reason = (
                    "email_unverified"
                    if detail == "email_unverified"
                    else "refresh_reuse"
                )
                await self._revoke_and_commit(session.id, reason, now, detail=detail)
                raise InvalidRefreshTokenError(detail)

            if current.expires_at <= now:
                await self._revoke_and_commit(session.id, "idle_timeout", now)
                raise InvalidRefreshTokenError("idle_timeout")

            if await self.repo.user_verified_at(session.user_id) is None:
                await self._revoke_and_commit(session.id, "email_unverified", now)
                raise InvalidRefreshTokenError("email_unverified")

            if not await self.repo.mark_used(ref.id, now):
                # Cannot happen under lock 2; handled as reuse (design 7.2 step 8).
                await self._revoke_and_commit(session.id, "refresh_reuse", now)
                raise InvalidRefreshTokenError("reuse")

            issued = await self._issue_successor(token, ref, session, now)
            await self.db.commit()
        except InvalidRefreshTokenError:
            await self.db.rollback()  # no-op after a commit; ends the transaction
            raise
        except RefreshSupersededError:
            # Undoes clear_expired_recovery too: this path changes no row.
            await self.db.rollback()
            log.info("auth.refresh_superseded")
            raise
        except Exception:
            await self.db.rollback()
            raise
        log.info("auth.refreshed")
        return issued

    async def _issue_successor(
        self, parent_token: str, ref: TokenRef, session: LockedSession, now: datetime
    ) -> IssuedTokens:
        settings = get_settings()
        successor = create_refresh_token()
        successor_id = uuid.uuid4()
        recovery_expires = now + timedelta(
            seconds=settings.session_refresh_recovery_seconds
        )
        token_expires = min(
            now + timedelta(days=settings.session_idle_days), session.expires_at
        )
        sealed = seal_successor(
            parent_token=parent_token,
            successor_token=successor,
            session_id=session.id,
            parent_id=ref.id,
            successor_id=successor_id,
            expires_at=recovery_expires,
        )
        await self.repo.create_token(
            token_id=successor_id,
            session_id=session.id,
            token_hash=hash_refresh_token(successor),
            expires_at=token_expires,
            parent_id=ref.id,
            recovery_ciphertext=sealed.ciphertext,
            recovery_nonce=sealed.nonce,
            recovery_expires_at=recovery_expires,
            recovery_version=sealed.version,
        )
        await self.repo.touch_session(session.id, now)
        return IssuedTokens(
            access_token=create_access_token(session.user_id, session.id),
            refresh_token=successor,
            refresh_expires_at=token_expires,
            session_id=session.id,
        )

    async def _try_recover(
        self, parent_token: str, ref: TokenRef, session: LockedSession, now: datetime
    ) -> tuple[IssuedTokens | None, str]:
        """The existing successor if every recovery condition holds (design 7.3).

        Otherwise ``(None, detail)``; the caller revokes the session. ``detail``
        is for the log only.
        """
        successor = await self.repo.lock_successor(ref.id)
        if successor is None:
            return None, "reuse_no_successor"
        if successor.used_at is not None:
            return None, "reuse_successor_used"
        if not _recoverable(successor, now):
            return None, "reuse_window_closed"
        assert successor is not None  # narrowed by _recoverable
        assert successor.recovery_expires_at is not None
        assert successor.recovery_ciphertext is not None
        assert successor.recovery_nonce is not None
        assert successor.recovery_version is not None
        try:
            token = open_successor(
                parent_token=parent_token,
                ciphertext=successor.recovery_ciphertext,
                nonce=successor.recovery_nonce,
                version=successor.recovery_version,
                session_id=session.id,
                parent_id=ref.id,
                successor_id=successor.id,
                expires_at=successor.recovery_expires_at,
                successor_hash=successor.token_hash,
            )
        except RecoveryOpenError:
            return None, "recovery_failed"
        if await self.repo.user_verified_at(session.user_id) is None:
            return None, "email_unverified"
        return IssuedTokens(
            access_token=create_access_token(session.user_id, session.id),
            refresh_token=token,
            refresh_expires_at=successor.expires_at,
            session_id=session.id,
            replayed=True,
        ), "replayed"

    async def _revoke_and_commit(
        self, session_id: uuid.UUID, reason: str, now: datetime, detail: str = ""
    ) -> None:
        await self.repo.revoke_session(session_id, reason, now)
        await self.db.commit()
        if reason == "refresh_reuse":
            # The session is revoked now, so its id may be logged (design 10.1).
            log.warning("auth.refresh_reuse", session_id=str(session_id), detail=detail)
        log.info("auth.session_revoked", session_id=str(session_id), reason=reason)

    # ───────────────────────── logout ─────────────────────────
    async def logout(self, token: str | None) -> None:
        """Revoke the session of the presented token, used or not (design 5.8)."""
        if not token or len(token) > REFRESH_TOKEN_MAX_LENGTH:
            return
        now = _now()
        try:
            ref = await self.repo.find_token(hash_refresh_token(token))
            if ref is None:
                await self.db.rollback()
                return
            session = await self.repo.lock_session(ref.session_id)
            if session is None or session.revoked_at is not None:
                await self.db.rollback()
                return
            await self.repo.revoke_session(session.id, "logout", now)
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            raise
        log.info("auth.logged_out")
        log.info("auth.session_revoked", session_id=str(session.id), reason="logout")

    async def logout_all(self, user_id: uuid.UUID) -> int:
        """Revoke every live session of the user; user row locked first."""
        now = _now()
        try:
            try:
                await self.repo.lock_user(user_id, share=False)
            except LookupError:
                await self.db.rollback()
                return 0
            revoked = await self.repo.revoke_all_for_user(user_id, "logout_all", now)
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            raise
        for sid in revoked:
            log.info("auth.session_revoked", session_id=str(sid), reason="logout_all")
        return len(revoked)

    async def reset_password(self, user_id: uuid.UUID, password_hash: str) -> int:
        """Set a new password and revoke every session, in one transaction.

        Only after an emailed code proved control of the address. An account
        whose email is not verified stays closed (fail-closed, Phase 1).
        """
        now = _now()
        try:
            try:
                verified_at = await self.repo.lock_user(user_id, share=False)
            except LookupError:
                raise AccountNotVerifiedError("user not found") from None
            if verified_at is None:
                raise AccountNotVerifiedError("email not verified")
            await self.repo.set_password_hash(user_id, password_hash)
            revoked = await self.repo.revoke_all_for_user(
                user_id, "password_reset", now
            )
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            raise
        log.info("auth.password_reset", revoked=len(revoked))
        return len(revoked)

    # ───────────────────────── maintenance ─────────────────────────
    async def cleanup(self, retention_days: int = 30) -> tuple[int, int]:
        """Delete sessions ended more than ``retention_days`` ago and erase
        expired recovery data (design 14.4). Returns (sessions, recoveries).
        """
        if retention_days < 1:
            raise ValueError("retention_days must be at least 1")
        now = _now()
        try:
            deleted = await self.repo.delete_ended_sessions(
                now - timedelta(days=retention_days)
            )
            cleared = await self.repo.clear_all_expired_recovery(now)
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            raise
        log.info("auth.sessions_cleaned", deleted=deleted, recoveries_cleared=cleared)
        return deleted, cleared

    # ───────────────────────── per-request check ─────────────────────────
    async def is_live(self, session_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        return await self.repo.is_session_live(session_id, user_id, _now())


def _within_own_window(used_at: datetime, now: datetime) -> bool:
    """True while ``now`` is inside the window that began when this token was used.

    ``used_at`` is written once (``mark_used`` only sets it while NULL), so no
    later request can move the end of this window.
    """
    window = timedelta(seconds=get_settings().session_refresh_recovery_seconds)
    return now < used_at + window


def _recoverable(successor: Successor | None, now: datetime) -> bool:
    return (
        successor is not None
        and successor.used_at is None
        and successor.recovery_ciphertext is not None
        and successor.recovery_nonce is not None
        and successor.recovery_version is not None
        and successor.recovery_expires_at is not None
        and successor.recovery_expires_at > now
    )
