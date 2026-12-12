"""Authenticator-app two-factor authentication for admin roles.

Admin and ultimate_admin accounts must set up an authenticator app, and their
session must have proved a code within MFA_SESSION_HOURS, before any /admin route
answers (RoleMiddleware.require_admin). Signing in itself is unchanged, so the
mobile app keeps working for admins as ordinary users.

- A TOTP secret is sealed with the user's data key and shown only once, to the
  account itself, while it is being set up.
- Each 30-second code is accepted once (users.totp_last_step).
- Proving a code starts a NEW session (new refresh-token family) and revokes the
  old one, so a token taken before the second factor never gains admin access.
- Wrong codes are login failures (reason bad_totp) and count toward the lockout.
"""
from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.AuthDbContext import AuthDbContext
from app.helper import Totp
from app.helper.ErrorHandler import AppError, BadRequestError, ConflictError, ForbiddenError
from app.models.UserModel import MfaRecoveryCode, User
from app.schemas.Auth import MfaConfirmResponse, MfaSetupResponse, MfaStatusResponse, TokenResponse
from app.services.DataKeyService import TOTP_PENDING, TOTP_SECRET, DataKeyService

log = structlog.get_logger(__name__)

MFA_SESSION_HOURS = 12
RECOVERY_CODE_COUNT = 10
ADMIN_ROLES = frozenset({"admin", "ultimate_admin"})

_INVALID_CODE = "Invalid or expired code"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MfaEnrollRequiredError(AppError):
    def __init__(self):
        super().__init__(403, "Set up two-factor authentication to use the admin tools.", code="MFA_ENROLL_REQUIRED")


class MfaRequiredError(AppError):
    def __init__(self):
        super().__init__(403, "Enter a code from your authenticator app to continue.", code="MFA_REQUIRED")


def requires_mfa(user) -> bool:
    return user.role.value in ADMIN_ROLES


