"""Price history (one JSON series per symbol) and each portfolio's hypothetical performance."""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects import mysql

from app.models.Base import Base

LongText = Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def _now():
    return datetime.now(timezone.utc)


class PriceHistory(Base):
    """Adjusted daily closes for one symbol, replaced whole on every refresh (adjusted
    closes re-base after splits and dividends, so merging would create fake jumps)."""
    __tablename__ = "price_history"

    ticker = Column(String(15), primary_key=True)
    status = Column(String(10), nullable=False)          # ok | missing
    source = Column(String(16), nullable=False)
    closes = Column(LongText, nullable=True)             # JSON {YYYY-MM-DD: close}
    fetched_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class PortfolioPerformance(Base):
    """Hypothetical result of following a portfolio over the past year, against SPY."""
    __tablename__ = "portfolio_performance"

    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), primary_key=True)
    basis = Column(String(20), nullable=False)           # source_data | holdings_history
    start_day = Column(Date, nullable=False)
    end_day = Column(Date, nullable=False)
    full_period = Column(Boolean, nullable=False)
    return_pct = Column(Numeric(12, 2), nullable=False)
    benchmark_pct = Column(Numeric(12, 2), nullable=True)
    coverage = Column(Numeric(5, 3), nullable=False)
    reliable = Column(Boolean, nullable=False)
    rebalances = Column(Integer, nullable=False)
    series = Column(JSON, nullable=False)                # [{day, value, benchmark}], weekly
    computed_at = Column(DateTime(timezone=True), default=_now, nullable=False)
