"""Pricing (plan 3.3): the single plan on sale, the portfolio-slot machinery (kept for
limited tiers later, exercised here with test-only products), the downgrade "choose
which to keep" flow, and signed App Store Server Notifications."""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

from app.helper import Plans
from app.helper.ErrorHandler import AppError, BadRequestError
from app.models.PortfolioModel import UserPortfolio
from app.models.SubscriptionBillingEventModel import BillingEventType, SubscriptionBillingEvent
from app.models.SubscriptionModel import Subscription, SubscriptionPlan, SubscriptionStatus
from app.services.EntitlementService import EntitlementService
from app.services.SubscriptionService import SubscriptionService
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import (  # noqa: F401 - _fresh_broker is an autouse fixture
    _confirm, _connection, _fresh_broker, _membership, _portfolio, _preview, _user,
)

# Limited tiers are not on sale; these test-only products exercise the slot machinery.
STARTER = "com.twintrades.app.test.starter.monthly"
PLUS = "com.twintrades.app.test.plus.monthly"
UNLIMITED = "com.twintrades.app.monthly"
MS_DAY = 86_400_000
_TEST_PRODUCTS = {
    STARTER: Plans.Product(STARTER, "starter", SubscriptionPlan.monthly, Decimal("5.99"), 1),
    PLUS: Plans.Product(PLUS, "plus", SubscriptionPlan.monthly, Decimal("11.99"), 3),
}


@pytest.fixture(autouse=True)
def _limited_test_tiers(monkeypatch):
    from app.services import StorekitService
    for pid, prod in _TEST_PRODUCTS.items():
        monkeypatch.setitem(Plans.PRODUCTS, pid, prod)
        monkeypatch.setitem(StorekitService.PRODUCT_PLAN_MAP, pid, (prod.plan, prod.price))
        monkeypatch.setitem(Plans.TIER_NAMES, prod.tier, prod.tier.title())
        monkeypatch.setitem(Plans.TIER_SLOTS, prod.tier, prod.slots)


def _ms(days: float) -> int:
    return int((datetime.now(timezone.utc) + timedelta(days=days)).timestamp() * 1000)


async def _subscribed(session, product_id=STARTER, status=SubscriptionStatus.active, days=20, **kw):
    user = await _user(session, subscription_exempt=False, **kw)
    product = Plans.product(product_id)
    orig = f"orig-{uuid.uuid4().hex[:10]}"
    sub = Subscription(user_id=user.id, plan=product.plan, status=status, apple_transaction_id=f"tx-{uuid.uuid4().hex}",
                       apple_original_transaction_id=orig, amount_paid=product.price, currency="USD",
                       expires_at=datetime.now(timezone.utc) + timedelta(days=days), product_id=product_id,
                       portfolio_slots=product.slots)
    session.add(sub)
    await session.commit()
    return user, sub


# ── Catalogue ───────────────────────────────────────────────────────────────

def test_one_unlimited_plan_monthly_yearly_or_lifetime(monkeypatch):
    for pid in _TEST_PRODUCTS:
        monkeypatch.delitem(Plans.PRODUCTS, pid)
    on_sale = [(p["product_id"], p["plan"], p["price"], p["slots"]) for p in Plans.catalogue()]
    assert on_sale == [
        ("com.twintrades.app.monthly", "monthly", Decimal("8.99"), None),
        ("com.twintrades.app.annual", "annual", Decimal("89.99"), None),
        ("com.twintrades.app.lifetime", "lifetime", Decimal("270.00"), None),
    ]
    assert {p["tier_name"] for p in Plans.catalogue()} == {"Twin Trades"}


async def test_a_verified_purchase_records_the_signed_products_slots(session):
    user = await _user(session, subscription_exempt=False)
    tx = {"bundleId": "com.twintrades.app", "productId": PLUS, "expiresDate": _ms(30),
          "originalTransactionId": f"o-{uuid.uuid4().hex}", "transactionId": "t1"}
    with patch("app.services.StorekitService.StorekitService.verify_transaction", AsyncMock(return_value=tx)):
        # The app claims Unlimited; Apple signed Plus. Plus wins.
        sub = await SubscriptionService(session).verify_apple_transaction(user.id, f"t-{uuid.uuid4().hex}", UNLIMITED)
    assert sub.product_id == PLUS and sub.portfolio_slots == 3 and sub.plan == SubscriptionPlan.monthly


