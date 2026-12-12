"""Billing rules from the security audit: entitlement honours expires_at even when a
notification was missed, Family Sharing copies are refused, and Apple lifetime
purchases are re-checked for refunds."""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from app.controllers.SubscriptionDbContext import SubscriptionDbContext
from app.models.SubscriptionModel import Subscription, SubscriptionPlan, SubscriptionStatus, SubscriptionStore
from app.services.StorekitService import RevokedTransactionError
from app.services.SubscriptionService import SubscriptionService
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import _user


async def _sub(session, user, status, expires_in_days, plan=SubscriptionPlan.monthly, **kw):
    expires = None if expires_in_days is None else datetime.now(timezone.utc) + timedelta(days=expires_in_days)
    sub = Subscription(user_id=user.id, plan=plan, status=status, amount_paid=Decimal("8.99"),
                       currency="USD", expires_at=expires, **kw)
    session.add(sub)
    await session.commit()
    return sub


class TestEntitlementHonoursExpiry:

    async def test_active_row_long_past_expiry_gives_no_access(self, session):
        user = await _user(session, subscription_exempt=False)
        await _sub(session, user, SubscriptionStatus.active, -5)
        assert await SubscriptionDbContext(session).find_active_for_user(user.id) is None

    async def test_active_row_just_past_expiry_keeps_access(self, session):
        user = await _user(session, subscription_exempt=False)
        await _sub(session, user, SubscriptionStatus.active, -1)
        assert await SubscriptionDbContext(session).find_active_for_user(user.id) is not None

    async def test_grace_period_keeps_access_within_the_store_grace(self, session):
        user = await _user(session, subscription_exempt=False)
        await _sub(session, user, SubscriptionStatus.grace_period, -10)
        assert await SubscriptionDbContext(session).find_active_for_user(user.id) is not None

    async def test_grace_period_ends_after_the_longest_store_grace(self, session):
        user = await _user(session, subscription_exempt=False)
        await _sub(session, user, SubscriptionStatus.grace_period, -40)
        assert await SubscriptionDbContext(session).find_active_for_user(user.id) is None

    async def test_lifetime_never_expires(self, session):
        user = await _user(session, subscription_exempt=False)
        await _sub(session, user, SubscriptionStatus.active, None, plan=SubscriptionPlan.lifetime)
        assert await SubscriptionDbContext(session).find_active_for_user(user.id) is not None


class TestApple:

    async def test_family_shared_purchase_is_refused(self, client, session):
        user = await _user(session, subscription_exempt=False)
        signed = {"transactionId": f"t{uuid.uuid4().hex[:8]}", "bundleId": "com.twintrades.app",
                  "productId": "com.twintrades.app.lifetime", "expiresDate": None,
                  "originalTransactionId": f"o{uuid.uuid4().hex[:8]}", "inAppOwnershipType": "FAMILY_SHARED"}
        with patch("app.services.StorekitService.StorekitService.verify_transaction",
                   new=AsyncMock(return_value=signed)):
            resp = await client.post("/subscriptions/verify-apple", headers=await auth_headers(session, user),
                                     json={"transaction_id": signed["transactionId"]})
        assert resp.status_code == 400

    async def test_revoked_lifetime_is_ended_by_the_weekly_check(self, session, monkeypatch):
        user = await _user(session, subscription_exempt=False)
        revoked = await _sub(session, user, SubscriptionStatus.active, None, plan=SubscriptionPlan.lifetime,
                             store=SubscriptionStore.apple, apple_transaction_id=f"t{uuid.uuid4().hex[:8]}")
        monkeypatch.setattr(SubscriptionService, "_lifetime_due_today", staticmethod(
            lambda: (Subscription.id == revoked.id)))
        with patch("app.services.StorekitService.StorekitService.verify_transaction",
                   new=AsyncMock(side_effect=RevokedTransactionError())):
            summary = await SubscriptionService(session).reconcile_apple_lifetime()
        await session.commit()
        await session.refresh(revoked)
        assert summary["lifetime_revoked"] == 1 and revoked.status == SubscriptionStatus.expired

    async def test_apple_being_unreachable_changes_nothing(self, session, monkeypatch):
        from app.helper.ErrorHandler import BadRequestError
        user = await _user(session, subscription_exempt=False)
        kept = await _sub(session, user, SubscriptionStatus.active, None, plan=SubscriptionPlan.lifetime,
                          store=SubscriptionStore.apple, apple_transaction_id=f"t{uuid.uuid4().hex[:8]}")
        monkeypatch.setattr(SubscriptionService, "_lifetime_due_today", staticmethod(
            lambda: (Subscription.id == kept.id)))
        with patch("app.services.StorekitService.StorekitService.verify_transaction",
                   new=AsyncMock(side_effect=BadRequestError("Apple could not verify the transaction"))):
            await SubscriptionService(session).reconcile_apple_lifetime()
        await session.commit()
        await session.refresh(kept)
        assert kept.status == SubscriptionStatus.active
