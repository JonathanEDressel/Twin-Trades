from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, LargeBinary, String

from app.models.Base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TickerLogo(Base):
    """A company logo per ticker, fetched once from the logo provider and served by the API
    (never hot-linked, so the app never contacts the provider). `missing` is cached too."""
    __tablename__ = "ticker_logos"

    symbol = Column(String(16), primary_key=True)
    status = Column(String(10), nullable=False)              # ok | missing
    content_type = Column(String(20), nullable=True)          # image/png | image/jpeg | image/webp
    data = Column(LargeBinary(length=200_000), nullable=True)
    fetched_at = Column(DateTime(timezone=True), default=_now, nullable=False)