async def test_a_renewal_verified_by_the_app_updates_the_same_row(session):
    user, sub = await _subscribed(session, STARTER)
    tx = {"bundleId": "com.twintrades.app", "productId": PLUS, "expiresDate": _ms(60),
          "originalTransactionId": sub.apple_original_transaction_id}
    new_id = f"t-{uuid.uuid4().hex}"
    with patch("app.services.StorekitService.StorekitService.verify_transaction", AsyncMock(return_value=tx)):
        again = await SubscriptionService(session).verify_apple_transaction(user.id, new_id)
        await SubscriptionService(session).verify_apple_transaction(user.id, new_id)   # restore: no new charge
    assert again.id == sub.id and again.apple_transaction_id == new_id and again.portfolio_slots == 3
    events = (await session.execute(select(func.count()).select_from(SubscriptionBillingEvent).where(
        SubscriptionBillingEvent.subscription_id == sub.id))).scalar_one()
    assert events == 1


# ── Slots ───────────────────────────────────────────────────────────────────

async def test_joining_past_the_plan_is_refused_with_slot_limit(client, session):
    user, _ = await _subscribed(session, STARTER)
    first, second = await _portfolio(session, {"AAPL": 100}), await _portfolio(session, {"MSFT": 100})
    headers = await auth_headers(session, user)
    assert (await client.post("/portfolios/join", json={"portfolio_id": first.id}, headers=headers)).status_code in (200, 201)
    r = await client.post("/portfolios/join", json={"portfolio_id": second.id}, headers=headers)
    assert r.status_code == 403 and r.json()["code"] == "SLOT_LIMIT"


async def test_a_second_copy_of_a_followed_portfolio_uses_no_new_slot(session):
    user, _ = await _subscribed(session, STARTER)
    portfolio = await _portfolio(session, {"AAPL": 100})
    await _membership(session, user, portfolio, await _connection(session, user))
    await EntitlementService(session).assert_can_start(user, portfolio.id)    # no error
    with pytest.raises(AppError) as e:
        await EntitlementService(session).assert_can_start(user, (await _portfolio(session, {"X": 100})).id)
    assert e.value.code == "SLOT_LIMIT"


async def test_starting_with_money_is_refused_past_the_plan(client, session):
    user, _ = await _subscribed(session, STARTER, live_trading_enabled=True)
    await _membership(session, user, await _portfolio(session, {"AAPL": 100}), None)
    portfolio, conn = await _portfolio(session, {"MSFT": 100}), await _connection(session, user)
    headers = await auth_headers(session, user, step_up=True)
    r = await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                       brokerage_connection_id=conn.id, amount="500")
    assert r.status_code == 403 and r.json()["code"] == "SLOT_LIMIT"


async def test_two_previews_cannot_race_for_the_last_slot(client, session):
    user, _ = await _subscribed(session, STARTER, live_trading_enabled=True)
    conn = await _connection(session, user)
    headers = await auth_headers(session, user, step_up=True)
    a, b = await _portfolio(session, {"AAPL": 100}), await _portfolio(session, {"MSFT": 100})
    first = (await _preview(client, headers, kind="initial_buy", portfolio_id=a.id,
                            brokerage_connection_id=conn.id, amount="500")).json()
    second = (await _preview(client, headers, kind="initial_buy", portfolio_id=b.id,
                             brokerage_connection_id=conn.id, amount="500")).json()
    assert (await _confirm(client, headers, first["batch_token"])).status_code == 200
    late = await _confirm(client, headers, second["batch_token"])
    assert late.status_code == 403 and late.json()["code"] == "SLOT_LIMIT"


async def test_exempt_and_unlimited_users_have_no_limit(session):
    exempt = await _user(session, subscription_exempt=True)
    unlimited, _ = await _subscribed(session, UNLIMITED)
    for user in (exempt, unlimited):
        for _ in range(3):
            await _membership(session, user, await _portfolio(session, {"AAPL": 100}), None)
        await EntitlementService(session).assert_can_start(user, (await _portfolio(session, {"X": 100})).id)
        assert (await EntitlementService(session).summary(user))["slots"] is None


