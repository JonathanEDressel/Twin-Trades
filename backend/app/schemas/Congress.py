from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Shown wherever a tracker's numbers appear (LEGAL.md template, plus the data limits).
TRACKER_DISCLAIMER = (
    "This portfolio is built from public financial disclosures filed under the STOCK Act. "
    "It is not investment advice or a recommendation, and it is not endorsed by any member of Congress."
)
DATA_LIMITS = (
    "Members have up to 45 days to disclose a trade, and report dollar ranges rather than exact amounts, "
    "so positions and weights are estimates and may be out of date."
)

# LEGAL.md "Template Screen" text, for 13F fund trackers.
FUND_DISCLAIMER = (
    "These templates are generated from public disclosures (SEC Form 13F). This data is for informational "
    "purposes and is not an investment recommendation. It is not endorsed by the fund or its managers."
)
FUND_DATA_LIMITS = (
    "Funds file 13F holdings once a quarter, up to 45 days after the quarter ends, and only report US-listed "
    "stocks and options, not short positions or cash, so this can differ a lot from what the fund holds today."
)


class TrackerInfo(BaseModel):
    """Where a tracker portfolio's allocation comes from, for the portfolio screen."""
    kind: str                       # member | group | fund
    label: str
    party: str | None = None
    chamber: str | None = None
    state: str | None = None
    photo_url: str | None = None
    last_disclosed: str | None = None
    period: str | None = None       # funds: the quarter end the holdings are as of
    avg_lag_days: int | None = None
    members_used: int | None = None
    trade_count: int | None = None
    window_months: int | None = None
    max_positions: int | None = None
    updated_at: datetime | None = None
    disclaimer: str = TRACKER_DISCLAIMER
    data_limits: str = DATA_LIMITS


class CongressMemberResponse(BaseModel):
    id: int
    name: str
    party: str | None
    chamber: str
    state: str | None
    district: int | None
    title: str | None
    photo_url: str | None
    trade_count: int
    last_disclosed: str | None
    last_traded: str | None


class TrackerGroupResponse(BaseModel):
    key: str
    label: str


class CongressStatusResponse(BaseModel):
    fetch_enabled: bool
    senate_enabled: bool
    last_fetch_at: str | None
    last_error: str | None
    open_drafts: int


class CreateTrackerPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["member", "group"]
    source_key: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9:]+$")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    max_positions: int | None = Field(default=None, ge=5, le=30)


class CreateTrackerResponse(BaseModel):
    portfolio_id: int
    draft_id: int | None


class DraftHolding(BaseModel):
    ticker: str
    target_pct: Decimal
    asset_name: str = ""
    trades: int = 0
    holders: int = 0
    last_traded: str | None = None


class DraftDiffRow(BaseModel):
    ticker: str
    current_pct: Decimal | None
    new_pct: Decimal | None
    change: Literal["added", "removed", "changed", "same"]


class DraftWarning(BaseModel):
    code: str
    text: str


class DraftSummary(BaseModel):
    id: int
    portfolio_id: int
    portfolio_name: str
    portfolio_is_active: bool
    status: str
    created_at: datetime
    positions: int
    changes: int
    warnings: int


class DraftResponse(DraftSummary):
    holdings: list[DraftHolding]
    diff: list[DraftDiffRow]
    warning_list: list[DraftWarning]
    method: dict
    followers: int
    reviewed_at: datetime | None
