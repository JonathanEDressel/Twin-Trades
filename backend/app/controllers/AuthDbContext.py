from datetime import datetime, timezone

from sqlalchemy import select, update, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.UserModel import RefreshToken, OtpToken, LoginAudit, OAuthState


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AuthDbContext:

    def __init__(self, session: AsyncSession):
        self.session = session

    # ── Refresh tokens / sessions ────────────────────────────────────────────

    async def find_refresh_token(self, token_hash: str) -> RefreshToken | None:
        """The token row whether or not it is revoked (revoked rows signal reuse)."""
        result = await self.session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
        return result.scalar_one_or_none()

    async def insert_refresh_token(self, user_id: int, token_hash: str, expires_at: datetime, family_id: str,
                                   mfa_verified_at: datetime | None = None) -> RefreshToken:
        token = RefreshToken(user_id=user_id, token_hash=token_hash, expires_at=expires_at, family_id=family_id,
                             mfa_verified_at=mfa_verified_at)
        self.session.add(token)
        await self.session.flush()
        return token

    async def claim_refresh_token(self, token_id: int) -> bool:
        """Revoke one token atomically. False if it was already revoked (a reuse or a race)."""
        result = await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.id == token_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
        return result.rowcount == 1

    async def revoke_family(self, family_id: str) -> int:
        result = await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
        return result.rowcount

    async def revoke_all_refresh_tokens(self, user_id: int) -> int:
        result = await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
        return result.rowcount

    async def is_session_active(self, user_id: int, family_id: str) -> bool:
        """A session is live while its family still holds an unrevoked, unexpired token."""
        result = await self.session.execute(
            select(RefreshToken.id).where(
                RefreshToken.user_id == user_id,
                RefreshToken.family_id == family_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > _now(),
            ).limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def is_session_mfa_verified(self, user_id: int, family_id: str, since: datetime) -> bool:
        """The session is live and proved a second factor at or after `since`."""
        result = await self.session.execute(
            select(RefreshToken.id).where(
                RefreshToken.user_id == user_id,
                RefreshToken.family_id == family_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > _now(),
                RefreshToken.mfa_verified_at >= since,
            ).limit(1)
        )
        return result.scalar_one_or_none() is not None

    # ── OTP ──────────────────────────────────────────────────────────────────

    async def find_otp_token(self, user_id: int, purpose: str) -> OtpToken | None:
        result = await self.session.execute(
            select(OtpToken)
            .where(
                OtpToken.user_id == user_id,
                OtpToken.purpose == purpose,
                OtpToken.used_at.is_(None),
                OtpToken.expires_at > _now(),
            )
            .order_by(OtpToken.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def insert_otp_token(self, user_id: int, otp_hash: str, purpose: str, expires_at: datetime) -> OtpToken:
        token = OtpToken(user_id=user_id, otp_hash=otp_hash, purpose=purpose, expires_at=expires_at)
        self.session.add(token)
        await self.session.flush()
        return token

    async def record_failed_otp_attempt(self, otp_id: int, max_attempts: int) -> None:
        """Count a wrong guess; burn the code once it reaches max_attempts."""
        await self.session.execute(
            update(OtpToken).where(OtpToken.id == otp_id).values(attempts=OtpToken.attempts + 1)
        )
        await self.session.execute(
            update(OtpToken)
            .where(OtpToken.id == otp_id, OtpToken.attempts >= max_attempts, OtpToken.used_at.is_(None))
            .values(used_at=_now())
        )

    async def claim_otp(self, otp_id: int) -> bool:
        """Mark a code used atomically. False if it was already used."""
        result = await self.session.execute(
            update(OtpToken)
            .where(OtpToken.id == otp_id, OtpToken.used_at.is_(None))
            .values(used_at=_now())
        )
        return result.rowcount == 1

    async def invalidate_otps(self, user_id: int, purpose: str) -> None:
        await self.session.execute(
            update(OtpToken)
            .where(OtpToken.user_id == user_id, OtpToken.purpose == purpose, OtpToken.used_at.is_(None))
            .values(used_at=_now())
        )

    async def count_otps_since(self, user_id: int, purpose: str, since: datetime) -> int:
        result = await self.session.execute(
            select(func.count(OtpToken.id)).where(
                OtpToken.user_id == user_id,
                OtpToken.purpose == purpose,
                OtpToken.created_at >= since,
            )
        )
        return result.scalar_one()

    # ── Login audit / per-account throttling ────────────────────────────────

    async def insert_login_audit(self, user_id: int | None, ip: str | None, user_agent: str | None, success: bool,
                                 reason: str | None = None) -> None:
        audit = LoginAudit(
            user_id=user_id,
            ip_address=ip,
            user_agent=(user_agent or "")[:500] or None,
            success=success,
            reason=reason,
        )
        self.session.add(audit)
        await self.session.flush()

    async def count_failed_logins_since(self, user_id: int, since: datetime, ip: str | None = None,
                                        by_ip: bool = False) -> int:
        """Failed attempts on the account since `since`; with by_ip, only those from `ip`."""
        conditions = [
            LoginAudit.user_id == user_id,
            LoginAudit.success.is_(False),
            # Attempts made while already locked don't extend the lock.
            or_(LoginAudit.reason.is_(None), LoginAudit.reason != "locked"),
            LoginAudit.created_at >= since,
        ]
        if by_ip:
            conditions.append(LoginAudit.ip_address.is_(None) if ip is None else LoginAudit.ip_address == ip)
        result = await self.session.execute(select(func.count(LoginAudit.id)).where(*conditions))
        return result.scalar_one()

    # ── OAuth state ──────────────────────────────────────────────────────────

    async def insert_oauth_state(self, user_id: int, brokerage_slug: str, state_hash: str, expires_at: datetime) -> None:
        self.session.add(OAuthState(
            user_id=user_id, brokerage_slug=brokerage_slug, state_hash=state_hash, expires_at=expires_at,
        ))
        await self.session.flush()

    async def consume_oauth_state(self, user_id: int, brokerage_slug: str, state_hash: str) -> bool:
        """Use a state exactly once, and only by the user and brokerage it was issued for."""
        result = await self.session.execute(
            update(OAuthState)
            .where(
                OAuthState.state_hash == state_hash,
                OAuthState.user_id == user_id,
                OAuthState.brokerage_slug == brokerage_slug,
                OAuthState.used_at.is_(None),
                OAuthState.expires_at > _now(),
            )
            .values(used_at=_now())
        )
        return result.rowcount == 1
