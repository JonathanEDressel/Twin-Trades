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
    brokerage_slug = Column(String(50), nullable=False)   # "robinhood" | "fidelity" | ...
    # OAuth brokerages store encrypted tokens here; direct ones use direct_login_enc.
    access_token_enc = Column(Text, nullable=True)         # sealed with the owner's data key
    refresh_token_enc = Column(Text, nullable=True)        # sealed with the owner's data key
    token_expires_at = Column(DateTime(timezone=True), nullable=True)
    account_id = Column(String(255), nullable=True)        # direct: an opaque hash, never the number
    # Display metadata
    brokerage_name = Column(String(100), nullable=True)    # e.g. "Robinhood", "Schwab"
    nickname = Column(String(40), nullable=True)           # the user's own name for it ("Roth IRA")
    account_name = Column(String(255), nullable=True)
    account_number_masked = Column(String(64), nullable=True)  # last 4 only, display only
    # Whether orders can be placed through this connection. False = refused before
    # any order; null = not known (the broker decides).
    can_trade = Column(Boolean, nullable=True)
    # Direct connectors: Fidelity's login or Robinhood's session tokens, plus the full
    # account number, sealed with a key that also needs the user's phone
    # (DataKeyService.seal_with_device). Cleared on disconnect. Never readable by the
    # server alone.
    direct_login_enc = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    # Set when the user disconnects. Linking the account again clears it.
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)

    def label(self) -> str:
        """How the user sees this account: their nickname, else broker, account name and last 4."""
        if self.nickname:
            return self.nickname
        return " ".join(p for p in (self.brokerage_name or self.brokerage_slug.title(), self.account_name,
                                    self.account_number_masked) if p)

    __table_args__ = (
        UniqueConstraint("user_id", "brokerage_slug", "account_id", name="uq_brokerage_account"),
    )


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
