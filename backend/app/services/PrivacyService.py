"""Privacy requests a site admin carries out for a user (the privacy page's "a copy
of your data" and "erasure").

- ``export_user``: everything stored about one user, as JSON. Secrets (password and
  OTP hashes, sealed brokerage logins and tokens, data keys, purchase tokens, push
  token) are left out; the phone number is unsealed so the copy is readable.
- ``erase_user``: for an account already deleted. Removes what identifies the person
  and every stored secret, and keeps the records the law or our obligations need
  (orders, approvals, purchases, the brokerage audit chain), now tied to an
  anonymous account. Database backups still hold the old values until they age out
  (``BACKUP_KEEP``).
"""
from __future__ import annotations

import enum
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.ErrorHandler import BadRequestError, NotFoundError
from app.helper.Security import Security
from app.models.BrokerageModel import BrokerageConnection, DirectConsent
from app.models.OrderModel import (
    BrokerageAuditLog, MembershipPosition, PortfolioContribution, TradeBatch, TradeBatchOrder,
    UserConfirmation,
)
from app.models.PortfolioModel import Portfolio, UserPortfolio
from app.models.SubscriptionBillingEventModel import SubscriptionBillingEvent
from app.models.SubscriptionModel import Subscription
from app.models.TradeModel import Trade, UserRebalanceDecision
from app.models.UserModel import LoginAudit, MfaRecoveryCode, OAuthState, OtpToken, RefreshToken, User
from app.services.ChangeLogService import ChangeLogService
from app.services.DataKeyService import PHONE_NUMBER, DataKeyService

# Never part of an export: secrets, keys, hashes that stand in for secrets.
_SECRET_COLUMNS = frozenset({
    "password_hash", "dek_wrapped", "dek_kek_id", "token_version", "apns_device_token",
    "store_account_token", "access_token_enc", "refresh_token_enc", "direct_login_enc",
    "token_hash", "otp_hash", "state_hash", "payload_hash", "prev_hash", "entry_hash",
    "step_up_jti", "google_purchase_token", "google_token_hash",
    "totp_secret_enc", "totp_pending_enc", "totp_last_step", "code_hash",
})

ERASED_DOMAIN = "erased.invalid"


def _value(v):
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, enum.Enum):
        return v.value
    if isinstance(v, (bytes, bytearray, memoryview)):
        return None
    return v


def _row(obj) -> dict:
    return {c.name: _value(getattr(obj, c.key, None))
            for c in obj.__table__.columns if c.name not in _SECRET_COLUMNS}


def is_erased(user: User) -> bool:
    return (user.email or "").endswith("@" + ERASED_DOMAIN)


