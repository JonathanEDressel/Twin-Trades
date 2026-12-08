import enum
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, Enum as SAEnum,
    ForeignKey, Text, Numeric
)
from app.models.Base import Base


def _now():
    return datetime.now(timezone.utc)


class PortfolioSource(str, enum.Enum):
    curated = "curated"
    congress = "congress"
    sec13f = "sec13f"


class Portfolio(Base):
    __tablename__ = "portfolios"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    icon_url = Column(String(500), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    total_return_pct = Column(Numeric(18, 2), nullable=True)
    return_1w = Column(Numeric(18, 2), nullable=True)
    return_1m = Column(Numeric(18, 2), nullable=True)
    return_3m = Column(Numeric(18, 2), nullable=True)
    return_6m = Column(Numeric(18, 2), nullable=True)
    return_1y = Column(Numeric(18, 2), nullable=True)
    return_3y = Column(Numeric(18, 2), nullable=True)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
    # Where the allocation comes from. Tracker portfolios (congress, sec13f) get new
    # allocations as drafts that an admin publishes.
    source = Column(SAEnum(PortfolioSource), nullable=False, default=PortfolioSource.curated)
    source_type = Column(String(16), nullable=True)      # member | group | fund
    source_key = Column(String(64), nullable=True)       # member id, group key or CIK
    allocation_hash = Column(String(64), nullable=True)  # of the published allocation
    max_positions = Column(Integer, nullable=True)


class PortfolioHolding(Base):
    __tablename__ = "portfolio_holdings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False)
    ticker = Column(String(10), nullable=False)
    target_pct = Column(Numeric(18, 2), nullable=False)   # must sum to 100 per portfolio
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class UserPortfolio(Base):
    """Join table tracking which users mirror which portfolios.

    Scoped by brokerage_connection_id so a user can mirror the same portfolio on
    multiple connected brokerage accounts (one membership row per brokerage).
    """
    __tablename__ = "user_portfolios"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False)
    brokerage_connection_id = Column(
        Integer, ForeignKey("brokerage_connections.id", ondelete="SET NULL"), nullable=True
    )
    joined_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    left_at = Column(DateTime(timezone=True), nullable=True)
    # Net dollars the user directed into this copy (start + adds - withdrawals), as
    # confirmed; fills can differ a little. Null for copies made before amounts existed.
    allocated_amount = Column(Numeric(18, 2), nullable=True)


class PortfolioSnapshot(Base):
    """Daily NAV snapshot per portfolio for performance charts."""
    __tablename__ = "portfolio_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False)
    snapshot_date = Column(DateTime(timezone=True), default=_now, nullable=False)
    total_value = Column(Numeric(18, 2), nullable=False)


class PortfolioHoldingHistory(Base):
    """Records each change to a portfolio's holdings (added/removed/changed allocation)."""
    __tablename__ = "portfolio_holding_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False)
    ticker = Column(String(10), nullable=False)
    change_type = Column(String(20), nullable=False)   # "added" | "removed" | "changed"
    target_pct = Column(Numeric(18, 2), nullable=False)        # new allocation
    old_target_pct = Column(Numeric(18, 2), nullable=True)     # previous allocation (for "changed")
    changed_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    changed_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
