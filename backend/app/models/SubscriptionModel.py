import enum
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import (
    BigInteger, Column, Integer, String, Boolean, DateTime, Enum as SAEnum,
    ForeignKey, Numeric, Text
)
from app.models.Base import Base


class SubscriptionPlan(str, enum.Enum):
    monthly = "monthly"
    annual = "annual"
    lifetime = "lifetime"


class SubscriptionStore(str, enum.Enum):
    apple = "apple"
    google = "google"


class SubscriptionStatus(str, enum.Enum):
    active = "active"
    expired = "expired"
    cancelled = "cancelled"
    grace_period = "grace_period"


def _now():
    return datetime.now(timezone.utc)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    plan = Column(SAEnum(SubscriptionPlan), nullable=False)
    status = Column(SAEnum(SubscriptionStatus), nullable=False, default=SubscriptionStatus.active)
    store = Column(SAEnum(SubscriptionStore), nullable=False, default=SubscriptionStore.apple,
                   server_default=SubscriptionStore.apple.value)
    # Apple: the latest transaction seen (null on Google rows).
    apple_transaction_id = Column(String(255), unique=True, nullable=True)
    # One Apple purchase (and its renewals) is one row, owned by one account.
    apple_original_transaction_id = Column(String(255), nullable=True, unique=True)
    amount_paid = Column(Numeric(18, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="USD")
    expires_at = Column(DateTime(timezone=True), nullable=True)   # null for lifetime
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    # Tiered pricing (plan 3.3): the signed productId and the portfolios it covers
    # (null = unlimited). A pending downgrade shows as renews_to_product_id.
    product_id = Column(String(200), nullable=True)
    portfolio_slots = Column(Integer, nullable=True)
    renews_to_product_id = Column(String(200), nullable=True)
    # Google Play: one purchase token (and its renewals) is one row, owned by one
    # account; the token is long, so uniqueness is on its SHA-256.
    google_purchase_token = Column(Text, nullable=True)
    google_token_hash = Column(String(64), nullable=True, unique=True)
    google_order_id = Column(String(64), nullable=True)      # latest order (changes on renewal)
    google_acknowledged = Column(Boolean, nullable=False, default=False, server_default="0")
    # Time (ms) of the last store notification applied (Apple signedDate, Google
    # eventTimeMillis), so an older one arriving late never undoes a newer state.
    last_event_ms = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class AppleNotification(Base):
    """Every App Store Server Notification that passed signature verification, kept
    once (notificationUUID) so a replay is never applied twice."""
    __tablename__ = "apple_notifications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    notification_uuid = Column(String(64), unique=True, nullable=False)
    notification_type = Column(String(40), nullable=False)
    subtype = Column(String(40), nullable=True)
    original_transaction_id = Column(String(255), nullable=True, index=True)
    signed_date = Column(BigInteger, nullable=True)
    outcome = Column(String(30), nullable=False)
    received_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class GoogleNotification(Base):
    """Every Google Play real-time developer notification that passed the Pub/Sub
    push check, kept once (messageId) so a redelivery is never applied twice."""
    __tablename__ = "google_notifications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    message_id = Column(String(128), unique=True, nullable=False)
    notification_type = Column(String(40), nullable=False)
    token_hash = Column(String(64), nullable=True, index=True)
    event_time_ms = Column(BigInteger, nullable=True)
    outcome = Column(String(30), nullable=False)
    received_at = Column(DateTime(timezone=True), default=_now, nullable=False)
