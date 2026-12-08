from pydantic import BaseModel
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
