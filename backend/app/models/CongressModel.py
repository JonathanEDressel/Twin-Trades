"""Congressional disclosures (STOCK Act) and tracker allocation drafts."""
import enum
from datetime import datetime, timezone

from sqlalchemy import (
    JSON, Column, Date, DateTime, Enum as SAEnum, ForeignKey, Index, Integer, LargeBinary, Numeric, String,
    Text, UniqueConstraint,
)
from sqlalchemy.dialects import mysql

from app.models.Base import Base

# MySQL's TEXT holds 64 KB; cached lists (e.g. current legislators) need more.
LongText = Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def _now():
    return datetime.now(timezone.utc)


class AppSetting(Base):
    """Small key/value store for job state (last fetch time, cached lists)."""
    __tablename__ = "app_settings"

    key = Column(String(64), primary_key=True)
    value = Column(LongText, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class CongressMember(Base):
    __tablename__ = "congress_members"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # The Bioguide id for current members; "chamber:state:last:first" for others.
    member_key = Column(String(120), nullable=False, unique=True)
    bioguide_id = Column(String(10), nullable=True, index=True)
    name = Column(String(120), nullable=False)
    party = Column(String(1), nullable=True)             # D, R, I
    chamber = Column(String(10), nullable=False)          # house, senate
    state = Column(String(2), nullable=True)
    district = Column(Integer, nullable=True)
    title = Column(String(120), nullable=True)            # leadership role, if any
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class CongressFiling(Base):
    __tablename__ = "congress_filings"
    __table_args__ = (UniqueConstraint("source", "source_id", name="uq_congress_filing_source"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(20), nullable=False)           # house, senate, house_annual, senate_annual
    source_id = Column(String(64), nullable=False)
    member_id = Column(Integer, ForeignKey("congress_members.id", ondelete="SET NULL"), nullable=True, index=True)
    filer_name = Column(String(120), nullable=False)
    filed_date = Column(Date, nullable=True)
    url = Column(String(500), nullable=True)
    status = Column(String(16), nullable=False)           # parsed, empty, unparseable, failed
    error = Column(String(300), nullable=True)
    row_count = Column(Integer, nullable=False, default=0)
    parser_version = Column(Integer, nullable=False, default=1)
    fetched_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class CongressTrade(Base):
    __tablename__ = "congress_trades"
    __table_args__ = (
        UniqueConstraint("filing_id", "row_no", name="uq_congress_trade_row"),
        Index("ix_congress_trades_member_date", "member_id", "tx_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    filing_id = Column(Integer, ForeignKey("congress_filings.id", ondelete="CASCADE"), nullable=False)
    member_id = Column(Integer, ForeignKey("congress_members.id", ondelete="SET NULL"), nullable=True)
    row_no = Column(Integer, nullable=False)
    owner = Column(String(8), nullable=False, default="self")
    ticker = Column(String(15), nullable=True)
    asset_name = Column(String(200), nullable=False, default="")
    asset_type = Column(String(32), nullable=True)
    tx_type = Column(String(16), nullable=False)
    tx_date = Column(Date, nullable=True)
    disclosed_date = Column(Date, nullable=True)
    amount_low = Column(Numeric(15, 2), nullable=True)
    amount_high = Column(Numeric(15, 2), nullable=True)
    description = Column(String(300), nullable=True)


class CongressHolding(Base):
    """What a member held at the end of a year (annual report, Schedule A / Part 3)."""
    __tablename__ = "congress_holdings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    filing_id = Column(Integer, ForeignKey("congress_filings.id", ondelete="CASCADE"), nullable=False, index=True)
    member_id = Column(Integer, ForeignKey("congress_members.id", ondelete="SET NULL"), nullable=True, index=True)
    as_of = Column(Date, nullable=False)
    owner = Column(String(8), nullable=False, default="self")
    ticker = Column(String(15), nullable=True)
    asset_name = Column(String(200), nullable=False, default="")
    asset_type = Column(String(32), nullable=True)
    value_low = Column(Numeric(15, 2), nullable=True)
    value_high = Column(Numeric(15, 2), nullable=True)
    description = Column(String(300), nullable=True)


class CongressPhoto(Base):
    """Official portraits, checked (small JPEG) and served by the API, never hot-linked."""
    __tablename__ = "congress_photos"

    bioguide_id = Column(String(10), primary_key=True)
    status = Column(String(10), nullable=False)           # ok, missing
    data = Column(LargeBinary(length=300_000), nullable=True)
    fetched_at = Column(DateTime(timezone=True), nullable=False)


class DraftStatus(str, enum.Enum):
    draft = "draft"
    published = "published"
    discarded = "discarded"


class PortfolioAllocationDraft(Base):
    """A proposed new allocation for a tracker portfolio. Nothing reaches users until
    an admin publishes it (then followers get a rebalance to review and approve)."""
    __tablename__ = "portfolio_allocation_drafts"
    __table_args__ = (Index("ix_allocation_drafts_portfolio_status", "portfolio_id", "status"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False)
    holdings = Column(JSON, nullable=False)       # [{"ticker", "target_pct", "asset_name", ...}]
    allocation_hash = Column(String(64), nullable=False)
    method = Column(JSON, nullable=True)          # how the estimate was worked out
    warnings = Column(JSON, nullable=False)       # [{"code", "text"}]
    status = Column(SAEnum(DraftStatus), nullable=False, default=DraftStatus.draft)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    reviewed_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
