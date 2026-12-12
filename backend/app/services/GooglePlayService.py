"""Google Play purchases, normalised to the shape SubscriptionService already uses for
Apple (productId, transactionId, expiresDate in ms), plus the Pub/Sub push check.

Nothing the app sends is trusted: the product, state, expiry and account id all come
from Google's answer to the Play Developer API.
"""
import asyncio
import hashlib
from datetime import datetime

from app.helper import Plans
from app.helper.Config import settings
from app.helper.ErrorHandler import UnauthorizedError
from app.helper.Logger import logger
from app.integrations.GooglePlayClient import GooglePlayClient
from app.models.SubscriptionModel import SubscriptionPlan, SubscriptionStatus

PENDING = "pending"     # paid with a slow method (cash, bank): not entitled until it completes

_SUBSCRIPTION_STATES = {
    "SUBSCRIPTION_STATE_ACTIVE": SubscriptionStatus.active,
    "SUBSCRIPTION_STATE_CANCELED": SubscriptionStatus.cancelled,        # access until expiry
    "SUBSCRIPTION_STATE_IN_GRACE_PERIOD": SubscriptionStatus.grace_period,
    "SUBSCRIPTION_STATE_ON_HOLD": SubscriptionStatus.expired,
    "SUBSCRIPTION_STATE_PAUSED": SubscriptionStatus.expired,
    "SUBSCRIPTION_STATE_EXPIRED": SubscriptionStatus.expired,
    "SUBSCRIPTION_STATE_PENDING_PURCHASE_CANCELED": SubscriptionStatus.expired,
    "SUBSCRIPTION_STATE_PENDING": PENDING,
}


def token_hash(purchase_token: str) -> str:
    return hashlib.sha256(purchase_token.encode()).hexdigest()


def _ms(rfc3339: str | None) -> int | None:
    if not rfc3339:
        return None
    return int(datetime.fromisoformat(rfc3339.replace("Z", "+00:00")).timestamp() * 1000)


def normalise_subscription(raw: dict, product_id: str | None = None) -> dict:
    """subscriptionsv2 → our purchase dict. One line item per purchase for us; the one
    matching ``product_id`` (or the first) is used."""
    items = raw.get("lineItems") or []
    item = next((i for i in items if i.get("productId") == product_id), items[0] if items else {})
    auto = item.get("autoRenewingPlan") or {}
    deferred = (item.get("deferredItemReplacement") or {}).get("productId")
    return {
        "kind": "subscription",
        "productId": item.get("productId"),
        "transactionId": item.get("latestSuccessfulOrderId") or raw.get("latestOrderId"),
        "expiresDate": _ms(item.get("expiryTime")),
        "status": _SUBSCRIPTION_STATES.get(raw.get("subscriptionState"), SubscriptionStatus.expired),
        "autoRenew": auto.get("autoRenewEnabled"),
        "renewsTo": deferred,
        "linkedPurchaseToken": raw.get("linkedPurchaseToken"),
        "accountId": (raw.get("externalAccountIdentifiers") or {}).get("obfuscatedExternalAccountId"),
        "acknowledged": raw.get("acknowledgementState") == "ACKNOWLEDGEMENT_STATE_ACKNOWLEDGED",
        "test": "testPurchase" in raw,
    }


def normalise_product(raw: dict, product_id: str) -> dict:
    """products.get (a one-time purchase: lifetime) → our purchase dict."""
    state = raw.get("purchaseState")
    status = {0: SubscriptionStatus.active, 1: SubscriptionStatus.expired, 2: PENDING}.get(
        state, SubscriptionStatus.expired)
    return {
        "kind": "product",
        "productId": raw.get("productId") or product_id,
        "transactionId": raw.get("orderId"),
        "expiresDate": None,
        "status": status,
        "autoRenew": None,
        "renewsTo": None,
        "linkedPurchaseToken": None,
        "accountId": raw.get("obfuscatedExternalAccountId"),
        "acknowledged": raw.get("acknowledgementState") == 1,
        "test": raw.get("purchaseType") == 0,     # license tester
    }


class GooglePlayService:

    def __init__(self, client: GooglePlayClient | None = None):
        self.client = client or GooglePlayClient()

    async def fetch(self, purchase_token: str, product_id: str) -> dict:
        """Ask Google about one purchase of ``product_id``: the lifetime product is a
        one-time purchase, everything else a subscription."""
        product = Plans.product(product_id)
        if product is not None and product.plan == SubscriptionPlan.lifetime:
            return normalise_product(await self.client.get_product(product_id, purchase_token), product_id)
        return normalise_subscription(await self.client.get_subscription(purchase_token), product_id)

    async def acknowledge(self, purchase: dict, purchase_token: str) -> None:
        """Google refunds a purchase nobody acknowledged within 3 days. A one-time
        product is acknowledged, never consumed (lifetime is bought once)."""
        if purchase["kind"] == "product":
            await self.client.acknowledge_product(purchase["productId"], purchase_token)
        else:
            await self.client.acknowledge_subscription(purchase["productId"], purchase_token)

    async def cancel(self, product_id: str, purchase_token: str) -> None:
        await self.client.cancel_subscription(product_id, purchase_token)


def _verify_oidc(token: str) -> dict:
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token
    return id_token.verify_oauth2_token(token, Request(), audience=settings.GOOGLE_PUBSUB_AUDIENCE)


async def verify_pubsub_push(authorization: str | None) -> None:
    """Pub/Sub push requests carry an OIDC token signed by Google for the push
    subscription's service account. Fails closed when not configured."""
    if not (settings.GOOGLE_PUBSUB_AUDIENCE and settings.GOOGLE_PUBSUB_SERVICE_ACCOUNT):
        logger.warning("google_webhook_refused", reason="not_configured")
        raise UnauthorizedError("Not configured")
    if not authorization or not authorization.startswith("Bearer "):
        logger.warning("google_webhook_refused", reason="no_token")
        raise UnauthorizedError("Missing token")
    try:
        claims = await asyncio.to_thread(_verify_oidc, authorization[7:].strip())
    except Exception as exc:
        logger.warning("google_webhook_refused", reason="bad_token", error_type=type(exc).__name__)
        raise UnauthorizedError("Invalid token") from None
    if claims.get("email") != settings.GOOGLE_PUBSUB_SERVICE_ACCOUNT or not claims.get("email_verified"):
        logger.warning("google_webhook_refused", reason="wrong_sender")
        raise UnauthorizedError("Invalid token")
