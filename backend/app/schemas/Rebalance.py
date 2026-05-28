from pydantic import BaseModel
from datetime import datetime
from decimal import Decimal


class RebalanceHoldingDiff(BaseModel):
    """Allocation diff for a single ticker shown to users before they approve a rebalance.

    ``new_target_pct``      - target allocation after the rebalance; None means the ticker was removed.
    ``previous_target_pct`` - target allocation before the rebalance; None means the ticker is newly added.
    """
    ticker: str
    new_target_pct: Decimal | None
    previous_target_pct: Decimal | None


class PendingRebalanceResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    portfolio_id: int
    deep_link: str | None
    expires_at: datetime
    holdings: list[RebalanceHoldingDiff] = []
    created_at: datetime


class ConfirmRebalanceResponse(BaseModel):
    event_id: int
    status: str
    message: str
