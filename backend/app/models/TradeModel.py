import enum
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import (
    Column, Integer, String, DateTime, Enum as SAEnum,
    ForeignKey, Numeric, Text, UniqueConstraint
)
from app.models.Base import Base


class TradeAction(str, enum.Enum):
    buy = "buy"
    sell = "sell"


class TradeStatus(str, enum.Enum):
    pending = "pending"
    submitting = "submitting"   # recorded before the broker call
    submitted = "submitted"     # broker accepted; waiting for a fill
    filled = "filled"
    cancelled = "cancelled"
    failed = "failed"


class RebalanceEventStatus(str, enum.Enum):
    pending_confirmation = "pending_confirmation"
    confirmed = "confirmed"
    rejected = "rejected"
    expired = "expired"
    executing = "executing"
    completed = "completed"
    failed = "failed"


def _now():
    return datetime.now(timezone.utc)


class RebalanceEvent(Base):
    __tablename__ = "rebalance_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False)
    triggered_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status = Column(SAEnum(RebalanceEventStatus), nullable=False,
                    default=RebalanceEventStatus.pending_confirmation)
    deep_link = Column(String(500), nullable=True)   # twintrades://rebalance/{event_id}
    expires_at = Column(DateTime(timezone=True), nullable=False)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class RebalanceEventHolding(Base):
    """Snapshot of target allocations at the time the rebalance was triggered."""
    __tablename__ = "rebalance_event_holdings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(Integer, ForeignKey("rebalance_events.id", ondelete="CASCADE"), nullable=False)
    ticker = Column(String(10), nullable=False)
    target_pct = Column(Numeric(18, 2), nullable=False)
    previous_target_pct = Column(Numeric(18, 2), nullable=True)


class UserRebalanceDecision(Base):
    """Per-user decision on a rebalance event (confirmed or ignored).

    Each enrolled portfolio member decides independently — confirming or ignoring
    a rebalance does not affect other users' pending state.
    """
    __tablename__ = "user_rebalance_decisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    event_id = Column(Integer, ForeignKey("rebalance_events.id", ondelete="CASCADE"), nullable=False)
    decision = Column(String(20), nullable=False)  # "confirmed" | "ignored"
    decided_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "event_id", name="uq_user_rebalance_decision"),
    )


class Trade(Base):
    __tablename__ = "trades"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    rebalance_event_id = Column(Integer, ForeignKey("rebalance_events.id", ondelete="SET NULL"),
                                nullable=True)
    brokerage_connection_id = Column(Integer, ForeignKey("brokerage_connections.id",
                                                         ondelete="SET NULL"), nullable=True)
    ticker = Column(String(15), nullable=False)
    action = Column(SAEnum(TradeAction), nullable=False)
    # For buys, quantity holds the notional USD amount (e.g. 200.00 for $200);
    # for sells it holds share units. Matches the existing trade convention.
    quantity = Column(Numeric(18, 6), nullable=False)   # units, or dollars for a dollar-amount buy
    price = Column(Numeric(18, 2), nullable=True)
    status = Column(SAEnum(TradeStatus), nullable=False, default=TradeStatus.pending)
    broker_order_id = Column(String(255), nullable=True)
    # Idempotency key sent to the broker; also links the row to its batch order.
    client_order_id = Column(String(36), nullable=True, unique=True)
    batch_id = Column(Integer, ForeignKey("trade_batches.id", ondelete="SET NULL"), nullable=True)
    filled_units = Column(Numeric(18, 6), nullable=True)
    error_message = Column(Text, nullable=True)
    executed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
