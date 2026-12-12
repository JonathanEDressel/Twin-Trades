"""Admin operations views: trade batches, system health and brokerage connections.

Read-only and aggregate. Users appear by id and username only (never email), brokerage
accounts by the stored masked last-4 only, and failures by their reason code (no broker
text, which can hold personal data).
"""
from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel


class AdminUserRef(BaseModel):
    id: int
    username: Optional[str] = None


# ── Trade batches ────────────────────────────────────────────────────────────

class AdminBatchSummary(BaseModel):
    id: int
    kind: str
    status: str
    user: AdminUserRef
    portfolio_id: Optional[int] = None
    portfolio_name: Optional[str] = None
    brokerage_slug: Optional[str] = None
    amount: Optional[Decimal] = None
    order_count: int
    problem_count: int            # orders that failed or were blocked
    created_at: datetime
    confirmed_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class PaginatedAdminBatches(BaseModel):
    batches: list[AdminBatchSummary]
    total: int
    page: int
    page_size: int


class AdminBatchOrder(BaseModel):
    id: int
    seq: int
    ticker: str
    action: str
    units: Optional[Decimal] = None
    notional: Optional[Decimal] = None
    est_amount: Decimal
    status: str
    block_reason: Optional[str] = None
    brokerage_slug: Optional[str] = None
    trade_status: Optional[str] = None
    trade_error: Optional[str] = None       # a reason code or exception type, never broker text
    filled_units: Optional[Decimal] = None
    filled_price: Optional[Decimal] = None


class AdminBatchDetail(AdminBatchSummary):
    expires_at: datetime
    orders: list[AdminBatchOrder]


class CountRow(BaseModel):
    key: str
    count: int


class AdminTradeSummary(BaseModel):
    days: int
    batches_by_status: list[CountRow]
    problems_by_reason: list[CountRow]
    trades_by_status: list[CountRow]


# ── System health ────────────────────────────────────────────────────────────

class FeatureSwitch(BaseModel):
    key: str
    label: str
    enabled: bool


class JobInfo(BaseModel):
    id: str
    label: str
    enabled: bool
    next_run_at: Optional[datetime] = None
    last_run_at: Optional[datetime] = None
    last_error: Optional[str] = None


class SystemCounts(BaseModel):
    users: int
    active_users: int
    active_subscriptions: int
    portfolios: int
    public_portfolios: int
    open_drafts: int
    pending_rebalances: int
    trades_last_24h: int
    failed_trades_last_24h: int
    active_connections: int


class AdminSystemResponse(BaseModel):
    env: str
    server_time: datetime
    database_ok: bool
    price_provider: str
    switches: list[FeatureSwitch]
    jobs: list[JobInfo]
    counts: SystemCounts
    performance_portfolios: int
    performance_last_computed_at: Optional[datetime] = None
    price_symbols: int
    prices_last_fetched_at: Optional[datetime] = None


# ── Brokerage connections ────────────────────────────────────────────────────

class BrokerageSlugStats(BaseModel):
    brokerage_slug: str
    active: int
    disconnected: int
    users: int
    trade_enabled: int


class AdminConnectionRow(BaseModel):
    id: int
    brokerage_slug: str
    brokerage_name: Optional[str] = None
    account_number_masked: Optional[str] = None
    user: AdminUserRef
    is_active: bool
    can_trade: Optional[bool] = None
    created_at: datetime
    revoked_at: Optional[datetime] = None


class AdminBrokeragesResponse(BaseModel):
    by_brokerage: list[BrokerageSlugStats]
    recent: list[AdminConnectionRow]


# ── Rebalances ───────────────────────────────────────────────────────────────

class AdminRebalanceChange(BaseModel):
    ticker: str
    target_pct: Decimal
    previous_target_pct: Optional[Decimal] = None


class AdminRebalanceRow(BaseModel):
    id: int
    portfolio_id: int
    portfolio_name: Optional[str] = None
    status: str
    triggered_by: Optional[str] = None     # the admin's username
    created_at: datetime
    expires_at: datetime
    followers: int                          # users following when it was sent
    approved: int
    skipped: int
    waiting: int                            # no answer yet (or never, once closed)
    traded: int                             # approved with orders sent
    changes: list[AdminRebalanceChange]


class PaginatedAdminRebalances(BaseModel):
    events: list[AdminRebalanceRow]
    total: int
    page: int
    page_size: int


# ── Subscriptions ────────────────────────────────────────────────────────────

class AdminSubscriptionRow(BaseModel):
    id: int
    user: AdminUserRef
    store: str = "apple"                    # apple | google
    plan: str
    product_id: Optional[str] = None
    status: str
    amount_paid: Decimal
    expires_at: Optional[datetime] = None
    renews_to_product_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class AdminAppleNotice(BaseModel):
    """A store notification (Apple or Google; the name is kept for older clients)."""
    store: str = "apple"
    notification_type: str
    subtype: Optional[str] = None
    outcome: str
    received_at: datetime
    user: Optional[AdminUserRef] = None


class AdminSubscriptionsResponse(BaseModel):
    by_status: dict[str, int]
    by_plan: dict[str, int]                 # paying now (active, grace, or cancelled but not lapsed)
    by_store: dict[str, int] = {}           # paying now, per store
    exempt_users: int
    renewing_soon: int                      # monthly/annual ending within 7 days
    subscriptions: list[AdminSubscriptionRow]
    total: int
    page: int
    page_size: int
    notices: list[AdminAppleNotice]