class PrivacyService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def _user(self, user_id: int) -> User:
        user = await self.session.get(User, user_id)
        if user is None:
            raise NotFoundError("User not found")
        return user

    async def _all(self, model, *where) -> list:
        return list((await self.session.execute(select(model).where(*where))).scalars().all())

    async def export_user(self, actor_id: int, user_id: int) -> dict:
        user = await self._user(user_id)
        profile = _row(user)
        try:
            profile["phone_number"] = await DataKeyService(self.session).unseal_optional(
                user_id, PHONE_NUMBER, user.phone_number)
        except Exception:
            profile["phone_number"] = None       # key gone (erased): nothing readable to give

        memberships = await self._all(UserPortfolio, UserPortfolio.user_id == user_id)
        membership_ids = [m.id for m in memberships]
        names = {}
        if memberships:
            names = dict((await self.session.execute(
                select(Portfolio.id, Portfolio.name).where(Portfolio.id.in_({m.portfolio_id for m in memberships}))
            )).all())
        batches = await self._all(TradeBatch, TradeBatch.user_id == user_id)
        batch_ids = [b.id for b in batches]

        data = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "profile": profile,
            "portfolios": [{**_row(m), "portfolio_name": names.get(m.portfolio_id)} for m in memberships],
            "positions": [_row(p) for p in (await self._all(
                MembershipPosition, MembershipPosition.membership_id.in_(membership_ids))
                if membership_ids else [])],
            "contributions": [_row(c) for c in await self._all(
                PortfolioContribution, PortfolioContribution.user_id == user_id)],
            "order_batches": [_row(b) for b in batches],
            "batch_orders": [_row(o) for o in (await self._all(
                TradeBatchOrder, TradeBatchOrder.batch_id.in_(batch_ids)) if batch_ids else [])],
            "approvals": [_row(c) for c in await self._all(UserConfirmation, UserConfirmation.user_id == user_id)],
            "trades": [_row(t) for t in await self._all(Trade, Trade.user_id == user_id)],
            "rebalance_decisions": [_row(d) for d in await self._all(
                UserRebalanceDecision, UserRebalanceDecision.user_id == user_id)],
            "brokerage_accounts": [_row(c) for c in await self._all(
                BrokerageConnection, BrokerageConnection.user_id == user_id)],
            "brokerage_consents": [_row(c) for c in await self._all(DirectConsent, DirectConsent.user_id == user_id)],
            "brokerage_activity": [_row(a) for a in await self._all(
                BrokerageAuditLog, BrokerageAuditLog.user_id == user_id)],
            "subscriptions": [_row(s) for s in await self._all(Subscription, Subscription.user_id == user_id)],
            "billing_events": [_row(e) for e in await self._all(
                SubscriptionBillingEvent, SubscriptionBillingEvent.user_id == user_id)],
            "sign_ins": [_row(a) for a in await self._all(LoginAudit, LoginAudit.user_id == user_id)],
        }
        await ChangeLogService(self.session).record(
            actor_id=actor_id, entity_type="user", entity_id=user_id, action="export")
        await self.session.commit()
        return data

    async def erase_user(self, actor_id: int, user_id: int) -> None:
        user = await self._user(user_id)
        if user.deleted_at is None:
            raise BadRequestError("Delete the account first, then erase its personal data")
        if is_erased(user):
            return
        now = datetime.now(timezone.utc)

        # Who they were, how to reach them, and every secret. Written as one UPDATE, not
        # through the loaded object (a data key created by a bulk update isn't in it).
        await self.session.execute(update(User).where(User.id == user_id).values(
            email=f"erased-{user_id}@{ERASED_DOMAIN}",
            username=f"erased#{user_id}",                 # '#' can't be registered: no clash
            display_name=None,
            avatar_url=None,
            phone_number=None,
            apns_device_token=None,
            password_hash=Security.hash_password(secrets.token_urlsafe(32)),   # unusable
            is_active=False,
            dek_wrapped=None,                             # anything still sealed can't be opened
            dek_kek_id=None,
            totp_secret_enc=None,
            totp_pending_enc=None,
            totp_enabled_at=None,
            totp_last_step=None,
            token_version=User.token_version + 1,
        ).execution_options(synchronize_session=False))

        await self.session.execute(update(BrokerageConnection).where(BrokerageConnection.user_id == user_id).values(
            access_token_enc=None, refresh_token_enc=None, direct_login_enc=None, token_expires_at=None,
            nickname=None, account_name=None, is_active=False,
        ))
        await self.session.execute(update(BrokerageConnection).where(
            BrokerageConnection.user_id == user_id, BrokerageConnection.revoked_at.is_(None)).values(revoked_at=now))
        await self.session.execute(delete(OtpToken).where(OtpToken.user_id == user_id))
        await self.session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
        await self.session.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))
        await self.session.execute(delete(OAuthState).where(OAuthState.user_id == user_id))
        await self.session.execute(update(LoginAudit).where(LoginAudit.user_id == user_id).values(
            ip_address=None, user_agent=None))

        await ChangeLogService(self.session).record(
            actor_id=actor_id, entity_type="user", entity_id=user_id, action="erase")
        await self.session.commit()
        await self.session.refresh(user)     # drop the values loaded before the UPDATE
