from pydantic import BaseModel, Field
from datetime import datetime
from decimal import Decimal
from app.models.SubscriptionModel import SubscriptionPlan, SubscriptionStatus, SubscriptionStore
from app.models.SubscriptionBillingEventModel import BillingEventType


class SubscriptionResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    plan: SubscriptionPlan
    status: SubscriptionStatus
    store: SubscriptionStore | None = None          # null for exempt accounts
    apple_transaction_id: str | None = None
    amount_paid: Decimal
    currency: str
    expires_at: datetime | None
    created_at: datetime
    product_id: str | None = None
    portfolio_slots: int | None = None      # null = unlimited


class PlanOption(BaseModel):
    product_id: str
    tier: str
    tier_name: str
    plan: SubscriptionPlan
    price: Decimal
    slots: int | None


class EntitlementResponse(BaseModel):
    active: bool
    tier: str | None
    tier_name: str | None
    slots: int | None          # null = unlimited
    used: int
    over_limit: int            # portfolios to let go of after a downgrade
    exempt: bool
    renews_to_tier: str | None  # a downgrade waiting for the next renewal


class KeepPortfoliosPayload(BaseModel):
    portfolio_ids: list[int] = Field(max_length=500)


class KeepPortfoliosResponse(BaseModel):
    kept: list[int]
    left: list[dict]


class VerifyApplePayload(BaseModel):
    transaction_id: str = Field(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z_-]+$")
    # Ignored: the product always comes from Apple's signed transaction.
    # Still accepted so older app builds keep working.
    product_id: str | None = Field(default=None, max_length=200)


class VerifyGooglePayload(BaseModel):
    purchase_token: str = Field(min_length=1, max_length=4096, pattern=r"^[0-9A-Za-z._:-]+$")
    product_id: str = Field(min_length=1, max_length=200, pattern=r"^[0-9a-z._]+$")


class AccountTokenResponse(BaseModel):
    google_account_id: str         # pass as obfuscatedAccountIdAndroid
    apple_app_account_token: str   # pass as appAccountToken (a UUID)


class AppleWebhookPayload(BaseModel):
    signedPayload: str = Field(min_length=1, max_length=200_000)   # JWS signed by Apple


class BillingEventResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    event_type: BillingEventType
    amount: Decimal
    currency: str
    store: SubscriptionStore | None = None
    apple_transaction_id: str | None = None
    google_order_id: str | None = None
    occurred_at: datetime


class AdminBillingEventResponse(BaseModel):
    """Billing history for the admin dashboard: store transaction and order ids stay
    on the server."""
    model_config = {"from_attributes": True}

    id: int
    event_type: BillingEventType
    amount: Decimal
    currency: str
    store: SubscriptionStore | None = None
    occurred_at: datetime


class AdminBillingHistoryResponse(BaseModel):
    events: list[AdminBillingEventResponse]
    total: int
    page: int
    page_size: int


class PaginatedBillingHistoryResponse(BaseModel):
    events: list[BillingEventResponse]
    total: int
    page: int
    page_size: int
