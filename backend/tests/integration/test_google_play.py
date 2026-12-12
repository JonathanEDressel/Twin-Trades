"""Google Play Billing next to Apple: verifying a purchase token, acknowledging it,
account binding, real-time developer notifications (Pub/Sub push), the daily sync,
cancelling at Google, the admin view and the public legal pages."""
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.helper.Config import settings
from app.integrations.GooglePlayClient import GooglePlayUnavailable
from app.helper.ErrorHandler import BadRequestError
from app.models.SubscriptionBillingEventModel import BillingEventType, SubscriptionBillingEvent
from app.models.SubscriptionModel import (
    GoogleNotification, Subscription, SubscriptionStatus, SubscriptionStore,
)
from app.services import GooglePlayService as gps
from app.services.SubscriptionService import SubscriptionService
from tests.helpers import auth_headers, delete_me
from tests.integration.test_trade_safety import _user

MONTHLY = "com.twintrades.app.monthly"
ANNUAL = "com.twintrades.app.annual"
LIFETIME = "com.twintrades.app.lifetime"
PUBSUB_SA = "pubsub-push@twintrades.iam.gserviceaccount.com"


def _rfc(days: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat().replace("+00:00", "Z")


class FakePlay:
    """Stands in for GooglePlayClient: purchases by token, calls recorded."""

    def __init__(self):
        self.subs: dict[str, dict] = {}
        self.products: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.down = False

    def _check(self, token):
        if self.down:
            raise GooglePlayUnavailable()
        if token not in self.subs and token not in self.products:
            raise BadRequestError("Google Play could not verify the purchase")

    async def get_subscription(self, token):
        self._check(token)
        self.calls.append(("get_subscription", token))
        return self.subs[token]

    async def get_product(self, product_id, token):
        self._check(token)
        self.calls.append(("get_product", token))
        return self.products[token]

    async def acknowledge_subscription(self, product_id, token):
        self._check(token)
        self.calls.append(("ack_sub", token))
        self.subs[token]["acknowledgementState"] = "ACKNOWLEDGEMENT_STATE_ACKNOWLEDGED"

    async def acknowledge_product(self, product_id, token):
        self._check(token)
        self.calls.append(("ack_product", token))
        self.products[token]["acknowledgementState"] = 1

    async def cancel_subscription(self, product_id, token):
        self._check(token)
        self.calls.append(("cancel", token))
        self.subs[token]["subscriptionState"] = "SUBSCRIPTION_STATE_CANCELED"

    # builders
    def subscription(self, token=None, product=MONTHLY, state="SUBSCRIPTION_STATE_ACTIVE", days=30,
                     order=None, account=None, linked=None, test=False, acknowledged=False):
        token = token or f"tok-{uuid.uuid4().hex}"
        raw = {
            "subscriptionState": state,
            "latestOrderId": order or f"GPA.{uuid.uuid4().hex[:12]}",
            "acknowledgementState": ("ACKNOWLEDGEMENT_STATE_ACKNOWLEDGED" if acknowledged
                                     else "ACKNOWLEDGEMENT_STATE_PENDING"),
            "lineItems": [{"productId": product, "expiryTime": _rfc(days),
                           "autoRenewingPlan": {"autoRenewEnabled": state == "SUBSCRIPTION_STATE_ACTIVE"}}],
        }
        if account:
            raw["externalAccountIdentifiers"] = {"obfuscatedExternalAccountId": account}
        if linked:
            raw["linkedPurchaseToken"] = linked
        if test:
            raw["testPurchase"] = {}
        self.subs[token] = raw
        return token

    def lifetime(self, token=None, state=0, account=None, test=False):
        token = token or f"tok-{uuid.uuid4().hex}"
        raw = {"productId": LIFETIME, "purchaseState": state, "orderId": f"GPA.{uuid.uuid4().hex[:12]}",
               "acknowledgementState": 0}
        if account:
            raw["obfuscatedExternalAccountId"] = account
        if test:
            raw["purchaseType"] = 0
        self.products[token] = raw
        return token


@pytest.fixture
def play(monkeypatch):
    fake = FakePlay()
    monkeypatch.setattr(gps, "GooglePlayClient", lambda: fake)
    monkeypatch.setattr(settings, "GOOGLE_PUBSUB_AUDIENCE", "https://api.test/webhooks/google")
    monkeypatch.setattr(settings, "GOOGLE_PUBSUB_SERVICE_ACCOUNT", PUBSUB_SA)

    def _oidc(token):
        if token != "good-oidc":
            raise ValueError("bad signature")
        return {"email": PUBSUB_SA, "email_verified": True, "aud": settings.GOOGLE_PUBSUB_AUDIENCE}
    monkeypatch.setattr(gps, "_verify_oidc", _oidc)
    return fake


async def _payer(session):
    return await _user(session, subscription_exempt=False)


async def _account_id(client, headers) -> str:
    resp = await client.get("/subscriptions/account-token", headers=headers)
    assert resp.status_code == 200
    return resp.json()["google_account_id"]


async def _verify(client, headers, token, product=MONTHLY):
    return await client.post("/subscriptions/verify-google", headers=headers,
                              json={"purchase_token": token, "product_id": product})


def _push(note: dict, message_id=None) -> dict:
    note = {"version": "1.0", "packageName": settings.GOOGLE_PLAY_PACKAGE_NAME,
            "eventTimeMillis": str(int(datetime.now(timezone.utc).timestamp() * 1000)), **note}
    return {"message": {"data": base64.b64encode(json.dumps(note).encode()).decode(),
                        "messageId": message_id or uuid.uuid4().hex},
            "subscription": "projects/x/subscriptions/play"}


def _sub_note(token, kind, product=MONTHLY):
    return {"subscriptionNotification": {"version": "1.0", "notificationType": kind,
                                         "purchaseToken": token, "subscriptionId": product}}


async def _hook(client, body, auth="Bearer good-oidc"):
    headers = {"Authorization": auth} if auth else {}
    return await client.post("/webhooks/google", json=body, headers=headers)


async def _row(session, token) -> Subscription | None:
    return (await session.execute(
        select(Subscription).where(Subscription.google_token_hash == gps.token_hash(token))
        .execution_options(populate_existing=True))).scalar_one_or_none()


async def _events(session, sub_id, kind=None) -> list[SubscriptionBillingEvent]:
    q = select(SubscriptionBillingEvent).where(SubscriptionBillingEvent.subscription_id == sub_id)
    if kind:
        q = q.where(SubscriptionBillingEvent.event_type == kind)
    return list((await session.execute(q)).scalars())


# ── Verify ──────────────────────────────────────────────────────────────────

async def test_verify_records_a_google_row_bills_once_and_acknowledges(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    token = play.subscription(account=await _account_id(client, headers))

    resp = await _verify(client, headers, token)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["store"] == "google" and body["plan"] == "monthly" and body["status"] == "active"
    assert body["apple_transaction_id"] is None

    row = await _row(session, token)
    assert row.user_id == user.id and row.google_acknowledged and row.product_id == MONTHLY
    assert ("ack_sub", token) in play.calls
    assert len(await _events(session, row.id, BillingEventType.payment_success)) == 1

    # Sending it again (restore) changes nothing and bills nothing.
    again = await _verify(client, headers, token)
    assert again.status_code == 200 and again.json()["id"] == row.id
    assert len(await _events(session, row.id)) == 1
    assert play.calls.count(("ack_sub", token)) == 1

    status = (await client.get("/subscriptions/status", headers=headers)).json()
    assert status["store"] == "google" and status["status"] == "active"
    entitlement = (await client.get("/subscriptions/entitlement", headers=headers)).json()
    assert entitlement["active"] is True


async def test_a_purchase_under_another_accounts_id_is_refused(client, session, play):
    owner, other = await _payer(session), await _payer(session)
    owner_id = await _account_id(client, await auth_headers(session, owner))
    token = play.subscription(account=owner_id)
    resp = await _verify(client, await auth_headers(session, other), token)
    assert resp.status_code == 400
    assert await _row(session, token) is None


async def test_one_token_belongs_to_one_account(client, session, play):
    first, second = await _payer(session), await _payer(session)
    token = play.subscription()       # no account id: promo code or older build, a first claim
    assert (await _verify(client, await auth_headers(session, first), token)).status_code == 200
    resp = await _verify(client, await auth_headers(session, second), token)
    assert resp.status_code == 400
    assert (await _row(session, token)).user_id == first.id


async def test_the_product_comes_from_google_not_the_app(client, session, play):
    user = await _payer(session)
    token = play.subscription(product=MONTHLY)
    resp = await _verify(client, await auth_headers(session, user), token, product=ANNUAL)
    assert resp.status_code == 400


async def test_unknown_token_or_product_is_refused(client, session, play):
    headers = await auth_headers(session, await _payer(session))
    assert (await _verify(client, headers, "not-a-real-token")).status_code == 400
    token = play.subscription()
    assert (await _verify(client, headers, token, product="com.twintrades.app.gold")).status_code == 400


async def test_a_pending_payment_gives_no_access_yet(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    token = play.subscription(state="SUBSCRIPTION_STATE_PENDING")
    resp = await _verify(client, headers, token)
    assert resp.status_code == 409 and resp.json()["code"] == "PAYMENT_PENDING"
    assert await _row(session, token) is None
    assert not any(c[0].startswith("ack") for c in play.calls)


async def test_lifetime_is_a_one_time_product_acknowledged_never_consumed(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    token = play.lifetime()
    resp = await _verify(client, headers, token, product=LIFETIME)
    assert resp.status_code == 200, resp.text
    row = await _row(session, token)
    assert row.plan.value == "lifetime" and row.expires_at is None and row.google_acknowledged
    assert ("ack_product", token) in play.calls
    assert not any("consume" in c[0] for c in play.calls)
    # A lifetime purchase can't be cancelled.
    assert (await client.post("/subscriptions/cancel", headers=headers)).status_code == 400


async def test_license_testers_stay_out_of_revenue(client, session, play):
    user = await _payer(session)
    token = play.subscription(test=True)
    assert (await _verify(client, await auth_headers(session, user), token)).status_code == 200
    row = await _row(session, token)
    assert row.amount_paid == Decimal("0")
    assert [e.amount for e in await _events(session, row.id)] == [Decimal("0")]


async def test_an_upgrade_moves_the_row_to_the_new_token(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    old = play.subscription(product=MONTHLY)
    assert (await _verify(client, headers, old)).status_code == 200
    first = await _row(session, old)

    new = play.subscription(product=ANNUAL, linked=old, days=365)
    resp = await _verify(client, headers, new, product=ANNUAL)
    assert resp.status_code == 200 and resp.json()["id"] == first.id
    row = await _row(session, new)
    assert row.id == first.id and row.plan.value == "annual" and row.google_acknowledged
    assert await _row(session, old) is None
    assert (await session.execute(select(func.count(Subscription.id)).where(
        Subscription.user_id == user.id))).scalar_one() == 1


async def test_a_failed_acknowledge_keeps_the_purchase_and_is_retried_by_the_sync(client, session, play):
    user = await _payer(session)
    token = play.subscription()
    original = play.acknowledge_subscription

    async def broken(product_id, tok):
        raise GooglePlayUnavailable()
    play.acknowledge_subscription = broken
    assert (await _verify(client, await auth_headers(session, user), token)).status_code == 200
    assert (await _row(session, token)).google_acknowledged is False

    play.acknowledge_subscription = original
    summary = await SubscriptionService(session).reconcile_google_due()
    await session.commit()
    assert summary["acknowledged"] >= 1
    assert (await _row(session, token)).google_acknowledged is True


async def test_account_token_is_stable_and_random(client, session, play, monkeypatch):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    first = (await client.get("/subscriptions/account-token", headers=headers)).json()
    assert len(first["google_account_id"]) == 32
    assert uuid.UUID(first["apple_app_account_token"]).hex == first["google_account_id"]
    # Not derived from JWT_SECRET: rotating it doesn't change the id (or orphan purchases).
    monkeypatch.setattr(settings, "JWT_SECRET", "x" * 40 + "rotated")
    second = (await client.get("/subscriptions/account-token",
                               headers=await auth_headers(session, user))).json()
    assert second == first
    other = (await client.get("/subscriptions/account-token",
                              headers=await auth_headers(session, await _payer(session)))).json()
    assert other["google_account_id"] != first["google_account_id"]


async def test_apple_purchase_with_another_accounts_token_is_refused(client, session, play):
    from unittest.mock import AsyncMock, patch
    owner, other = await _payer(session), await _payer(session)
    apple_token = (await client.get("/subscriptions/account-token",
                                    headers=await auth_headers(session, owner))).json()["apple_app_account_token"]
    tx = {"bundleId": settings.APPLE_BUNDLE_ID, "productId": MONTHLY, "transactionId": "t-own-1",
          "originalTransactionId": f"o-{uuid.uuid4().hex}", "appAccountToken": apple_token,
          "expiresDate": int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp() * 1000)}
    with patch("app.services.StorekitService.StorekitService.verify_transaction", AsyncMock(return_value=tx)):
        refused = await client.post("/subscriptions/verify-apple", headers=await auth_headers(session, other),
                                    json={"transaction_id": "t-own-1"})
        assert refused.status_code == 400
        ok = await client.post("/subscriptions/verify-apple", headers=await auth_headers(session, owner),
                               json={"transaction_id": "t-own-1"})
        assert ok.status_code == 200 and ok.json()["store"] == "apple"


# ── Cancel ──────────────────────────────────────────────────────────────────

async def test_cancel_cancels_at_google(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    token = play.subscription()
    await _verify(client, headers, token)
    resp = await client.post("/subscriptions/cancel", headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "cancelled"
    assert ("cancel", token) in play.calls


async def test_admin_cancel_of_a_google_row_cancels_at_google(client, session, play):
    from app.services.AdminService import AdminService
    user, admin = await _payer(session), await _user(session)
    token = play.subscription()
    await _verify(client, await auth_headers(session, user), token)
    await AdminService(session).cancel_user_subscription(admin.id, user.id)
    await session.commit()
    assert ("cancel", token) in play.calls
    assert (await _row(session, token)).status == SubscriptionStatus.cancelled


# ── Real-time developer notifications ───────────────────────────────────────

async def test_webhook_refuses_missing_or_bad_tokens_and_fails_closed(client, session, play, monkeypatch):
    token = play.subscription()
    body = _push(_sub_note(token, 2))
    assert (await _hook(client, body, auth=None)).status_code == 401
    assert (await _hook(client, body, auth="Bearer forged")).status_code == 401
    monkeypatch.setattr(gps, "_verify_oidc", lambda t: {"email": "someone@else.com", "email_verified": True})
    assert (await _hook(client, body)).status_code == 401
    monkeypatch.setattr(settings, "GOOGLE_PUBSUB_AUDIENCE", "")
    assert (await _hook(client, body)).status_code == 401
    assert (await session.execute(select(func.count(GoogleNotification.id)))).scalar_one() == 0


async def test_renewal_bills_the_new_order_once_and_replays_are_ignored(client, session, play):
    user = await _payer(session)
    token = play.subscription(days=1)
    await _verify(client, await auth_headers(session, user), token)
    row = await _row(session, token)

    play.subscription(token=token, days=31, order="GPA.renewal-1", acknowledged=True)
    body = _push(_sub_note(token, 2))
    resp = await _hook(client, body)
    assert resp.status_code == 200 and resp.json()["outcome"] == "active"
    renewals = await _events(session, row.id, BillingEventType.renewal)
    assert len(renewals) == 1 and renewals[0].google_order_id == "GPA.renewal-1"
    row = await _row(session, token)
    assert row.expires_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc) + timedelta(days=29)

    replay = await _hook(client, body)
    assert replay.json()["outcome"] == "duplicate"
    # Another message about the same order doesn't bill it twice either.
    await _hook(client, _push(_sub_note(token, 1)))
    assert len(await _events(session, row.id, BillingEventType.renewal)) == 1


async def test_cancel_hold_grace_expire_and_revoke(client, session, play):
    user = await _payer(session)
    token = play.subscription()
    await _verify(client, await auth_headers(session, user), token)
    row = await _row(session, token)

    play.subs[token]["subscriptionState"] = "SUBSCRIPTION_STATE_CANCELED"
    assert (await _hook(client, _push(_sub_note(token, 3)))).json()["outcome"] == "auto_renew_off"
    assert (await _row(session, token)).status == SubscriptionStatus.cancelled
    assert len(await _events(session, row.id, BillingEventType.cancellation)) == 1

    play.subs[token]["subscriptionState"] = "SUBSCRIPTION_STATE_IN_GRACE_PERIOD"
    assert (await _hook(client, _push(_sub_note(token, 6)))).json()["outcome"] == "grace_period"
    assert len(await _events(session, row.id, BillingEventType.payment_failed)) == 1

    play.subs[token]["subscriptionState"] = "SUBSCRIPTION_STATE_ON_HOLD"
    assert (await _hook(client, _push(_sub_note(token, 5)))).json()["outcome"] == "expired"
    assert (await client.get("/subscriptions/entitlement",
                             headers=await auth_headers(session, user))).json()["active"] is False

    play.subs[token]["subscriptionState"] = "SUBSCRIPTION_STATE_ACTIVE"
    assert (await _hook(client, _push(_sub_note(token, 1)))).json()["outcome"] == "active"

    play.subs[token]["subscriptionState"] = "SUBSCRIPTION_STATE_EXPIRED"
    play.subs[token]["lineItems"][0]["expiryTime"] = _rfc(-1)
    assert (await _hook(client, _push(_sub_note(token, 12)))).json()["outcome"] == "revoked"
    assert (await _row(session, token)).status == SubscriptionStatus.expired
    assert len(await _events(session, row.id, BillingEventType.refund)) == 1


async def test_voided_purchase_refunds_once(client, session, play):
    user = await _payer(session)
    token = play.lifetime()
    await _verify(client, await auth_headers(session, user), token, product=LIFETIME)
    row = await _row(session, token)
    play.products[token]["purchaseState"] = 1
    order = play.products[token]["orderId"]
    void = {"voidedPurchaseNotification": {"purchaseToken": token, "orderId": order, "productType": 2}}
    assert (await _hook(client, _push(void))).json()["outcome"] == "revoked"
    assert (await _hook(client, _push(void))).json()["outcome"] == "revoked"
    assert (await _row(session, token)).status == SubscriptionStatus.expired
    refunds = await _events(session, row.id, BillingEventType.refund)
    assert len(refunds) == 1 and refunds[0].amount == Decimal("270.00")


async def test_google_outage_stores_nothing_and_the_redelivery_is_applied(client, session, play):
    user = await _payer(session)
    token = play.subscription(days=1)
    await _verify(client, await auth_headers(session, user), token)
    play.subscription(token=token, days=31, order="GPA.after-outage", acknowledged=True)
    body = _push(_sub_note(token, 2))

    play.down = True
    assert (await _hook(client, body)).status_code == 503
    assert (await session.execute(select(func.count(GoogleNotification.id)).where(
        GoogleNotification.message_id == body["message"]["messageId"]))).scalar_one() == 0

    play.down = False
    resp = await _hook(client, body)        # Pub/Sub redelivers the same message
    assert resp.status_code == 200 and resp.json()["outcome"] == "active"
    row = await _row(session, token)
    assert row.google_order_id == "GPA.after-outage"


async def test_an_unverified_purchase_is_recorded_from_its_account_id(client, session, play):
    """The app was killed after paying (or a pending payment completed later): the
    notification alone records and acknowledges it for the right account."""
    user = await _payer(session)
    account = await _account_id(client, await auth_headers(session, user))
    token = play.subscription(account=account)
    resp = await _hook(client, _push(_sub_note(token, 4)))
    assert resp.status_code == 200 and resp.json()["outcome"] == "created"
    row = await _row(session, token)
    assert row.user_id == user.id and row.google_acknowledged
    assert ("ack_sub", token) in play.calls

    # Without an account id nobody can be credited; the app's verify call will do it.
    stray = play.subscription()
    assert (await _hook(client, _push(_sub_note(stray, 4)))).json()["outcome"] == "unknown_subscription"
    assert await _row(session, stray) is None


async def test_a_stale_notification_is_ignored(client, session, play):
    user = await _payer(session)
    token = play.subscription()
    await _verify(client, await auth_headers(session, user), token)
    now = int(datetime.now(timezone.utc).timestamp() * 1000)
    newer = _push(_sub_note(token, 2))
    json_note = json.loads(base64.b64decode(newer["message"]["data"]))
    json_note["eventTimeMillis"] = str(now)
    newer["message"]["data"] = base64.b64encode(json.dumps(json_note).encode()).decode()
    await _hook(client, newer)
    older = _push(_sub_note(token, 3))
    old_note = json.loads(base64.b64decode(older["message"]["data"]))
    old_note["eventTimeMillis"] = str(now - 60_000)
    older["message"]["data"] = base64.b64encode(json.dumps(old_note).encode()).decode()
    play.subs[token]["subscriptionState"] = "SUBSCRIPTION_STATE_CANCELED"
    assert (await _hook(client, older)).json()["outcome"] == "stale"
    assert (await _row(session, token)).status == SubscriptionStatus.active


async def test_test_and_foreign_notifications_are_acknowledged_without_effect(client, session, play):
    assert (await _hook(client, _push({"testNotification": {"version": "1.0"}}))).json()["outcome"] == "test"
    foreign = _push(_sub_note(play.subscription(), 2))
    note = json.loads(base64.b64decode(foreign["message"]["data"]))
    note["packageName"] = "com.someone.else"
    foreign["message"]["data"] = base64.b64encode(json.dumps(note).encode()).decode()
    assert (await _hook(client, foreign)).json()["outcome"] == "wrong_package"


# ── Sync, admin, legal ──────────────────────────────────────────────────────

async def test_sync_refreshes_google_rows_about_to_expire(client, session, play):
    user = await _payer(session)
    token = play.subscription(days=0.5)
    await _verify(client, await auth_headers(session, user), token)
    play.subs[token]["subscriptionState"] = "SUBSCRIPTION_STATE_EXPIRED"
    play.subs[token]["lineItems"][0]["expiryTime"] = _rfc(-0.1)
    summary = await SubscriptionService(session).reconcile_google_due()
    await session.commit()
    assert summary["checked"] >= 1 and summary["changed"] >= 1
    assert (await _row(session, token)).status == SubscriptionStatus.expired


async def test_admin_subscriptions_show_the_store(client, session, play):
    from app.models.UserModel import UserRole
    admin = await _user(session, role=UserRole.admin)
    user = await _payer(session)
    token = play.subscription()
    await _verify(client, await auth_headers(session, user), token)
    await _hook(client, _push(_sub_note(token, 2)))
    data = (await client.get("/admin/subscriptions", headers=await auth_headers(session, admin))).json()
    mine = next(r for r in data["subscriptions"] if r["user"]["id"] == user.id)
    assert mine["store"] == "google"
    assert data["by_store"].get("google", 0) >= 1
    assert any(n["store"] == "google" for n in data["notices"])
    assert token not in json.dumps(data)


@pytest.mark.parametrize("path", ["/legal/privacy", "/legal/delete-account"])
async def test_legal_pages_are_public_html_with_strict_headers(client, path):
    resp = await client.get(path)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in resp.headers["content-security-policy"]
    assert "<script" not in resp.text.lower()
    assert settings.PRIVACY_CONTACT_EMAIL in resp.text


async def test_notices_about_an_upgrades_old_token_dont_add_a_row(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    account = await _account_id(client, headers)
    old = play.subscription(product=MONTHLY, account=account)
    await _verify(client, headers, old)
    new = play.subscription(product=ANNUAL, linked=old, days=365, account=account)
    await _verify(client, headers, new, product=ANNUAL)

    play.subs[old]["subscriptionState"] = "SUBSCRIPTION_STATE_CANCELED"
    resp = await _hook(client, _push(_sub_note(old, 3)))
    assert resp.status_code == 200 and resp.json()["outcome"] == "unknown_subscription"
    assert (await session.execute(select(func.count(Subscription.id)).where(
        Subscription.user_id == user.id))).scalar_one() == 1
    status = (await client.get("/subscriptions/status", headers=headers)).json()
    assert status["plan"] == "annual" and status["status"] == "active"


async def test_refusals_are_answered_200_so_pubsub_stops_retrying(client, session, play):
    gone = _push(_sub_note("token-google-forgot", 2))      # Google answers 404 for it
    resp = await _hook(client, gone)
    assert resp.status_code == 200 and resp.json()["outcome"] == "refused"

    # A token whose upgrade chain belongs to someone else is refused, not retried.
    owner, other = await _payer(session), await _payer(session)
    old = play.subscription()
    await _verify(client, await auth_headers(session, owner), old)
    other_id = await _account_id(client, await auth_headers(session, other))
    stolen = play.subscription(linked=old, account=other_id)
    resp = await _hook(client, _push(_sub_note(stolen, 4)))
    assert resp.status_code == 200 and resp.json()["outcome"] == "refused"
    assert await _row(session, stolen) is None
    assert (await _row(session, old)).user_id == owner.id


# ── Lifetime replaces a subscription; deleted accounts aren't charged ───────

async def test_buying_lifetime_cancels_a_renewing_google_subscription(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    account = await _account_id(client, headers)
    monthly = play.subscription(account=account)
    await _verify(client, headers, monthly)
    life = play.lifetime(account=account)
    resp = await _verify(client, headers, life, product=LIFETIME)
    assert resp.status_code == 200
    assert ("cancel", monthly) in play.calls
    assert (await _row(session, monthly)).status == SubscriptionStatus.cancelled
    status = (await client.get("/subscriptions/status", headers=headers)).json()
    assert status["plan"] == "lifetime"


async def test_a_failed_cancel_after_lifetime_is_retried_by_the_sync(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    monthly = play.subscription()
    await _verify(client, headers, monthly)
    life = play.lifetime()
    original = play.cancel_subscription

    async def broken(product_id, token):
        raise GooglePlayUnavailable()
    play.cancel_subscription = broken
    assert (await _verify(client, headers, life, product=LIFETIME)).status_code == 200
    assert (await _row(session, monthly)).status == SubscriptionStatus.active

    play.cancel_subscription = original
    await SubscriptionService(session).reconcile_google_due()
    await session.commit()
    assert ("cancel", monthly) in play.calls
    assert (await _row(session, monthly)).status == SubscriptionStatus.cancelled


async def test_deleting_the_account_cancels_google_subscriptions(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    token = play.subscription()
    await _verify(client, headers, token)
    assert (await delete_me(client, session, user, headers)).status_code == 200
    assert ("cancel", token) in play.calls
    assert (await _row(session, token)).status == SubscriptionStatus.cancelled


async def test_account_deletion_waits_when_google_cannot_be_asked(client, session, play):
    from app.models.UserModel import User
    user = await _payer(session)
    headers = await auth_headers(session, user)
    token = play.subscription()
    await _verify(client, headers, token)
    play.down = True
    assert (await delete_me(client, session, user, headers)).status_code == 503
    fresh = (await session.execute(select(User).where(User.id == user.id)
                                   .execution_options(populate_existing=True))).scalar_one()
    assert fresh.deleted_at is None and fresh.is_active


async def test_admin_delete_cancels_google_subscriptions(client, session, play):
    from app.services.AdminService import AdminService
    user = await _payer(session)
    admin = await _user(session)
    token = play.subscription()
    await _verify(client, await auth_headers(session, user), token)
    await AdminService(session).delete_user(admin.id, user.id)
    assert ("cancel", token) in play.calls
    assert (await _row(session, token)).status == SubscriptionStatus.cancelled


async def test_a_deferred_downgrade_keeps_the_plan_until_renewal(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    account = await _account_id(client, headers)
    annual = play.subscription(product=ANNUAL, days=200, account=account)
    await _verify(client, headers, annual, product=ANNUAL)
    # Google: a new token, still on the annual line item, switching to monthly at renewal.
    new = play.subscription(product=ANNUAL, days=200, account=account, linked=annual)
    play.subs[new]["lineItems"][0]["deferredItemReplacement"] = {"productId": MONTHLY}
    resp = await _verify(client, headers, new, product=MONTHLY)
    assert resp.status_code == 200, resp.text
    row = await _row(session, new)
    assert row.product_id == ANNUAL and row.renews_to_product_id == MONTHLY
    assert (await session.execute(select(func.count(Subscription.id)).where(
        Subscription.user_id == user.id))).scalar_one() == 1


async def test_a_token_google_refuses_doesnt_block_account_deletion(client, session, play):
    from app.models.UserModel import User
    user = await _payer(session)
    headers = await auth_headers(session, user)
    token = play.subscription()
    await _verify(client, headers, token)

    async def refused(product_id, tok):
        raise BadRequestError("Google Play could not verify the purchase")
    play.cancel_subscription = refused
    assert (await delete_me(client, session, user, headers)).status_code == 200
    fresh = (await session.execute(select(User).where(User.id == user.id)
                                   .execution_options(populate_existing=True))).scalar_one()
    assert fresh.deleted_at is not None
    assert (await _row(session, token)).status == SubscriptionStatus.cancelled


# ── Refunds, testers and the weekly lifetime check (security audit) ─────────

async def test_a_voided_lifetime_ends_even_if_google_still_reports_it_bought(client, session, play):
    user = await _payer(session)
    headers = await auth_headers(session, user)
    token = play.lifetime()
    assert (await _verify(client, headers, token, product=LIFETIME)).status_code == 200
    order = play.products[token]["orderId"]           # purchaseState stays 0 (bought)
    void = {"voidedPurchaseNotification": {"purchaseToken": token, "orderId": order, "productType": 2}}
    assert (await _hook(client, _push(void))).json()["outcome"] == "revoked"
    assert (await _row(session, token)).status == SubscriptionStatus.expired
    # Verifying it again can't bring it back.
    assert (await _verify(client, headers, token, product=LIFETIME)).status_code == 400
    assert (await _row(session, token)).status == SubscriptionStatus.expired
    # Nor can a later notice that re-reads Google's answer.
    again = {"oneTimeProductNotification": {"notificationType": 1, "purchaseToken": token, "sku": LIFETIME}}
    await _hook(client, _push(again))
    assert (await _row(session, token)).status == SubscriptionStatus.expired


async def test_a_voided_lifetime_ends_when_google_no_longer_knows_the_token(client, session, play):
    user = await _payer(session)
    token = play.lifetime()
    await _verify(client, await auth_headers(session, user), token, product=LIFETIME)
    del play.products[token]
    void = {"voidedPurchaseNotification": {"purchaseToken": token, "orderId": "GPA.gone", "productType": 2}}
    assert (await _hook(client, _push(void))).json()["outcome"] == "revoked"
    assert (await _row(session, token)).status == SubscriptionStatus.expired


async def test_tester_purchases_are_refused_in_production(client, session, play, monkeypatch):
    monkeypatch.setattr(settings, "ENV", "production")
    user = await _payer(session)
    token = play.subscription(test=True)
    resp = await _verify(client, await auth_headers(session, user), token)
    assert resp.status_code == 400
    assert await _row(session, token) is None


async def test_lifetime_rows_are_rechecked_weekly(client, session, play, monkeypatch):
    from app.models.SubscriptionModel import SubscriptionPlan
    user = await _payer(session)
    token = play.lifetime()
    await _verify(client, await auth_headers(session, user), token, product=LIFETIME)
    play.products[token]["purchaseState"] = 1            # Google cancelled it; the notice was missed
    # Make every active lifetime row due today (the real rule spreads them by id).
    monkeypatch.setattr(SubscriptionService, "_lifetime_due_today", staticmethod(
        lambda: (Subscription.plan == SubscriptionPlan.lifetime) & (Subscription.status == SubscriptionStatus.active)))
    await SubscriptionService(session).reconcile_google_due()
    await session.commit()
    assert (await _row(session, token)).status == SubscriptionStatus.expired
