import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.AuthDbContext import AuthDbContext
from app.controllers.UserDbContext import UserDbContext
from app.helper.ErrorHandler import UnauthorizedError, ConflictError, BadRequestError
from app.helper.Security import Security, REFRESH_TOKEN_EXPIRE_DAYS
from app.integrations.Mailer import send_email
from app.schemas.Auth import (
    LoginPayload, RegisterPayload, RefreshPayload, TokenResponse, ChangePasswordPayload,
)

log = structlog.get_logger(__name__)

OTP_TTL = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5
# Per-account limits, stored in the database so they hold across workers and
# can't be dodged by changing IP address.
LOGIN_FAILURE_WINDOW = timedelta(minutes=15)
LOGIN_MAX_FAILURES = 10
# Admin accounts lock sooner. Wrong passwords, authenticator codes and recovery
# codes all count (login_audits rows with success = false).
ADMIN_LOGIN_MAX_FAILURES = 5
ADMIN_ROLES = frozenset({"admin", "ultimate_admin"})
# Failures across all IPs past the limit slow every attempt by this much more, up to the cap.
THROTTLE_STEP_SECONDS = 0.25
THROTTLE_MAX_SECONDS = 3.0
OTP_SEND_WINDOW = timedelta(hours=1)
OTP_MAX_SENDS = 3

_INVALID_LOGIN = "Invalid email or password"
_INVALID_RESET = "Invalid or expired reset code"
_INVALID_CODE = "Invalid or expired code"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _failure_limit(user) -> int:
    return ADMIN_LOGIN_MAX_FAILURES if user.role.value in ADMIN_ROLES else LOGIN_MAX_FAILURES


