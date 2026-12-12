from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Shown above the swipe control (LEGAL.md 4, worded for a swipe). Bump the
# version whenever the text changes; confirmations record which one was shown.
DISCLAIMER_VERSION = "2026-12-07"
DISCLAIMER_TEMPLATE = (
    "By swiping to confirm, you are directing the Twin Trades software to send {count} "
    "{orders} to your connected brokerage account."
)
ACKNOWLEDGEMENT_TEXT = (
    "I understand these are market orders, prices can move before they fill, and this "
    "portfolio reflects public filings, not a recommendation."
)


def disclaimer_for(count: int) -> str:
    return DISCLAIMER_TEMPLATE.format(count=count, orders="order" if count == 1 else "orders")


class PreviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["initial_buy", "rebalance", "full_sell", "add_funds", "withdraw"]
    portfolio_id: int | None = None
    rebalance_event_id: int | None = None
    brokerage_connection_id: int | None = None
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)

    @model_validator(mode="after")
    def _fields_for_kind(self):
        if self.kind == "initial_buy":
            # The minimum amount is an admin setting, checked by the service.
            if self.portfolio_id is None or self.brokerage_connection_id is None or self.amount is None:
                raise ValueError("portfolio_id, brokerage_connection_id and amount are required")
        elif self.kind == "rebalance":
            if self.rebalance_event_id is None:
                raise ValueError("rebalance_event_id is required")
        elif self.kind == "full_sell" and self.portfolio_id is None:
            raise ValueError("portfolio_id is required")
        elif self.kind == "add_funds" and (self.portfolio_id is None or self.amount is None):
            raise ValueError("portfolio_id and amount are required")
        return self


class ConfirmPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_token: str = Field(min_length=20, max_length=200)
    acknowledged: bool
    # A one-time sign-in code for a direct brokerage (Fidelity) with no saved
    # authenticator secret, asked for when the confirm answers DIRECT_CODE_REQUIRED.
    direct_code: str | None = Field(default=None, pattern=r"^[0-9]{6,8}$")


class PreviewOrder(BaseModel):
    ticker: str
    action: str
    units: Decimal | None
    notional: Decimal | None
    est_price: Decimal | None
    est_amount: Decimal
    account_label: str
    # The simulated (test) broker: no real money, fills at once. The app paces its fill
    # animation slower; real orders move on only when the brokerage has answered.
    simulated: bool = False
    brokerage_slug: str | None = None     # for the broker's logo


class PreviewCheck(BaseModel):
    ok: bool
    text: str
    # Blocking failures stop the batch; warnings are shown but don't.
    blocking: bool = True
    code: str | None = None


class TradePreviewResponse(BaseModel):
    kind: str
    portfolio_id: int | None
    portfolio_name: str | None
    batch_token: str | None             # None when a blocking check failed
    # The batch's id (with a token): the app polls its receipt while it's placed, to show progress.
    batch_id: int | None = None
    expires_in: int
    orders: list[PreviewOrder]
    checks: list[PreviewCheck]
    dropped: list[dict]
    total_buy: Decimal
    total_sell: Decimal
    disclaimer: str
    acknowledgement: str
    disclaimer_version: str
    # True when an account in this batch can only trade while the user is present
    # (the app must send its device key, unlocked with Face ID, with the confirm).
    needs_device_key: bool = False


class ReceiptOrder(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: str
    action: str
    units: Decimal | None
    notional: Decimal | None
    est_amount: Decimal
    status: str
    reason: str | None


class TradeReceiptResponse(BaseModel):
    batch_id: int
    kind: str
    status: str
    confirmed_at: datetime | None
    orders: list[ReceiptOrder]
    message: str


class TradingSettingsResponse(BaseModel):
    live_trading_enabled: bool
    sim_trading_enabled: bool   # set by an admin; read-only here


class TradingSettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    live_trading_enabled: bool | None = None
