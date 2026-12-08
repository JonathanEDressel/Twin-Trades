"""SEC Form 13F filings (hedge-fund holdings) and the CUSIP-to-ticker cache."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String

from app.models.Base import Base


def _now():
    return datetime.now(timezone.utc)


class Sec13fFiler(Base):
    __tablename__ = "sec13f_filers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cik = Column(Integer, nullable=False, unique=True)
    name = Column(String(150), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)


class Sec13fFiling(Base):
    __tablename__ = "sec13f_filings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    filer_id = Column(Integer, ForeignKey("sec13f_filers.id", ondelete="CASCADE"), nullable=False, index=True)
    accession = Column(String(20), nullable=False, unique=True)
    form = Column(String(10), nullable=False)                 # 13F-HR, 13F-HR/A
    period = Column(Date, nullable=True)                      # quarter end the holdings are as of
    filed_date = Column(Date, nullable=True)
    is_amendment = Column(Boolean, nullable=False, default=False)
    amendment_type = Column(String(16), nullable=True)        # RESTATEMENT, NEW HOLDINGS
    report_type = Column(String(40), nullable=True)
    status = Column(String(16), nullable=False)               # parsed, notice, failed
    error = Column(String(300), nullable=True)
    row_count = Column(Integer, nullable=False, default=0)
    fetched_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class Sec13fHolding(Base):
    __tablename__ = "sec13f_holdings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    filing_id = Column(Integer, ForeignKey("sec13f_filings.id", ondelete="CASCADE"), nullable=False, index=True)
    cusip = Column(String(9), nullable=False)
    issuer = Column(String(200), nullable=False, default="")
    title_class = Column(String(60), nullable=False, default="")
    value = Column(Numeric(20, 2), nullable=False)
    shares = Column(Numeric(24, 4), nullable=True)
    share_type = Column(String(3), nullable=True)             # SH, PRN
    put_call = Column(String(4), nullable=True)               # Put, Call


class SecurityIdentifier(Base):
    """CUSIP -> ticker, from OpenFIGI. `ticker` is null when no US listing was found."""
    __tablename__ = "security_identifiers"

    cusip = Column(String(9), primary_key=True)
    ticker = Column(String(15), nullable=True)
    name = Column(String(200), nullable=True)
    security_type = Column(String(40), nullable=True)
    checked_at = Column(DateTime(timezone=True), default=_now, nullable=False)