class AuthService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.auth_db = AuthDbContext(session)
        self.user_db = UserDbContext(session)

    # ── Sessions ─────────────────────────────────────────────────────────────

    async def _issue_tokens(self, user, family_id: str | None = None,
                            mfa_verified_at: datetime | None = None) -> TokenResponse:
        """New refresh token (in a new or existing session) plus a matching access token.
        `mfa_verified_at` carries the session's second-factor time across rotations."""
        family_id = family_id or uuid.uuid4().hex
        raw_refresh = Security.new_opaque_token()
        await self.auth_db.insert_refresh_token(
            user.id,
            Security.hash_refresh_token(raw_refresh),
            _utcnow() + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
            family_id,
            mfa_verified_at=mfa_verified_at,
        )
        return TokenResponse(access_token=Security.create_access_token(user, family_id), refresh_token=raw_refresh)

    async def _revoke_everything(self, user_id: int) -> None:
        """Kill every session and every outstanding access token for the user."""
        await self.auth_db.revoke_all_refresh_tokens(user_id)
        await self.user_db.bump_token_version(user_id)

    async def account_locked(self, user, ip: str | None) -> bool:
        """Locked for this IP only. Failures from other addresses never lock out the
        owner (otherwise anyone who knows an admin's email could keep them out by
        failing from rotating IPs); they only slow sign-in down (`throttle`)."""
        since = _utcnow() - LOGIN_FAILURE_WINDOW
        failures = await self.auth_db.count_failed_logins_since(user.id, since, ip=ip, by_ip=True)
        return failures >= _failure_limit(user)

    async def throttle(self, user) -> None:
        """Account-wide brake: past the limit across all IPs, every attempt waits a
        little longer (capped), right or wrong. A correct password still gets in."""
        failures = await self.auth_db.count_failed_logins_since(user.id, _utcnow() - LOGIN_FAILURE_WINDOW)
        extra = failures - _failure_limit(user)
        if extra >= 0:
            await asyncio.sleep(min(THROTTLE_MAX_SECONDS, THROTTLE_STEP_SECONDS * (extra + 1)))

    async def login(self, payload: LoginPayload, ip: str | None, user_agent: str | None) -> TokenResponse:
        user = await self.user_db.find_by_email(payload.email)

        if user is None:
            Security.burn_password_check(payload.password)
            await self.auth_db.insert_login_audit(None, ip, user_agent, False, "unknown_user")
            await self.session.commit()
            log.warning("auth_failed_login", user_id=None, ip=ip, reason="unknown_user")
            raise UnauthorizedError(_INVALID_LOGIN)

        await self.throttle(user)
        locked = await self.account_locked(user, ip)
        password_ok = Security.verify_password(payload.password, user.password_hash)
        if locked or not password_ok or not user.is_active:
            reason = "locked" if locked else "bad_password" if not password_ok else "inactive"
            await self.auth_db.insert_login_audit(user.id, ip, user_agent, False, reason)
            await self.session.commit()
            log.warning("auth_failed_login", user_id=user.id, ip=ip, reason=reason)
            raise UnauthorizedError(_INVALID_LOGIN)

        if Security.password_needs_rehash(user.password_hash):
            # bcrypt (or older settings) to Argon2id, now that we have the password.
            user.password_hash = Security.hash_password(payload.password)
        tokens = await self._issue_tokens(user)
        await self.auth_db.insert_login_audit(user.id, ip, user_agent, True)
        await self.session.commit()
        return tokens

    async def register(self, payload: RegisterPayload) -> TokenResponse:
        if await self.user_db.find_by_email(payload.email):
            raise ConflictError("Email already registered")
        if await self.user_db.find_by_username(payload.username):
            raise ConflictError("Username already taken")

        user = await self.user_db.insert(
            email=payload.email.lower(),
            username=payload.username,
            password_hash=Security.hash_password(payload.password),
            display_name=payload.display_name,
        )
        tokens = await self._issue_tokens(user)
        await self.session.commit()
        return tokens

    async def refresh_tokens(self, payload: RefreshPayload) -> TokenResponse:
        token = await self.auth_db.find_refresh_token(Security.hash_refresh_token(payload.refresh_token))
        if token is None:
            raise UnauthorizedError("Invalid or expired refresh token")

        if token.revoked_at is not None:
            # A rotated token came back: either it was stolen or the client is
            # replaying it. Either way, end the whole session.
            revoked = await self.auth_db.revoke_family(token.family_id)
            await self.session.commit()
            if revoked:
                log.warning("refresh_token_reuse_detected", user_id=token.user_id)
            raise UnauthorizedError("Invalid or expired refresh token")

        if token.expires_at.replace(tzinfo=timezone.utc) < _utcnow():
            raise UnauthorizedError("Refresh token expired")

        user = await self.user_db.find_by_id(token.user_id)
        if user is None or not user.is_active:
            await self.auth_db.revoke_family(token.family_id)
            await self.session.commit()
            raise UnauthorizedError("Invalid or expired refresh token")

        if not await self.auth_db.claim_refresh_token(token.id):
            # Lost a race with another refresh of the same token: treat as reuse.
            await self.auth_db.revoke_family(token.family_id)
            await self.session.commit()
            raise UnauthorizedError("Invalid or expired refresh token")

        # _issue_tokens re-applies the change_password_only scope while
        # must_change_password is set, so refreshing can't skip a forced change.
        tokens = await self._issue_tokens(user, family_id=token.family_id, mfa_verified_at=token.mfa_verified_at)
        await self.session.commit()
        return tokens

    async def logout(self, session_id: str, user_id: int) -> None:
        await self.auth_db.revoke_family(session_id)
        await self.session.commit()

    async def logout_everywhere(self, user_id: int) -> None:
        await self._revoke_everything(user_id)
        await self.session.commit()

    async def change_password(self, payload: ChangePasswordPayload, user) -> TokenResponse:
        if not Security.verify_password(payload.current_password, user.password_hash):
            log.warning("auth_change_password_failed", user_id=user.id)
            raise BadRequestError("Current password is incorrect")
        if Security.verify_password(payload.new_password, user.password_hash):
            raise BadRequestError("New password must be different from the current password")

        await self.user_db.update_by_id(
            user.id,
            password_hash=Security.hash_password(payload.new_password),
            must_change_password=False,
        )
        await self._revoke_everything(user.id)
        await self.session.refresh(user)
        tokens = await self._issue_tokens(user)
        await self.session.commit()
        return tokens

    # ── OTP ──────────────────────────────────────────────────────────────────

    async def _send_otp(self, user, purpose: str, subject: str, intro: str) -> None:
        """Issue a fresh code unless the account has hit its hourly send limit."""
        sent = await self.auth_db.count_otps_since(user.id, purpose, _utcnow() - OTP_SEND_WINDOW)
        if sent >= OTP_MAX_SENDS:
            log.warning("otp_send_limit_reached", user_id=user.id, purpose=purpose)
            return

        await self.auth_db.invalidate_otps(user.id, purpose)
        raw_otp = Security.generate_otp()
        await self.auth_db.insert_otp_token(user.id, Security.hash_otp(raw_otp), purpose, _utcnow() + OTP_TTL)
        await self.session.commit()

        html = (
            f"<p>{intro} <strong>{raw_otp}</strong></p>"
            f"<p>This code expires in 10 minutes. Never share it with anyone, including Twin Trades staff.</p>"
        )
        await send_email(user.email, subject, html)

    async def _check_otp(self, user_id: int, otp: str, purpose: str, error_message: str) -> None:
        """Verify and consume a code. Wrong guesses count; 5 burn the code."""
        row = await self.auth_db.find_otp_token(user_id, purpose)
        if row is None:
            raise BadRequestError(error_message)
        if not Security.verify_otp(otp, row.otp_hash):
            await self.auth_db.record_failed_otp_attempt(row.id, OTP_MAX_ATTEMPTS)
            await self.session.commit()
            raise BadRequestError(error_message)
        if not await self.auth_db.claim_otp(row.id):
            raise BadRequestError(error_message)

    async def request_otp(self, user, purpose: str) -> None:
        await self._send_otp(user, purpose, "Your verification code", "Your verification code is:")

    async def verify_otp(self, user_id: int, otp: str, purpose: str) -> bool:
        await self._check_otp(user_id, otp, purpose, _INVALID_CODE)
        await self.session.commit()
        return True

    # ── Password reset ───────────────────────────────────────────────────────

    async def forgot_password(self, email: str) -> None:
        user = await self.user_db.find_by_email(email)
        if user is None or not user.is_active:
            return
        await self._send_otp(
            user, "password_reset", "Reset your password",
            "Your password reset code is:",
        )

    async def reset_password(self, email: str, token: str, new_password: str) -> None:
        user = await self.user_db.find_by_email(email)
        if user is None or not user.is_active:
            Security.burn_password_check(token)
            raise BadRequestError(_INVALID_RESET)

        await self._check_otp(user.id, token, "password_reset", _INVALID_RESET)
        await self.user_db.update_by_id(
            user.id,
            password_hash=Security.hash_password(new_password),
            must_change_password=False,
        )
        await self._revoke_everything(user.id)
        await self.session.commit()
