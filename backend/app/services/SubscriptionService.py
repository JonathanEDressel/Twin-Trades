from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.SubscriptionDbContext import SubscriptionDbContext
from app.controllers.UserDbContext import UserDbContext
from app.models.SubscriptionModel import AppleNotification, Subscription, SubscriptionStatus, SubscriptionPlan
from app.models.SubscriptionBillingEventModel import BillingEventType
from app.services.StorekitService import StorekitService
from app.helper import Plans
from app.helper.Config import settings
from app.helper.ErrorHandler import BadRequestError
from app.helper.Logger import logger


class SubscriptionService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.subscription_db = SubscriptionDbContext(session)
        self.user_db = UserDbContext(session)

    async def is_active(self, user_id: int) -> bool:
        user = await self.user_db.find_by_id(user_id)
        if user and user.subscription_exempt:
            return True
        sub = await self.subscription_db.find_active_for_user(user_id)
        if sub is None:
            return False
        # Lifetime plans have expires_at = NULL (never expire).
        # For timed plans the cron keeps status current, but we double-check as a safety net.
        if sub.expires_at is not None:
            return sub.expires_at > datetime.now(timezone.utc)
        return True

    async def verify_apple_transaction(
        self, user_id: int, transaction_id: str, product_id: str | None = None
    ) -> Subscription:
        """Record a purchase after Apple confirms it.

        ``product_id`` from the app is never trusted: the plan and its portfolio slots
        come from the productId inside Apple's signed transaction, so a cheap purchase
        can't be presented as an expensive one.
        """
        storekit = StorekitService()
        tx = await storekit.verify_transaction(transaction_id)

        if tx.get("bundleId") != settings.APPLE_BUNDLE_ID:
            raise BadRequestError("Transaction does not belong to this application")

        signed_product = tx.get("productId")
        if product_id is not None and product_id != signed_product:
            logger.warning("apple_product_id_mismatch", user_id=user_id)
        plan, amount_paid = storekit.map_product_to_plan(signed_product)
        product = Plans.product(signed_product)

        # A transaction we have never recorded is a new charge (first purchase or renewal).
        is_new = await self.subscription_db.find_by_transaction_id(transaction_id) is None

        # One Apple purchase (and its renewals) belongs to one account only.
        original_id = tx.get("originalTransactionId")
        if original_id:
            owner = await self.subscription_db.find_owner_of_original_transaction(original_id)
            if owner is not None and owner != user_id:
                raise BadRequestError("Transaction belongs to a different account")
            # A renewal, upgrade or restore of a purchase we know updates that row.
            row = await self.subscription_db.find_by_original_transaction(original_id)
            if row is not None and is_new:
                row.apple_transaction_id = transaction_id
                await self.session.flush()

        expires_at: datetime | None = None
        expires_date_ms = tx.get("expiresDate")
        if expires_date_ms is not None and plan != SubscriptionPlan.lifetime:
            expires_at = datetime.fromtimestamp(expires_date_ms / 1000, tz=timezone.utc)
        status = SubscriptionStatus.active
        if expires_at is not None and expires_at <= datetime.now(timezone.utc):
            status = SubscriptionStatus.expired

        subscription = await self.subscription_db.upsert_by_transaction_id(
            user_id=user_id,
            transaction_id=transaction_id,
            plan=plan,
            status=status,
            amount_paid=amount_paid,
            currency="USD",
            expires_at=expires_at,
            apple_original_transaction_id=original_id,
            product_id=signed_product,
            portfolio_slots=product.slots if product else None,
        )

        if is_new:
            await self.subscription_db.insert_billing_event(
                user_id=user_id,
                subscription_id=subscription.id,
                event_type=BillingEventType.payment_success,
                amount=amount_paid,
                currency="USD",
                apple_transaction_id=transaction_id,
            )

        return subscription

    # ── App Store Server Notifications V2 ───────────────────────────────────

    async def handle_apple_notification(self, signed_payload: str) -> str:
        """Apply one signed notification. Nothing in it is trusted until Apple's signature
        verifies; a notification is applied once (by notificationUUID) and never over a
        newer one. Returns what happened, for the log."""
        note = await StorekitService().verify_notification(signed_payload)
        if not note.get("uuid"):
            raise BadRequestError("Notification could not be verified")
        tx = note.get("transaction") or {}
        record = AppleNotification(
            notification_uuid=str(note["uuid"])[:64], notification_type=str(note.get("type") or "")[:40],
            subtype=(str(note["subtype"])[:40] if note.get("subtype") else None),
            original_transaction_id=tx.get("originalTransactionId"), signed_date=note.get("signed_date"),
            outcome="received",
        )
        try:
            async with self.session.begin_nested():
                self.session.add(record)
        except IntegrityError:
            return "duplicate"
        record.outcome = await self._apply_notification(note)
        await self.session.flush()
        logger.info("apple_notification", type=record.notification_type, subtype=record.subtype,
                    outcome=record.outcome)
        return record.outcome

    async def _apply_notification(self, note: dict) -> str:
        kind, subtype = note.get("type"), note.get("subtype")
        if kind == "TEST":
            return "test"
        tx = note.get("transaction")
        if not tx or not tx.get("originalTransactionId"):
            return "ignored"
        if tx.get("bundleId") != settings.APPLE_BUNDLE_ID:
            return "wrong_bundle"
        sub = await self.subscription_db.find_by_original_transaction(tx["originalTransactionId"])
        if sub is None:
            return "unknown_subscription"    # the app's verify call will create it
        signed = note.get("signed_date")
        if signed and sub.apple_last_signed_at and signed < sub.apple_last_signed_at:
            return "stale"
        outcome = await self._transition(sub, kind, subtype, tx, note.get("renewal") or {})
        if signed:
            sub.apple_last_signed_at = signed
        return outcome

    async def _transition(self, sub: Subscription, kind: str, subtype: str | None, tx: dict, renewal: dict) -> str:
        now = datetime.now(timezone.utc)
        if kind in ("SUBSCRIBED", "DID_RENEW", "OFFER_REDEEMED", "RENEWAL_EXTENDED", "REFUND_REVERSED"):
            self._take_transaction(sub, tx)
            auto_renew_off = renewal.get("autoRenewStatus") == 0
            sub.status = SubscriptionStatus.cancelled if auto_renew_off else SubscriptionStatus.active
            sub.cancelled_at = (sub.cancelled_at or now) if auto_renew_off else None
            self._renews_to(sub, renewal)
            if kind == "DID_RENEW":
                await self._billing(sub, BillingEventType.renewal, tx)
            return "active"
        if kind == "DID_CHANGE_RENEWAL_PREF":
            if subtype == "UPGRADE":
                self._take_transaction(sub, tx)       # upgrades take effect at once
                sub.renews_to_product_id = None
                return "upgraded"
            self._renews_to(sub, renewal)              # downgrades wait for the next renewal
            return "downgrade_scheduled" if subtype == "DOWNGRADE" else "renewal_pref_changed"
        if kind == "DID_CHANGE_RENEWAL_STATUS":
            if subtype == "AUTO_RENEW_DISABLED" and sub.status in (SubscriptionStatus.active,
                                                                  SubscriptionStatus.grace_period):
                sub.status, sub.cancelled_at = SubscriptionStatus.cancelled, now
                await self._billing(sub, BillingEventType.cancellation, tx, Decimal("0"))
                return "auto_renew_off"
            if subtype == "AUTO_RENEW_ENABLED" and sub.status == SubscriptionStatus.cancelled:
                sub.status, sub.cancelled_at = SubscriptionStatus.active, None
                return "auto_renew_on"
            return "ignored"
        if kind == "DID_FAIL_TO_RENEW":
            sub.status = SubscriptionStatus.grace_period if subtype == "GRACE_PERIOD" else SubscriptionStatus.expired
            await self._billing(sub, BillingEventType.payment_failed, tx, Decimal("0"))
            return sub.status.value
        if kind in ("EXPIRED", "GRACE_PERIOD_EXPIRED"):
            sub.status = SubscriptionStatus.expired
            return "expired"
        if kind in ("REFUND", "REVOKE"):
            sub.status = SubscriptionStatus.expired
            if kind == "REFUND":
                await self._billing(sub, BillingEventType.refund, tx)
            return "revoked"
        return "ignored"

    # ── Nightly reconciliation (jobs/SubscriptionSync.py) ───────────────────

    async def reconcile_due(self, within: timedelta = timedelta(days=1)) -> dict:
        """Ask Apple about every subscription that expires within `within` (or already
        should have), in case a notification was missed."""
        rows = (await self.session.execute(
            select(Subscription).where(
                Subscription.status.in_([SubscriptionStatus.active, SubscriptionStatus.grace_period,
                                         SubscriptionStatus.cancelled]),
                Subscription.apple_original_transaction_id.is_not(None),
                Subscription.expires_at.is_not(None),
            )
        )).scalars().all()
        cutoff = datetime.now(timezone.utc) + within
        storekit = StorekitService()
        checked = changed = failed = 0
        for sub in rows:
            expires = sub.expires_at if sub.expires_at.tzinfo else sub.expires_at.replace(tzinfo=timezone.utc)
            if expires > cutoff:
                continue
            checked += 1
            try:
                info = await storekit.subscription_status(sub.apple_original_transaction_id)
            except BadRequestError:
                failed += 1
                continue
            if info is None:
                continue
            before = (sub.status, sub.expires_at, sub.product_id)
            self._apply_status(sub, info)
            changed += int(before != (sub.status, sub.expires_at, sub.product_id))
        await self.session.flush()
        return {"checked": checked, "changed": changed, "failed": failed}

    def _apply_status(self, sub: Subscription, info: dict) -> None:
        tx, renewal, status = info.get("transaction") or {}, info.get("renewal") or {}, info.get("status")
        if status in ("ACTIVE", "BILLING_GRACE_PERIOD"):
            self._take_transaction(sub, tx)
            self._renews_to(sub, renewal)
            if status == "BILLING_GRACE_PERIOD":
                sub.status = SubscriptionStatus.grace_period
            elif renewal.get("autoRenewStatus") == 0:
                sub.status = SubscriptionStatus.cancelled
            else:
                sub.status = SubscriptionStatus.active
        elif status in ("EXPIRED", "BILLING_RETRY", "REVOKED"):
            sub.status = SubscriptionStatus.expired

    # ── Helpers ─────────────────────────────────────────────────────────────

    @staticmethod
    def _take_transaction(sub: Subscription, tx: dict) -> None:
        product = Plans.product(tx.get("productId"))
        if product is not None:
            sub.plan, sub.product_id, sub.portfolio_slots = product.plan, product.product_id, product.slots
            sub.amount_paid = product.price     # revenue figures follow the current tier
        elif tx.get("productId"):
            logger.warning("apple_unknown_product", subscription_id=sub.id)
        expires = tx.get("expiresDate")
        if expires and sub.plan != SubscriptionPlan.lifetime:
            sub.expires_at = datetime.fromtimestamp(expires / 1000, tz=timezone.utc)

    @staticmethod
    def _renews_to(sub: Subscription, renewal: dict) -> None:
        target = renewal.get("autoRenewProductId")
        sub.renews_to_product_id = target if target and target != sub.product_id and Plans.product(target) else None

    async def _billing(self, sub: Subscription, kind: BillingEventType, tx: dict, amount: Decimal | None = None):
        product = Plans.product(tx.get("productId") or sub.product_id)
        await self.subscription_db.insert_billing_event(
            user_id=sub.user_id, subscription_id=sub.id, event_type=kind,
            amount=amount if amount is not None else (product.price if product else Decimal("0")),
            currency="USD", apple_transaction_id=tx.get("transactionId"),
        )
