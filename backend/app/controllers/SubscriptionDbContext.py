from datetime import datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc, update
from app.models.SubscriptionModel import Subscription, SubscriptionStatus, SubscriptionPlan, SubscriptionStore
from app.models.SubscriptionBillingEventModel import SubscriptionBillingEvent, BillingEventType
from app.helper.ErrorHandler import BadRequestError, NotFoundError


# How long past expires_at a row still marked active / in grace gives access when no
# notification arrived: a little slack for clocks and Apple's billing retry, and the
# longest store grace period (Apple 28 days, Google 30) for rows already in grace.
ACTIVE_EXPIRY_SLACK = timedelta(days=3)
GRACE_EXPIRY_SLACK = timedelta(days=30)


class SubscriptionDbContext:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_active_for_user(self, user_id: int) -> Subscription | None:
        """The subscription that gives access now: active, in Apple's grace period, or
        cancelled (auto-renew off) but not yet past expires_at."""
        result = await self.session.execute(
            select(Subscription)
            .where(
                Subscription.user_id == user_id,
                Subscription.status.in_([SubscriptionStatus.active, SubscriptionStatus.grace_period,
                                         SubscriptionStatus.cancelled]),
            )
            .order_by(desc(Subscription.created_at), desc(Subscription.id))
        )
        now = datetime.now(timezone.utc)
        for sub in result.scalars():
            expires = sub.expires_at
            if expires is not None and expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires is None:
                if sub.status != SubscriptionStatus.cancelled:
                    return sub          # lifetime
                continue
            # A missed notification must not mean access forever: past its date (plus
            # slack) a row no longer counts, whatever status it was left in.
            slack = {SubscriptionStatus.active: ACTIVE_EXPIRY_SLACK,
                     SubscriptionStatus.grace_period: GRACE_EXPIRY_SLACK}.get(sub.status, timedelta(0))
            if expires + slack > now:
                return sub
        return None

    async def find_by_transaction_id(self, transaction_id: str) -> Subscription | None:
        result = await self.session.execute(
            select(Subscription).where(Subscription.apple_transaction_id == transaction_id)
        )
        return result.scalar_one_or_none()

    async def find_by_original_transaction(self, original_transaction_id: str) -> Subscription | None:
        """The newest row for one Apple purchase (renewals and plan changes update it)."""
        result = await self.session.execute(
            select(Subscription)
            .where(Subscription.apple_original_transaction_id == original_transaction_id)
            .order_by(desc(Subscription.created_at), desc(Subscription.id))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def find_owner_of_original_transaction(self, original_transaction_id: str) -> int | None:
        result = await self.session.execute(
            select(Subscription.user_id)
            .where(Subscription.apple_original_transaction_id == original_transaction_id)
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def find_by_google_token_hash(self, token_hash: str) -> Subscription | None:
        """The row for one Google Play purchase token (its SHA-256)."""
        result = await self.session.execute(
            select(Subscription).where(Subscription.google_token_hash == token_hash)
        )
        return result.scalar_one_or_none()

    async def upsert_by_transaction_id(self, user_id: int, transaction_id: str, **kwargs) -> Subscription:
        """Idempotent — insert or update the subscription row for this Apple transaction ID."""
        result = await self.session.execute(
            select(Subscription).where(Subscription.apple_transaction_id == transaction_id)
        )
        existing = result.scalar_one_or_none()
        if existing is not None:
            if existing.user_id != user_id:
                raise BadRequestError("Transaction belongs to a different account")
            for key, value in kwargs.items():
                setattr(existing, key, value)
            await self.session.flush()
            return existing
        new_sub = Subscription(user_id=user_id, apple_transaction_id=transaction_id, **kwargs)
        self.session.add(new_sub)
        await self.session.flush()
        return new_sub

    async def update_status(
        self,
        subscription_id: int,
        status: SubscriptionStatus,
        expires_at: datetime | None = None,
    ) -> None:
        """Used by the Apple webhook handler and SubscriptionSync cron."""
        values: dict = {"status": status}
        if expires_at is not None:
            values["expires_at"] = expires_at
        await self.session.execute(
            update(Subscription)
            .where(Subscription.id == subscription_id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )

    async def count_by_plan_and_status(self, plan: SubscriptionPlan, status: SubscriptionStatus) -> int:
        """Used by the revenue metrics endpoint."""
        result = await self.session.execute(
            select(func.count()).select_from(Subscription).where(
                Subscription.plan == plan,
                Subscription.status == status,
            )
        )
        return result.scalar_one()

    async def has_billing_event_for(
        self, transaction_id: str, store: SubscriptionStore = SubscriptionStore.apple,
        types: tuple[BillingEventType, ...] | None = None,
    ) -> bool:
        """Whether a store transaction (Apple transaction id, Google order id) was
        already billed, optionally only counting some event types."""
        column = (SubscriptionBillingEvent.google_order_id if store == SubscriptionStore.google
                  else SubscriptionBillingEvent.apple_transaction_id)
        query = select(SubscriptionBillingEvent.id).where(column == transaction_id)
        if types:
            query = query.where(SubscriptionBillingEvent.event_type.in_(types))
        result = await self.session.execute(query.limit(1))
        return result.scalar_one_or_none() is not None

    async def insert_billing_event(
        self,
        user_id: int,
        subscription_id: int | None,
        event_type: BillingEventType,
        amount: Decimal,
        currency: str = "USD",
        apple_transaction_id: str | None = None,
        store: SubscriptionStore = SubscriptionStore.apple,
        google_order_id: str | None = None,
    ) -> SubscriptionBillingEvent:
        event = SubscriptionBillingEvent(
            store=store,
            google_order_id=google_order_id,
            user_id=user_id,
            subscription_id=subscription_id,
            event_type=event_type,
            amount=amount,
            currency=currency,
            apple_transaction_id=apple_transaction_id,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def find_cancellable(self, user_id: int) -> Subscription | None:
        """The user's newest active or grace_period subscription."""
        result = await self.session.execute(
            select(Subscription)
            .where(
                Subscription.user_id == user_id,
                Subscription.status.in_([SubscriptionStatus.active, SubscriptionStatus.grace_period]),
            )
            .order_by(desc(Subscription.created_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def cancel_subscription(self, user_id: int) -> Subscription:
        """Marks the user's active/grace_period subscription as cancelled."""
        result = await self.session.execute(
            select(Subscription)
            .where(
                Subscription.user_id == user_id,
                Subscription.status.in_([SubscriptionStatus.active, SubscriptionStatus.grace_period]),
            )
            .order_by(desc(Subscription.created_at))
            .limit(1)
        )
        sub = result.scalar_one_or_none()
        if sub is None:
            raise NotFoundError("No active subscription found")
        sub.status = SubscriptionStatus.cancelled
        sub.cancelled_at = datetime.now(timezone.utc)
        await self.session.flush()
        return sub

    async def get_billing_history(
        self, user_id: int, page: int, page_size: int
    ) -> tuple[list[SubscriptionBillingEvent], int]:
        offset = (page - 1) * page_size
        result = await self.session.execute(
            select(SubscriptionBillingEvent)
            .where(SubscriptionBillingEvent.user_id == user_id)
            .order_by(desc(SubscriptionBillingEvent.occurred_at))
            .offset(offset)
            .limit(page_size)
        )
        events = list(result.scalars().all())
        count_result = await self.session.execute(
            select(func.count())
            .select_from(SubscriptionBillingEvent)
            .where(SubscriptionBillingEvent.user_id == user_id)
        )
        total = count_result.scalar_one()
        return events, total