class MfaService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.auth_db = AuthDbContext(session)
        self.keys = DataKeyService(session)

    # ── Status ───────────────────────────────────────────────────────────────

    async def session_verified(self, user_id: int, session_id: str) -> bool:
        since = _utcnow() - timedelta(hours=MFA_SESSION_HOURS)
        return await self.auth_db.is_session_mfa_verified(user_id, session_id, since)

    async def status(self, user, session_id: str) -> MfaStatusResponse:
        enrolled = user.totp_enabled_at is not None
        left = 0
        if enrolled:
            left = (await self.session.execute(
                select(func.count(MfaRecoveryCode.id)).where(
                    MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None))
            )).scalar_one()
        return MfaStatusResponse(
            required=requires_mfa(user),
            enrolled=enrolled,
            verified=enrolled and await self.session_verified(user.id, session_id),
            recovery_codes_left=left,
        )

    # ── Setting up ───────────────────────────────────────────────────────────

    def _only_admin_roles(self, user) -> None:
        if not requires_mfa(user):
            raise ForbiddenError("Two-factor authentication is only used for admin accounts")

    async def setup(self, user) -> MfaSetupResponse:
        """Start (or restart) setting up. Returns the secret once; it is not stored in
        the clear and is never shown again."""
        self._only_admin_roles(user)
        if user.totp_enabled_at is not None:
            raise ConflictError("Two-factor authentication is already set up")
        secret = Totp.new_secret()
        user.totp_pending_enc = await self.keys.seal(user.id, TOTP_PENDING, secret)
        await self.session.commit()
        log.info("mfa_setup_started", user_id=user.id)
        return MfaSetupResponse(secret=secret, otpauth_uri=Totp.provisioning_uri(secret, user.email))

    async def confirm(self, user, session_id: str, code: str, ip: str | None, user_agent: str | None) -> MfaConfirmResponse:
        """Finish setting up with the first code. Returns recovery codes (once) and a
        new, verified session."""
        self._only_admin_roles(user)
        await self.session.refresh(user)
        if user.totp_enabled_at is not None:
            raise ConflictError("Two-factor authentication is already set up")
        if not user.totp_pending_enc:
            raise BadRequestError("Start setting up two-factor authentication first")
        await self._refuse_if_locked(user, ip, user_agent)

        secret = await self.keys.unseal(user.id, TOTP_PENDING, user.totp_pending_enc)
        step = Totp.matching_step(secret, code)
        if step is None:
            await self._failed(user, ip, user_agent)
        user.totp_secret_enc = await self.keys.seal(user.id, TOTP_SECRET, secret)
        user.totp_pending_enc = None
        user.totp_enabled_at = _utcnow()
        user.totp_last_step = step

        codes = await self._new_recovery_codes(user.id)
        tokens = await self._elevate(user, session_id)
        await self.session.commit()
        log.info("mfa_enabled", user_id=user.id)
        return MfaConfirmResponse(**tokens.model_dump(), recovery_codes=codes)

    async def _new_recovery_codes(self, user_id: int) -> list[str]:
        await self.session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
        codes = [Totp.new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
        self.session.add_all(MfaRecoveryCode(user_id=user_id, code_hash=Totp.hash_recovery_code(c)) for c in codes)
        await self.session.flush()
        return codes

    # ── Proving a code ───────────────────────────────────────────────────────

    async def verify(self, user, session_id: str, code: str | None, recovery_code: str | None,
                     ip: str | None, user_agent: str | None) -> TokenResponse:
        """Prove the second factor for this sign-in. Returns a new, verified session."""
        self._only_admin_roles(user)
        await self.session.refresh(user)
        if user.totp_enabled_at is None:
            raise MfaEnrollRequiredError()
        await self._refuse_if_locked(user, ip, user_agent)

        if code is not None:
            ok = await self._accept_totp(user, code)
        else:
            ok = await self._use_recovery_code(user.id, recovery_code or "")
            if ok:
                log.warning("mfa_recovery_code_used", user_id=user.id)
        if not ok:
            await self._failed(user, ip, user_agent)

        tokens = await self._elevate(user, session_id)
        await self.session.commit()
        return tokens

    async def check_totp(self, user, code: str, ip: str | None, user_agent: str | None) -> None:
        """A fresh authenticator code for a sensitive action (step-up). Recovery codes
        are not accepted here. Raises on a wrong code; the caller commits."""
        await self.session.refresh(user)
        if user.totp_enabled_at is None:
            raise MfaEnrollRequiredError()
        await self._refuse_if_locked(user, ip, user_agent)
        if not await self._accept_totp(user, code):
            await self._failed(user, ip, user_agent)

    async def _accept_totp(self, user, code: str) -> bool:
        secret = await self.keys.unseal(user.id, TOTP_SECRET, user.totp_secret_enc)
        step = Totp.matching_step(secret, code)
        if step is None:
            return False
        # Atomic: a code for a step already used (or older) is refused, even in a race.
        result = await self.session.execute(
            update(User)
            .where(User.id == user.id, or_(User.totp_last_step.is_(None), User.totp_last_step < step))
            .values(totp_last_step=step)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            return False
        user.totp_last_step = step      # keep the loaded object in step with the row
        return True

    async def _use_recovery_code(self, user_id: int, value: str) -> bool:
        if len(Totp.normalize_recovery_code(value)) != 16:
            return False
        result = await self.session.execute(
            update(MfaRecoveryCode)
            .where(MfaRecoveryCode.user_id == user_id,
                   MfaRecoveryCode.code_hash == Totp.hash_recovery_code(value),
                   MfaRecoveryCode.used_at.is_(None))
            .values(used_at=_utcnow())
        )
        return result.rowcount == 1

    async def _refuse_if_locked(self, user, ip, user_agent) -> None:
        from app.services.AuthService import AuthService
        if await AuthService(self.session).account_locked(user):
            await self.auth_db.insert_login_audit(user.id, ip, user_agent, False, "locked")
            await self.session.commit()
            log.warning("mfa_refused_locked", user_id=user.id, ip=ip)
            raise BadRequestError(_INVALID_CODE)

    async def _failed(self, user, ip, user_agent) -> None:
        # Nothing was written on the failing path (a refused step or recovery code
        # updates no row), so only the audit row is committed.
        await self.auth_db.insert_login_audit(user.id, ip, user_agent, False, "bad_totp")
        await self.session.commit()
        log.warning("auth_failed_login", user_id=user.id, ip=ip, reason="bad_totp")
        raise BadRequestError(_INVALID_CODE)

    async def _elevate(self, user, old_session_id: str) -> TokenResponse:
        """Replace the session with a new one marked as verified."""
        from app.services.AuthService import AuthService
        await self.auth_db.revoke_family(old_session_id)
        return await AuthService(self.session)._issue_tokens(user, mfa_verified_at=_utcnow())

    # ── Reset ────────────────────────────────────────────────────────────────

    async def reset(self, user_id: int) -> None:
        """Remove the authenticator and recovery codes. The caller ends the user's
        sessions and commits."""
        user = await self.session.get(User, user_id)
        if user is None:
            return
        user.totp_secret_enc = None
        user.totp_pending_enc = None
        user.totp_enabled_at = None
        user.totp_last_step = None
        await self.session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
