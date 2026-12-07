from pydantic import BaseModel, Field
from datetime import datetime
from decimal import Decimal
from app.models.SubscriptionModel import SubscriptionPlan, SubscriptionStatus
from app.models.SubscriptionBillingEventModel import BillingEventType


class SubscriptionResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    plan: SubscriptionPlan
    status: SubscriptionStatus
    apple_transaction_id: str
    amount_paid: Decimal
    currency: str
    expires_at: datetime | None
    created_at: datetime


class VerifyApplePayload(BaseModel):
    transaction_id: str = Field(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z_-]+$")
    # Ignored: the product always comes from Apple's signed transaction.
    # Still accepted so older app builds keep working.
    product_id: str | None = Field(default=None, max_length=200)


class AppleWebhookPayload(BaseModel):
    signedPayload: str   # JWT signed by Apple


class BillingEventResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    event_type: BillingEventType
    amount: Decimal
    currency: str
    apple_transaction_id: str | None
    occurred_at: datetime


class PaginatedBillingHistoryResponse(BaseModel):
    events: list[BillingEventResponse]
    total: int
    page: int
    page_size: int
