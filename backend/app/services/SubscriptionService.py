import base64
import json
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.SubscriptionDbContext import SubscriptionDbContext
from app.controllers.UserDbContext import UserDbContext
from app.models.SubscriptionModel import (
    AppleNotification, GoogleNotification, Subscription, SubscriptionPlan, SubscriptionStatus, SubscriptionStore,
)
from app.models.SubscriptionBillingEventModel import BillingEventType
from app.models.UserModel import User
from app.services.GooglePlayService import PENDING, GooglePlayService, token_hash
from app.services.StorekitService import StorekitService
from app.helper import Plans
from app.helper.Config import settings
from app.helper.ErrorHandler import AppError, BadRequestError, NotFoundError
from app.helper.Logger import logger


class SubscriptionService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.subscription_db = SubscriptionDbContext(session)
        self.user_db = UserDbContext(session)
        # Work for after the caller has committed: Google purchases to acknowledge, and
        # Google subscriptions a lifetime purchase made redundant (to cancel at Google).
        self._to_acknowledge: list[tuple[Subscription, dict]] = []
        self._to_cancel: set[int] = set()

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
        if tx.get("inAppOwnershipType") == "FAMILY_SHARED":
            # Family Sharing is off for these products; a shared copy carries no account
            # token, so each family member could otherwise claim it on its own account.
            raise BadRequestError("Purchases shared through Family Sharing can't be used here")
        await self._check_account(user_id, tx.get("appAccountToken"), SubscriptionStore.apple)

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

        if plan == SubscriptionPlan.lifetime and status == SubscriptionStatus.active:
            await self._queue_superseded(user_id)

        # Bill each Apple transaction once. (is_new alone isn't enough: sending two
        # transactions of one purchase in turn would move the row back and forth.)
        if is_new and not await self.subscription_db.has_billing_event_for(transaction_id):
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
        if signed and sub.last_event_ms and signed < sub.last_event_ms:
            return "stale"
        outcome = await self._transition(sub, kind, subtype, tx, note.get("renewal") or {})
        if signed:
            sub.last_event_ms = signed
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

    # ── Store account binding ───────────────────────────────────────────────

    async def account_token(self, user_id: int) -> str:
        """The random id the app hands to Apple/Google with a purchase, so the purchase
        can only be claimed by this account. Made on first use."""
        user = await self.user_db.find_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found")
        if not user.store_account_token:
            user.store_account_token = secrets.token_hex(16)
            await self.session.flush()
        return user.store_account_token

    async def _account_owner(self, account_id: str | None) -> int | None:
        if not account_id:
            return None
        normal = account_id.replace("-", "").lower()[:64]     # Apple sends it as a UUID
        return (await self.session.execute(
            select(User.id).where(User.store_account_token == normal)
        )).scalar_one_or_none()

    async def _check_account(self, user_id: int, account_id: str | None, store: SubscriptionStore) -> None:
        """A purchase made under another account's id is refused. One with no id
        (promo codes, purchases from older app builds) is an unbound first claim."""
        owner = await self._account_owner(account_id)
        if owner is not None and owner != user_id:
            logger.warning("store_purchase_other_account", store=store.value, user_id=user_id)
            raise BadRequestError("Purchase belongs to a different account")

    # ── Google Play ─────────────────────────────────────────────────────────

    async def verify_google_purchase(self, user_id: int, purchase_token: str, product_id: str) -> Subscription:
        """Record a Google Play purchase after Google confirms it. The plan, state,
        expiry and account id all come from Google's answer. The purchase is
        acknowledged after the caller commits (``finish_pending``)."""
        if Plans.product(product_id) is None:
            raise BadRequestError("Unknown product")
        purchase = await GooglePlayService().fetch(purchase_token, product_id)
        # A downgrade bought with deferred replacement keeps the current product until
        # its renewal; Google names the new one as the deferred replacement.
        if purchase["productId"] != product_id and purchase.get("renewsTo") != product_id:
            raise BadRequestError("Purchase is for a different product")
        if purchase["status"] == PENDING:
            raise AppError(409, "The payment is still pending", code="PAYMENT_PENDING")
        if purchase["test"] and settings.ENV == "production":
            # License testers pay nothing: in production that would be free access.
            raise BadRequestError("Test purchases aren't accepted")
        await self._check_account(user_id, purchase["accountId"], SubscriptionStore.google)
        sub, _ = await self._record_google(user_id, purchase_token, purchase)
        return sub

    async def _record_google(self, user_id: int, purchase_token: str, purchase: dict) -> tuple[Subscription, bool]:
        """Create or update the row for one purchase token. An upgrade or resubscribe
        (``linkedPurchaseToken``) moves the earlier row to the new token, so one
        account keeps one row per purchase chain. Returns (row, created)."""
        product = Plans.product(purchase["productId"])
        if product is None:
            raise BadRequestError("Unknown product")
        h = token_hash(purchase_token)
        sub = await self.subscription_db.find_by_google_token_hash(h)
        if sub is None and purchase.get("linkedPurchaseToken"):
            sub = await self.subscription_db.find_by_google_token_hash(token_hash(purchase["linkedPurchaseToken"]))
            if sub is not None and sub.user_id == user_id:
                sub.google_purchase_token, sub.google_token_hash, sub.google_acknowledged = purchase_token, h, False
        if sub is not None and sub.user_id != user_id:
            raise BadRequestError("Purchase belongs to a different account")
        if sub is not None and await self._refunded_lifetime(sub):
            raise BadRequestError("This purchase was refunded")
        created = sub is None
        if created:
            sub = Subscription(
                user_id=user_id, store=SubscriptionStore.google, plan=product.plan,
                status=SubscriptionStatus.active, amount_paid=product.price, currency="USD",
                google_purchase_token=purchase_token, google_token_hash=h, google_acknowledged=False,
                product_id=product.product_id, portfolio_slots=product.slots,
            )
            try:
                async with self.session.begin_nested():
                    self.session.add(sub)
            except IntegrityError:
                # The app and the webhook recorded it at the same moment: use that row.
                sub = await self.subscription_db.find_by_google_token_hash(h)
                if sub is None or sub.user_id != user_id:
                    raise BadRequestError("Purchase belongs to a different account") from None
                created = False
        self._apply_google(sub, purchase)
        await self.session.flush()
        await self._bill_google_order(sub, purchase, first=created)
        if not sub.google_acknowledged and purchase["status"] != PENDING:
            self._to_acknowledge.append((sub, purchase))
        if sub.plan == SubscriptionPlan.lifetime and sub.status == SubscriptionStatus.active:
            await self._queue_superseded(user_id)
        return sub, created

    def _apply_google(self, sub: Subscription, purchase: dict) -> None:
        self._take_transaction(sub, purchase)
        if purchase["test"]:
            sub.amount_paid = Decimal("0")       # license testers stay out of revenue
        status = purchase["status"]
        now = datetime.now(timezone.utc)
        if status != PENDING:
            if status == SubscriptionStatus.active and sub.expires_at is not None:
                expires = sub.expires_at if sub.expires_at.tzinfo else sub.expires_at.replace(tzinfo=timezone.utc)
                if expires <= now:
                    status = SubscriptionStatus.expired
            sub.status = status
            if status == SubscriptionStatus.cancelled:
                sub.cancelled_at = sub.cancelled_at or now
            elif status in (SubscriptionStatus.active, SubscriptionStatus.grace_period):
                sub.cancelled_at = None
        sub.google_order_id = (purchase.get("transactionId") or sub.google_order_id or "")[:64] or None
        if purchase["acknowledged"]:
            sub.google_acknowledged = True
        target = purchase.get("renewsTo")
        sub.renews_to_product_id = target if target and target != sub.product_id and Plans.product(target) else None

    async def _bill_google_order(self, sub: Subscription, purchase: dict, first: bool) -> None:
        """One payment per Google order (each renewal is a new order)."""
        order = purchase.get("transactionId")
        if not order or await self.subscription_db.has_billing_event_for(
                order, SubscriptionStore.google, (BillingEventType.payment_success, BillingEventType.renewal)):
            return
        await self._google_event(sub, BillingEventType.payment_success if first else BillingEventType.renewal,
                                 order, None if not purchase["test"] else Decimal("0"))

    async def _google_event(self, sub: Subscription, kind: BillingEventType, order: str | None,
                            amount: Decimal | None = None) -> None:
        product = Plans.product(sub.product_id)
        await self.subscription_db.insert_billing_event(
            user_id=sub.user_id, subscription_id=sub.id, event_type=kind,
            amount=amount if amount is not None else (product.price if product else sub.amount_paid),
            currency="USD", store=SubscriptionStore.google, google_order_id=(order or None) and order[:64],
        )

    async def finish_pending(self) -> int:
        """Work that must follow the commit that stored the purchases: acknowledge the
        Google purchases recorded here (an unrecorded purchase is better refunded by
        Google than acknowledged), and cancel at Google the subscriptions a lifetime
        purchase replaced. Commit again afterwards. Failures are retried by the sync."""
        done = 0
        for sub, purchase in self._to_acknowledge:
            if sub.google_acknowledged:
                continue
            try:
                await GooglePlayService().acknowledge(purchase, sub.google_purchase_token)
            except AppError as exc:
                logger.warning("google_acknowledge_failed", subscription_id=sub.id, status=exc.status_code)
                continue
            sub.google_acknowledged = True
            done += 1
        self._to_acknowledge.clear()
        for sub_id in sorted(self._to_cancel):
            sub = await self.session.get(Subscription, sub_id)
            if sub is None or sub.status not in (SubscriptionStatus.active, SubscriptionStatus.grace_period):
                continue
            try:
                await self._cancel_google(sub)
            except AppError as exc:
                logger.warning("google_cancel_superseded_failed", subscription_id=sub.id, status=exc.status_code)
                continue
            done += 1
        self._to_cancel.clear()
        await self.session.flush()
        return done

    async def _queue_superseded(self, user_id: int) -> None:
        """A lifetime purchase makes the user's renewing Google subscriptions
        redundant: cancel them (after the commit) so they aren't charged again. App
        Store subscriptions can only be cancelled by the user, in Apple's settings."""
        rows = (await self.session.execute(
            select(Subscription.id).where(
                Subscription.user_id == user_id,
                Subscription.store == SubscriptionStore.google,
                Subscription.plan != SubscriptionPlan.lifetime,
                Subscription.status.in_([SubscriptionStatus.active, SubscriptionStatus.grace_period]),
            )
        )).scalars().all()
        self._to_cancel.update(rows)

    async def _cancel_google(self, sub: Subscription) -> None:
        """Cancel at Google (raises when Google can't be asked), then record it."""
        await GooglePlayService().cancel(sub.product_id, sub.google_purchase_token)
        sub.status, sub.cancelled_at = SubscriptionStatus.cancelled, datetime.now(timezone.utc)
        await self._google_event(sub, BillingEventType.cancellation, sub.google_order_id, Decimal("0"))

    async def cancel_google_for_closing_account(self, user_id: int) -> int:
        """Before an account is deleted: stop every renewing Google subscription at
        Google, so a deleted account is never charged. Raises (nothing changed) when
        Google can't be asked, so the deletion is tried again rather than half done."""
        rows = (await self.session.execute(
            select(Subscription).where(
                Subscription.user_id == user_id,
                Subscription.store == SubscriptionStore.google,
                Subscription.plan != SubscriptionPlan.lifetime,
                Subscription.status.in_([SubscriptionStatus.active, SubscriptionStatus.grace_period]),
            )
        )).scalars().all()
        for sub in rows:
            try:
                await self._cancel_google(sub)
            except BadRequestError:
                # Google refuses the token (revoked, refunded, gone): it can't renew, so it
                # mustn't block the deletion. Only an outage (503) does.
                logger.warning("google_cancel_refused_on_delete", subscription_id=sub.id)
                sub.status, sub.cancelled_at = SubscriptionStatus.cancelled, datetime.now(timezone.utc)
        await self.session.flush()
        return len(rows)

    # Real-time developer notifications (Pub/Sub push) ------------------------

    _SUB_TYPES = {1: "RECOVERED", 2: "RENEWED", 3: "CANCELED", 4: "PURCHASED", 5: "ON_HOLD",
                  6: "IN_GRACE_PERIOD", 7: "RESTARTED", 8: "PRICE_CHANGE_CONFIRMED", 9: "DEFERRED",
                  10: "PAUSED", 11: "PAUSE_SCHEDULE_CHANGED", 12: "REVOKED", 13: "EXPIRED",
                  19: "PRICE_CHANGE_UPDATED", 20: "PENDING_PURCHASE_CANCELED"}

    async def handle_google_notification(self, envelope: dict) -> str:
        """Apply one notification. Its contents only say *which* purchase changed:
        the state is always fetched from Google again. Google is asked before the
        replay guard is written, so when Google can't be reached (503) nothing is
        stored and Pub/Sub's redelivery is applied, not taken for a duplicate."""
        message = envelope.get("message") or {}
        message_id = str(message.get("messageId") or message.get("message_id") or "")[:128]
        if not message_id:
            raise BadRequestError("Notification has no message id")
        exists = (await self.session.execute(
            select(GoogleNotification.id).where(GoogleNotification.message_id == message_id)
        )).scalar_one_or_none()
        if exists is not None:
            return "duplicate"
        try:
            note = json.loads(base64.b64decode(message.get("data") or "", validate=True))
            assert isinstance(note, dict)
        except Exception:
            raise BadRequestError("Notification could not be read") from None

        event_ms = int(note.get("eventTimeMillis") or 0) or None
        token = product_id = order = None
        kind = "unknown"
        if note.get("packageName") != settings.GOOGLE_PLAY_PACKAGE_NAME:
            kind = "wrong_package"
        elif "testNotification" in note:
            kind = "TEST"
        elif note.get("subscriptionNotification"):
            n = note["subscriptionNotification"]
            kind = self._SUB_TYPES.get(n.get("notificationType"), f"SUB_{n.get('notificationType')}")
            token, product_id = n.get("purchaseToken"), n.get("subscriptionId")
        elif note.get("oneTimeProductNotification"):
            n = note["oneTimeProductNotification"]
            kind = {1: "ONE_TIME_PURCHASED", 2: "ONE_TIME_CANCELED"}.get(n.get("notificationType"), "ONE_TIME")
            token, product_id = n.get("purchaseToken"), n.get("sku")
        elif note.get("voidedPurchaseNotification"):
            n = note["voidedPurchaseNotification"]
            kind, token, order = "VOIDED", n.get("purchaseToken"), n.get("orderId")

        h = token_hash(token) if token else None
        row = await self.subscription_db.find_by_google_token_hash(h) if h else None
        if kind == "VOIDED" and row is not None:
            product_id = row.product_id
        outcome, purchase = None, None
        void_lifetime = kind == "VOIDED" and row is not None and row.plan == SubscriptionPlan.lifetime
        if void_lifetime:
            pass        # ended here whatever Google answers when asked again (see _void_lifetime)
        elif kind in ("wrong_package", "unknown"):
            outcome = kind
        elif kind == "TEST":
            outcome = "test"
        elif not token or not product_id:
            outcome = "unknown_subscription"
        elif Plans.product(product_id) is None:
            outcome = "unknown_product"
        else:
            try:
                purchase = await GooglePlayService().fetch(token, product_id)     # 503 propagates: retried
            except BadRequestError:
                outcome = "refused"      # Google doesn't know the token: retrying won't help

        record = GoogleNotification(message_id=message_id, notification_type=kind[:40], token_hash=h,
                                    event_time_ms=event_ms, outcome="received")
        try:
            async with self.session.begin_nested():
                self.session.add(record)
        except IntegrityError:
            return "duplicate"
        if outcome is None:
            # A refusal (e.g. a token tied to another account) is answered 200: anything
            # else makes Pub/Sub redeliver it for days. Its partial changes are undone.
            try:
                async with self.session.begin_nested():
                    if void_lifetime:
                        outcome = await self._void_lifetime(row, order)
                    else:
                        outcome = await self._apply_google_notification(kind, token, row, purchase, order, event_ms)
            except BadRequestError:
                self._to_acknowledge.clear()
                outcome = "refused"
        record.outcome = outcome[:30]
        await self.session.flush()
        logger.info("google_notification", type=kind, outcome=outcome)
        return outcome

    async def _refunded_lifetime(self, sub: Subscription) -> bool:
        """A lifetime purchase with a refund on record (a voided order) gives no access."""
        if sub.plan != SubscriptionPlan.lifetime:
            return False
        from app.models.SubscriptionBillingEventModel import SubscriptionBillingEvent
        return (await self.session.execute(
            select(SubscriptionBillingEvent.id).where(
                SubscriptionBillingEvent.subscription_id == sub.id,
                SubscriptionBillingEvent.event_type == BillingEventType.refund,
            ).limit(1)
        )).scalar_one_or_none() is not None

    async def _void_lifetime(self, sub: Subscription, order: str | None) -> str:
        """A refunded or charged-back lifetime purchase ends now. Google may still report
        the one-time purchase as bought, so its answer isn't waited for or trusted here."""
        sub.status = SubscriptionStatus.expired
        refund_order = order or sub.google_order_id
        if not refund_order or not await self.subscription_db.has_billing_event_for(
                refund_order, SubscriptionStore.google, (BillingEventType.refund,)):
            await self._google_event(sub, BillingEventType.refund, refund_order, None)
        await self.session.flush()
        logger.warning("google_lifetime_voided", subscription_id=sub.id, user_id=sub.user_id)
        return "revoked"

    async def _apply_google_notification(self, kind: str, token: str, row: Subscription | None, purchase: dict,
                                         order: str | None, event_ms: int | None) -> str:
        if row is None:
            if purchase["status"] == PENDING:
                return "pending"
            if purchase["status"] not in (SubscriptionStatus.active, SubscriptionStatus.grace_period):
                # Nothing to grant, and it may be the old token of an upgrade (its row moved
                # to the new token): recording it would add a second, outdated row.
                return "unknown_subscription"
            # Not verified by the app yet (killed after paying, or a pending payment
            # that has now completed): the account id tells us whose it is.
            owner = await self._account_owner(purchase["accountId"])
            if owner is None and purchase.get("linkedPurchaseToken"):
                linked = await self.subscription_db.find_by_google_token_hash(
                    token_hash(purchase["linkedPurchaseToken"]))
                owner = linked.user_id if linked is not None else None
            if owner is None:
                return "unknown_subscription"   # the app's verify call will record it
            sub, _ = await self._record_google(owner, token, purchase)
            if event_ms:
                sub.last_event_ms = event_ms
            return "created"
        if event_ms and row.last_event_ms and event_ms < row.last_event_ms:
            return "stale"
        before = row.status
        sub, _ = await self._record_google(row.user_id, token, purchase)
        if event_ms:
            sub.last_event_ms = event_ms
        after = sub.status
        if kind in ("VOIDED", "REVOKED"):
            refund_order = order or purchase.get("transactionId")
            if not refund_order or not await self.subscription_db.has_billing_event_for(
                    refund_order, SubscriptionStore.google, (BillingEventType.refund,)):
                await self._google_event(sub, BillingEventType.refund, refund_order,
                                         Decimal("0") if purchase["test"] else None)
            return "revoked"
        if before in (SubscriptionStatus.active, SubscriptionStatus.grace_period) and after == SubscriptionStatus.cancelled:
            await self._google_event(sub, BillingEventType.cancellation, purchase.get("transactionId"), Decimal("0"))
            return "auto_renew_off"
        if kind in ("ON_HOLD", "IN_GRACE_PERIOD") and before != after:
            await self._google_event(sub, BillingEventType.payment_failed, purchase.get("transactionId"), Decimal("0"))
        return after.value

    async def reconcile_google_due(self, within: timedelta = timedelta(days=1)) -> dict:
        """Ask Google about every Google subscription expiring within ``within`` (in
        case a notification was missed) and acknowledge any purchase still waiting."""
        cutoff = datetime.now(timezone.utc) + within
        rows = (await self.session.execute(
            select(Subscription).where(
                Subscription.store == SubscriptionStore.google,
                Subscription.google_purchase_token.is_not(None),
                ((Subscription.status.in_([SubscriptionStatus.active, SubscriptionStatus.grace_period,
                                           SubscriptionStatus.cancelled])
                  & Subscription.expires_at.is_not(None) & (Subscription.expires_at <= cutoff))
                 | (Subscription.google_acknowledged.is_(False)
                    & (Subscription.status != SubscriptionStatus.expired))
                 | self._lifetime_due_today()),
            )
        )).scalars().all()
        checked = changed = failed = 0
        for sub in rows:
            checked += 1
            try:
                purchase = await GooglePlayService().fetch(sub.google_purchase_token, sub.product_id)
            except AppError:
                failed += 1
                continue
            before = (sub.status, sub.expires_at, sub.product_id)
            if await self._refunded_lifetime(sub):
                continue
            self._apply_google(sub, purchase)
            await self.session.flush()
            await self._bill_google_order(sub, purchase, first=False)
            if not sub.google_acknowledged and purchase["status"] != PENDING:
                self._to_acknowledge.append((sub, purchase))
            changed += int(before != (sub.status, sub.expires_at, sub.product_id))
        # Lifetime owners whose Google subscription is still renewing (a cancel failed).
        lifetime_owners = (await self.session.execute(
            select(Subscription.user_id).where(
                Subscription.plan == SubscriptionPlan.lifetime,
                Subscription.status == SubscriptionStatus.active,
            ).distinct()
        )).scalars().all()
        for user_id in lifetime_owners:
            await self._queue_superseded(user_id)
        acknowledged = await self.finish_pending()
        return {"checked": checked, "changed": changed, "failed": failed, "acknowledged": acknowledged}

    # ── Cancel ──────────────────────────────────────────────────────────────

    async def cancel(self, user_id: int) -> Subscription:
        """Turn off renewal. A Google subscription is cancelled at Google (or it would
        keep billing); Apple has no server-side cancel, so that one is local only and the
        app sends the user to Apple's subscription settings."""
        sub = await self.subscription_db.find_cancellable(user_id)
        if sub is None:
            raise NotFoundError("No active subscription found")
        await self.cancel_at_store(sub)
        sub.status = SubscriptionStatus.cancelled
        sub.cancelled_at = datetime.now(timezone.utc)
        await self.session.flush()
        return sub

    async def cancel_at_store(self, sub: Subscription) -> None:
        if sub.store != SubscriptionStore.google:
            return
        if sub.plan == SubscriptionPlan.lifetime:
            raise BadRequestError("A lifetime purchase can't be cancelled")
        if sub.status in (SubscriptionStatus.active, SubscriptionStatus.grace_period):
            await GooglePlayService().cancel(sub.product_id, sub.google_purchase_token)

    # ── Nightly reconciliation (jobs/SubscriptionSync.py) ───────────────────

    @staticmethod
    def _lifetime_due_today():
        """Active lifetime rows whose turn it is: each is re-checked once a week (spread
        by id), so a refund notice that never arrived doesn't leave access forever."""
        weekday = datetime.now(timezone.utc).weekday()
        return ((Subscription.plan == SubscriptionPlan.lifetime)
                & (Subscription.status == SubscriptionStatus.active)
                & (Subscription.id % 7 == weekday))

    async def reconcile_apple_lifetime(self) -> dict:
        """Today's share of Apple lifetime purchases: one Apple refuses as refunded or
        revoked is ended. Apple being unreachable changes nothing."""
        rows = (await self.session.execute(
            select(Subscription).where(
                Subscription.store == SubscriptionStore.apple,
                Subscription.apple_transaction_id.is_not(None),
                self._lifetime_due_today(),
            )
        )).scalars().all()
        storekit = StorekitService()
        checked = revoked = 0
        for sub in rows:
            checked += 1
            from app.services.StorekitService import RevokedTransactionError
            try:
                await storekit.verify_transaction(sub.apple_transaction_id)
            except RevokedTransactionError:
                sub.status = SubscriptionStatus.expired
                revoked += 1
                logger.warning("apple_lifetime_revoked", subscription_id=sub.id, user_id=sub.user_id)
            except BadRequestError:
                pass                    # Apple unreachable or unsure: change nothing
        await self.session.flush()
        return {"lifetime_checked": checked, "lifetime_revoked": revoked}

    async def reconcile_due(self, within: timedelta = timedelta(days=1)) -> dict:
        """Ask Apple about every subscription that expires within `within` (or already
        should have), in case a notification was missed."""
        rows = (await self.session.execute(
            select(Subscription).where(
                Subscription.status.in_([SubscriptionStatus.active, SubscriptionStatus.grace_period,
                                         SubscriptionStatus.cancelled]),
                Subscription.store == SubscriptionStore.apple,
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
