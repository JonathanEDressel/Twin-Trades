from pydantic import BaseModel, Field
from datetime import datetime
from decimal import Decimal


class BrokerageConnectionResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    brokerage_slug: str
    account_id: str | None
    brokerage_name: str | None = None
    account_name: str | None = None
    account_number_masked: str | None = None
    can_trade: bool | None = None       # False = read-only; null = not known
    is_active: bool
    token_expires_at: datetime | None
    created_at: datetime


class OAuthInitiateResponse(BaseModel):
    auth_url: str
    state: str


class OAuthCallbackPayload(BaseModel):
    code: str
    state: str
    brokerage_slug: str


class OAuthInitiatePayload(BaseModel):
    brokerage_slug: str


# ── SnapTrade ────────────────────────────────────────────────────────────────

class SnapTradePortalResponse(BaseModel):
    portal_url: str


class AccountBalanceResponse(BaseModel):
    connection_id: int
    available_cash: Decimal


class PositionResponse(BaseModel):
    ticker: str
    quantity: Decimal
    market_value: Decimal
    price: Decimal | None = None


class DirectConsentResponse(BaseModel):
    broker: str
    version: str
    text: str
    enabled: bool


class DirectLinkPayload(BaseModel):
    model_config = {"extra": "forbid"}

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)
    # The authenticator app's secret (base32), so later approvals need no code.
    totp_secret: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z2-7 =]+$")
    # Or a one-time code for this sign-in only.
    code: str | None = Field(default=None, pattern=r"^[0-9]{6,8}$")
    consent: bool
    consent_version: str = Field(max_length=30)
