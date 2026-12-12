from pydantic import BaseModel, Field, field_validator
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import urlsplit

from app.schemas.Congress import TrackerInfo


def _https_icon_url(value: str | None) -> str | None:
    """Portfolio images load straight into the app, so only plain https URLs."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > 500 or any(c.isspace() for c in value):
        raise ValueError("Image URL is not valid")
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Image URL must start with https://")
    return value


class PortfolioHoldingResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    ticker: str
    target_pct: Decimal


def largest_first(holdings) -> list[PortfolioHoldingResponse]:
    """Holdings as shown to people: biggest target first, ties by ticker."""
    rows = [PortfolioHoldingResponse.model_validate(h) for h in holdings]
    return sorted(rows, key=lambda h: (-h.target_pct, h.ticker))


class PortfolioHoldingHistoryResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    ticker: str
    change_type: str
    target_pct: Decimal
    old_target_pct: Decimal | None
    changed_at: datetime


class MyCopyResponse(BaseModel):
    """The signed-in user's copy of a portfolio in one brokerage account."""
    membership_id: int
    brokerage_connection_id: int | None
    brokerage_slug: str | None = None     # for the broker's logo
    account_label: str | None             # the user's nickname, else broker, account and last 4
    allocated_amount: Decimal | None      # net dollars directed in (start + adds - withdrawals)
    cost_basis: Decimal                   # what the shares this copy holds cost
    positions: int
    joined_at: datetime


class PortfolioResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    name: str
    description: str | None
    icon_url: str | None
    is_active: bool
    total_return_pct: Decimal | None
    return_1w: Decimal | None
    return_1m: Decimal | None
    return_3m: Decimal | None
    return_6m: Decimal | None
    return_1y: Decimal | None
    return_3y: Decimal | None
    holdings: list[PortfolioHoldingResponse] = []
    created_at: datetime
    user_count: int = 0
    source: str = "curated"             # curated | congress | sec13f
    tracker: TrackerInfo | None = None  # where a tracker's allocation comes from
    min_investment: Decimal | None = None   # detail only: the least to start a copy
    my_copies: list[MyCopyResponse] = []    # detail only: the user's own copies
    # detail only: what followers have put in, to the nearest $1,000; only above $50,000
    community_invested: Decimal | None = None


class AdminPortfolioResponse(PortfolioResponse):
    holding_history: list[PortfolioHoldingHistoryResponse] = []
    total_invested: str = "0.00"


class MarketplaceResponse(BaseModel):
    portfolios: list[PortfolioResponse]
    total: int
    page: int
    page_size: int


class CreatePortfolioPayload(BaseModel):
    name: str
    description: str | None = None
    icon_url: str | None = None

    @field_validator("icon_url")
    @classmethod
    def _icon_url_https(cls, v: str | None) -> str | None:
        return _https_icon_url(v)


class UpdatePortfolioPayload(BaseModel):
    name: str | None = None
    description: str | None = None
    icon_url: str | None = None   # "" removes the image

    @field_validator("icon_url")
    @classmethod
    def _icon_url_https(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            return ""
        return _https_icon_url(v)


class HoldingInput(BaseModel):
    model_config = {"extra": "forbid"}

    ticker: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z][A-Za-z0-9.\-]{0,9}$")
    target_pct: Decimal = Field(gt=0, le=100, max_digits=6, decimal_places=2)


class UpdateHoldingsPayload(BaseModel):
    # [{"ticker": "AAPL", "target_pct": "45.00"}, ...]; the service checks they sum to 100.
    holdings: list[HoldingInput] = Field(min_length=1, max_length=200)

    @field_validator("holdings")
    @classmethod
    def _unique_tickers(cls, holdings: list[HoldingInput]) -> list[HoldingInput]:
        tickers = [h.ticker.upper() for h in holdings]
        if len(set(tickers)) != len(tickers):
            raise ValueError("Each ticker can appear only once")
        return holdings


class JoinPortfolioPayload(BaseModel):
    portfolio_id: int
    brokerage_connection_id: int | None = None
    investment_amount: Decimal | None = None

    @field_validator("investment_amount")
    @classmethod
    def investment_amount_minimum(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < Decimal("100"):
            raise ValueError("Minimum investment amount is $100.00")
        return v


class PaginatedPortfoliosResponse(BaseModel):
    portfolios: list[PortfolioResponse]
    total: int
    page: int
    page_size: int


class PaginatedAdminPortfoliosResponse(BaseModel):
    portfolios: list[AdminPortfolioResponse]
    total: int
    page: int
    page_size: int


class PerformancePoint(BaseModel):
    day: str
    value: float                    # $100 followed from the start
    benchmark: float | None         # $100 in SPY over the same days


class PerformanceResponse(BaseModel):
    """Hypothetical: what following this portfolio would have done. Always show `label`."""
    portfolio_id: int
    basis: str                      # source_data | holdings_history
    start: date
    end: date
    full_period: bool
    return_pct: Decimal
    benchmark: str
    benchmark_pct: Decimal | None
    coverage: Decimal
    reliable: bool
    rebalances: int
    series: list[PerformancePoint]
    computed_at: datetime
    label: str
