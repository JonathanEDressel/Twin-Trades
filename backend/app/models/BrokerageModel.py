from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, ForeignKey, Text, Numeric, UniqueConstraint
)
from app.models.Base import Base


def _now():
    return datetime.now(timezone.utc)


class BrokerageConnection(Base):
    __tablename__ = "brokerage_connections"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    brokerage_slug = Column(String(50), nullable=False)   # "snaptrade" | "webull" | ...
    # OAuth brokerages (e.g. Webull) store encrypted tokens here. SnapTrade rows
    # leave these null — SnapTrade auth lives on the user (snaptrade_user_secret_enc).
    access_token_enc = Column(Text, nullable=True)         # sealed with the owner's data key
    refresh_token_enc = Column(Text, nullable=True)        # sealed with the owner's data key
    token_expires_at = Column(DateTime(timezone=True), nullable=True)
    account_id = Column(String(255), nullable=True)        # SnapTrade: snaptrade_account_id
    # SnapTrade account display metadata
    brokerage_name = Column(String(100), nullable=True)    # e.g. "Robinhood", "Schwab"
    account_name = Column(String(255), nullable=True)
    account_number_masked = Column(String(64), nullable=True)  # last 4 only, display only
    # SnapTrade's id for the brokerage login behind this account (removed at
    # SnapTrade when the user disconnects).
    brokerage_authorization_id = Column(String(255), nullable=True)
    # Whether orders can be placed through this connection. SnapTrade logins are
    # "read" or "trade" (standard Robinhood and Fidelity are read-only; Robinhood
    # trading needs an Agentic Trading login). False = refused before any order;
    # null = not known yet (the broker decides).
    can_trade = Column(Boolean, nullable=True)
    # Direct connectors (Fidelity): the login and full account number, sealed with a
    # key that also needs the user's phone (DataKeyService.seal_with_device). Cleared
    # on disconnect. Never readable by the server alone.
    direct_login_enc = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    # Set when the user disconnects. A revoked row is never reactivated by an
    # account sync; reconnecting through the portal creates a new authorization.
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "brokerage_slug", "account_id", name="uq_brokerage_account"),
    )


class BrokeragePositionCache(Base):
    """Optional cache of positions per brokerage account (Feature #8).

    Reduces redundant SnapTrade calls when displaying a portfolio. Account
    balances are NEVER cached — stale balances could allow over-contribution.
    """
    __tablename__ = "brokerage_position_cache"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    brokerage_connection_id = Column(
        Integer, ForeignKey("brokerage_connections.id", ondelete="CASCADE"), nullable=False
    )
    snaptrade_account_id = Column(String(255), nullable=True)
    ticker = Column(String(10), nullable=False)
    quantity = Column(Numeric(18, 4), nullable=False)
    market_value = Column(Numeric(18, 2), nullable=False)
    last_synced_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class DirectConsent(Base):
    """A user's recorded consent to a direct (unofficial) broker connection: which
    text version they agreed to, when, and from where."""
    __tablename__ = "direct_consents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    broker = Column(String(30), nullable=False)
    version = Column(String(30), nullable=False)
    consented_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(255), nullable=True)
