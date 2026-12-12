"""Trade batches, user confirmations, the brokerage audit chain and per-copy positions.

Flow (LEGAL.md C, "the Confirmation gate"):

    preview  -> TradeBatch(status=previewed) + TradeBatchOrder rows, single-use token
    confirm  -> UserConfirmation (access-token jti, payload hash) + batch confirmed
    execute  -> OrderGateway places exactly the previewed orders, nothing else

OrderGateway is the only code that may call an adapter's place_order, and it
refuses any batch without a matching UserConfirmation.
"""
import enum
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Enum as SAEnum, ForeignKey, Integer, Numeric, String, Text,
    UniqueConstraint, Index,
)

from app.models.Base import Base


def _now():
    return datetime.now(timezone.utc)


class TradeBatchKind(str, enum.Enum):
    initial_buy = "initial_buy"   # joining a portfolio with money
    rebalance = "rebalance"       # realigning after the portfolio's holdings changed
    full_sell = "full_sell"       # selling this copy's shares (leaving)
    add_funds = "add_funds"       # putting more money into a copy
    withdraw = "withdraw"         # selling part of a copy (the cash stays in the account)


class TradeBatchStatus(str, enum.Enum):
    previewed = "previewed"       # shown to the user, waiting for the swipe
    confirmed = "confirmed"       # user confirmed; OrderGateway may place it once
    executing = "executing"
    completed = "completed"       # every order reached the broker
    partial = "partial"           # some orders failed or are still deferred
    failed = "failed"
    expired = "expired"           # preview timed out before a confirmation
    cancelled = "cancelled"


class BatchOrderStatus(str, enum.Enum):
    planned = "planned"
    submitting = "submitting"     # written before the broker call
    submitted = "submitted"       # broker accepted it; fill comes later
    filled = "filled"
    deferred = "deferred"         # buy waiting for sale proceeds to settle
    blocked = "blocked"           # a placement-time check refused it
    failed = "failed"
    cancelled = "cancelled"


class TradeBatch(Base):
    __tablename__ = "trade_batches"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(SAEnum(TradeBatchKind), nullable=False)
    status = Column(SAEnum(TradeBatchStatus), nullable=False, default=TradeBatchStatus.previewed)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="SET NULL"), nullable=True)
    rebalance_event_id = Column(Integer, ForeignKey("rebalance_events.id", ondelete="SET NULL"), nullable=True)
    # Joining: which brokerage account and how much (no membership exists until confirmed).
    # Adding/withdrawing: the copy and how much.
    membership_id = Column(Integer, ForeignKey("user_portfolios.id", ondelete="SET NULL"), nullable=True)
    brokerage_connection_id = Column(Integer, ForeignKey("brokerage_connections.id", ondelete="SET NULL"), nullable=True)
    amount = Column(Numeric(18, 2), nullable=True)
    # SHA-256 of the single-use token the app sends back to confirm.
    token_hash = Column(String(64), nullable=False, unique=True)
    # SHA-256 of the canonical order list: a confirmation is only for exactly these orders.
    payload_hash = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    # After confirmation, deferred buys may be retried until this time.
    execute_until = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class TradeBatchOrder(Base):
    __tablename__ = "trade_batch_orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    batch_id = Column(Integer, ForeignKey("trade_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)                 # sells first, then buys
    membership_id = Column(Integer, ForeignKey("user_portfolios.id", ondelete="SET NULL"), nullable=True)
    brokerage_connection_id = Column(Integer, ForeignKey("brokerage_connections.id", ondelete="SET NULL"), nullable=True)
    ticker = Column(String(15), nullable=False)
    action = Column(String(4), nullable=False)            # "buy" | "sell"
    units = Column(Numeric(18, 6), nullable=True)         # sells (and whole-share buys)
    notional = Column(Numeric(18, 2), nullable=True)      # fractional buys, in dollars
    est_price = Column(Numeric(18, 4), nullable=True)
    est_amount = Column(Numeric(18, 2), nullable=False)
    status = Column(SAEnum(BatchOrderStatus), nullable=False, default=BatchOrderStatus.planned)
    client_order_id = Column(String(36), nullable=False, unique=True)
    trade_id = Column(Integer, ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    block_reason = Column(String(255), nullable=True)


class ContributionKind(str, enum.Enum):
    start = "start"
    add = "add"
    withdraw = "withdraw"


class PortfolioContribution(Base):
    """Money a user directed into or out of one copy of a portfolio, one row per
    confirmed batch."""
    __tablename__ = "portfolio_contributions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    membership_id = Column(Integer, ForeignKey("user_portfolios.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(SAEnum(ContributionKind), nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)       # always positive; kind says which way
    batch_id = Column(Integer, ForeignKey("trade_batches.id", ondelete="SET NULL"), nullable=True, unique=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class UserConfirmation(Base):
    """The user's swipe: proof that a person approved exactly this batch."""
    __tablename__ = "user_confirmations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("trade_batches.id", ondelete="CASCADE"), nullable=False, unique=True)
    confirmed_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    payload_hash = Column(String(64), nullable=False)
    step_up_jti = Column(String(64), nullable=False)  # now the confirming access token's jti
    session_id = Column(String(64), nullable=False)
    disclaimer_version = Column(String(32), nullable=False)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(500), nullable=True)


class BrokerageAuditLog(Base):
    """Every order placement attempt. Hash-chained: each row's entry_hash covers
    the previous row's hash, so editing or deleting a row breaks the chain."""
    __tablename__ = "brokerage_audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    batch_id = Column(Integer, ForeignKey("trade_batches.id", ondelete="SET NULL"), nullable=True)
    batch_order_id = Column(Integer, ForeignKey("trade_batch_orders.id", ondelete="SET NULL"), nullable=True)
    brokerage_connection_id = Column(Integer, nullable=True)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    event = Column(String(32), nullable=False)            # placed | blocked | failed | deferred | reconciled
    ticker = Column(String(15), nullable=True)
    action = Column(String(4), nullable=True)
    amount = Column(String(32), nullable=True)            # Decimal as text, exactly as sent
    broker_order_id = Column(String(255), nullable=True)
    detail = Column(String(255), nullable=True)           # reason code, never user data
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    prev_hash = Column(String(64), nullable=False)
    entry_hash = Column(String(64), nullable=False, unique=True)


class MembershipPosition(Base):
    """Shares bought by one copy of a portfolio (one user_portfolios row).

    Rebalances and sells only ever touch these, never the rest of the account,
    so two portfolios in the same brokerage account can't sell each other's shares.
    """
    __tablename__ = "membership_positions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    membership_id = Column(Integer, ForeignKey("user_portfolios.id", ondelete="CASCADE"), nullable=False)
    ticker = Column(String(15), nullable=False)
    units = Column(Numeric(18, 6), nullable=False, default=0)
    cost_basis = Column(Numeric(18, 2), nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)

    __table_args__ = (UniqueConstraint("membership_id", "ticker", name="uq_membership_position"),)


Index("ix_trade_batches_status_expires", TradeBatch.status, TradeBatch.expires_at)