async def test_a_cancelled_plan_keeps_access_until_it_expires(session):
    user, sub = await _subscribed(session, STARTER, status=SubscriptionStatus.cancelled, days=3)
    assert (await EntitlementService(session).summary(user))["active"]
    sub.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await session.commit()
    assert not (await EntitlementService(session).summary(user))["active"]


# ── After a downgrade ───────────────────────────────────────────────────────

async def test_over_the_limit_the_user_chooses_what_to_keep(client, session):
    user, _ = await _subscribed(session, STARTER)
    portfolios = [await _portfolio(session, {"AAPL": 100}) for _ in range(3)]
    for p in portfolios:
        await _membership(session, user, p, None)
    headers = await auth_headers(session, user)

    body = (await client.get("/subscriptions/entitlement", headers=headers)).json()
    assert body["slots"] == 1 and body["used"] == 3 and body["over_limit"] == 2 and body["tier"] == "starter"
    with pytest.raises(AppError) as e:
        await EntitlementService(session).assert_within_limit(user)        # no adding money meanwhile
    assert e.value.code == "SLOT_LIMIT"

    too_many = await client.post("/subscriptions/keep", json={"portfolio_ids": [p.id for p in portfolios[:2]]},
                                 headers=headers)
    assert too_many.status_code == 400
    not_mine = await client.post("/subscriptions/keep", json={"portfolio_ids": [999_999]}, headers=headers)
    assert not_mine.status_code == 400

    kept = await client.post("/subscriptions/keep", json={"portfolio_ids": [portfolios[1].id]}, headers=headers)
    assert kept.status_code == 200
    assert {x["id"] for x in kept.json()["left"]} == {portfolios[0].id, portfolios[2].id}
    following = (await session.execute(select(UserPortfolio.portfolio_id).where(
        UserPortfolio.user_id == user.id, UserPortfolio.left_at.is_(None)))).scalars().all()
    assert following == [portfolios[1].id]
    assert (await client.get("/subscriptions/entitlement", headers=headers)).json()["over_limit"] == 0


async def test_plans_endpoint_lists_the_plan(client, session):
    user = await _user(session)
    body = (await client.get("/subscriptions/plans", headers=await auth_headers(session, user))).json()
    assert {p["product_id"] for p in body} >= {
        "com.twintrades.app.monthly", "com.twintrades.app.annual", "com.twintrades.app.lifetime",
    }


# ── App Store Server Notifications ──────────────────────────────────────────

def _note(sub, kind, subtype=None, product=None, expires_days=30, signed=None, renewal=None, uuid_=None):
    return {"uuid": uuid_ or str(uuid.uuid4()), "type": kind, "subtype": subtype,
            "signed_date": signed or _ms(0),
            "transaction": {"transactionId": f"t-{uuid.uuid4().hex}", "originalTransactionId":
                            sub.apple_original_transaction_id, "bundleId": "com.twintrades.app",
                            "productId": product or sub.product_id, "expiresDate": _ms(expires_days)},
            "renewal": renewal}


async def _post(client, note):
    with patch("app.services.StorekitService.StorekitService.verify_notification", AsyncMock(return_value=note)):
        return await client.post("/webhooks/apple", json={"signedPayload": "x.y.z"})


async def test_an_unverifiable_notification_is_rejected(client):
    r = await client.post("/webhooks/apple", json={"signedPayload": "not.a.jws"})
    assert r.status_code == 400


async def test_a_renewal_into_a_downgrade_changes_the_slots_once(client, session):
    user, sub = await _subscribed(session, PLUS)
    scheduled = await _post(client, _note(sub, "DID_CHANGE_RENEWAL_PREF", "DOWNGRADE",
                                          renewal={"autoRenewProductId": STARTER, "autoRenewStatus": 1}))
    assert scheduled.json()["outcome"] == "downgrade_scheduled"
    await session.refresh(sub)
    assert sub.portfolio_slots == 3 and sub.renews_to_product_id == STARTER
    assert (await EntitlementService(session).summary(user))["renews_to_tier"] == "starter"

    renewal = _note(sub, "DID_RENEW", product=STARTER, expires_days=60,
                    renewal={"autoRenewProductId": STARTER, "autoRenewStatus": 1})
    assert (await _post(client, renewal)).json()["outcome"] == "active"
    assert (await _post(client, renewal)).json()["outcome"] == "duplicate"
    await session.refresh(sub)
    assert sub.product_id == STARTER and sub.portfolio_slots == 1 and sub.renews_to_product_id is None
    assert sub.amount_paid == Plans.product(STARTER).price
    renewals = (await session.execute(select(func.count()).select_from(SubscriptionBillingEvent).where(
        SubscriptionBillingEvent.subscription_id == sub.id,
        SubscriptionBillingEvent.event_type == BillingEventType.renewal))).scalar_one()
    assert renewals == 1


async def test_an_older_notification_never_undoes_a_newer_one(client, session):
    _, sub = await _subscribed(session, STARTER)
    assert (await _post(client, _note(sub, "EXPIRED", signed=_ms(0)))).json()["outcome"] == "expired"
    late = await _post(client, _note(sub, "DID_RENEW", signed=_ms(0) - MS_DAY))
    assert late.json()["outcome"] == "stale"
    await session.refresh(sub)
    assert sub.status == SubscriptionStatus.expired


async def test_turning_off_auto_renew_keeps_access_and_a_refund_ends_it(client, session):
    user, sub = await _subscribed(session, STARTER)
    assert (await _post(client, _note(sub, "DID_CHANGE_RENEWAL_STATUS", "AUTO_RENEW_DISABLED"))).json()["outcome"] \
        == "auto_renew_off"
    await session.refresh(sub)
    assert sub.status == SubscriptionStatus.cancelled and (await EntitlementService(session).summary(user))["active"]
    assert (await _post(client, _note(sub, "REFUND"))).json()["outcome"] == "revoked"
    await session.refresh(sub)
    assert sub.status == SubscriptionStatus.expired and not (await EntitlementService(session).summary(user))["active"]


async def test_billing_trouble_uses_apples_grace_period(client, session):
    _, sub = await _subscribed(session, STARTER)
    await _post(client, _note(sub, "DID_FAIL_TO_RENEW", "GRACE_PERIOD"))
    await session.refresh(sub)
    assert sub.status == SubscriptionStatus.grace_period
    await _post(client, _note(sub, "GRACE_PERIOD_EXPIRED"))
    await session.refresh(sub)
    assert sub.status == SubscriptionStatus.expired


async def test_notifications_for_unknown_or_other_apps_change_nothing(client, session):
    _, sub = await _subscribed(session, STARTER)
    other = _note(sub, "REFUND")
    other["transaction"]["bundleId"] = "com.someone.else"
    assert (await _post(client, other)).json()["outcome"] == "wrong_bundle"
    stranger = _note(sub, "REFUND")
    stranger["transaction"]["originalTransactionId"] = "never-seen"
    assert (await _post(client, stranger)).json()["outcome"] == "unknown_subscription"
    await session.refresh(sub)
    assert sub.status == SubscriptionStatus.active


async def test_nightly_sync_asks_apple_about_subscriptions_due(session):
    _, due = await _subscribed(session, STARTER, days=0.5)
    _, later = await _subscribed(session, STARTER, days=20)
    asked = []

    async def status(original_id):
        asked.append(original_id)
        return {"status": "EXPIRED", "transaction": {"productId": STARTER}, "renewal": None}

    with patch("app.services.StorekitService.StorekitService.subscription_status", side_effect=status):
        result = await SubscriptionService(session).reconcile_due()
    assert due.apple_original_transaction_id in asked and later.apple_original_transaction_id not in asked
    assert result["changed"] >= 1
    await session.refresh(due)
    assert due.status == SubscriptionStatus.expired


async def test_sync_failures_are_counted_not_raised(session):
    _, due = await _subscribed(session, STARTER, days=0.2)
    with patch("app.services.StorekitService.StorekitService.subscription_status",
               AsyncMock(side_effect=BadRequestError("down"))):
        result = await SubscriptionService(session).reconcile_due()
    assert result["failed"] >= 1
    await session.refresh(due)
    assert due.status == SubscriptionStatus.active
