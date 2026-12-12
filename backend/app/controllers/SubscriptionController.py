from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from decimal import Decimal
from datetime import datetime, timezone
from app.helper.Database import get_session
from app.middleware.AuthMiddleware import get_current_user
import uuid
from app.middleware.RateLimiters import (
    apple_verify_limiter, apple_verify_user_limiter, google_verify_limiter, google_verify_user_limiter,
)
from app.helper import Plans
from app.schemas.Subscription import (
    SubscriptionResponse, VerifyApplePayload, VerifyGooglePayload, AccountTokenResponse, BillingEventResponse, PaginatedBillingHistoryResponse,
    PlanOption, EntitlementResponse, KeepPortfoliosPayload, KeepPortfoliosResponse,
)
from app.services.EntitlementService import EntitlementService
from app.controllers.SubscriptionDbContext import SubscriptionDbContext
from app.models.SubscriptionModel import SubscriptionPlan, SubscriptionStatus
from app.services.SubscriptionService import SubscriptionService

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])


@router.get("/status", response_model=SubscriptionResponse | None)
async def get_status(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    if current_user.subscription_exempt:
        return SubscriptionResponse(
            id=0,
            plan=SubscriptionPlan.lifetime,
            status=SubscriptionStatus.active,
            store=None,
            apple_transaction_id=None,
            amount_paid=Decimal("0"),
            currency="USD",
            expires_at=None,
            created_at=datetime.now(timezone.utc),
        )
    return await SubscriptionDbContext(session).find_active_for_user(current_user.id)


@router.get("/plans", response_model=list[PlanOption])
async def plans(current_user=Depends(get_current_user)):
    """The tiers on sale and how many portfolios each covers."""
    return Plans.catalogue()


@router.get("/entitlement", response_model=EntitlementResponse)
async def entitlement(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    """How many portfolios the user's plan covers and how many they follow."""
    return await EntitlementService(session).summary(current_user)


@router.post("/keep", response_model=KeepPortfoliosResponse)
async def keep_portfolios(
    body: KeepPortfoliosPayload,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """After a downgrade: keep these portfolios and stop following the rest. Nothing is
    sold; the shares stay in the brokerage account."""
    result = await EntitlementService(session).keep(current_user, body.portfolio_ids)
    await session.commit()
    return result


@router.post("/verify-apple", response_model=SubscriptionResponse)
@apple_verify_limiter
@apple_verify_user_limiter
async def verify_apple(
    request: Request,
    body: VerifyApplePayload,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    service = SubscriptionService(session)
    subscription = await service.verify_apple_transaction(current_user.id, body.transaction_id, body.product_id)
    await session.commit()
    if await service.finish_pending():     # a lifetime purchase ends renewing Google subscriptions
        await session.commit()
    return subscription


@router.post("/verify-google", response_model=SubscriptionResponse)
@google_verify_limiter
@google_verify_user_limiter
async def verify_google(
    request: Request,
    body: VerifyGooglePayload,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Record a Google Play purchase (Google is asked; nothing from the app is trusted
    but the token), then acknowledge it with Google once it is stored."""
    service = SubscriptionService(session)
    subscription = await service.verify_google_purchase(current_user.id, body.purchase_token, body.product_id)
    await session.commit()
    if await service.finish_pending():
        await session.commit()
    return subscription


@router.get("/account-token", response_model=AccountTokenResponse)
async def account_token(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    """The id the app passes to Apple/Google with a purchase, tying it to this account."""
    token = await SubscriptionService(session).account_token(current_user.id)
    await session.commit()
    return AccountTokenResponse(google_account_id=token, apple_app_account_token=str(uuid.UUID(hex=token)))


@router.post("/cancel", response_model=SubscriptionResponse)
async def cancel_subscription(
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if current_user.subscription_exempt:
        from app.helper.ErrorHandler import NotFoundError
        raise NotFoundError("Exempt accounts do not have a cancellable subscription")
    subscription = await SubscriptionService(session).cancel(current_user.id)
    await session.commit()
    return subscription


@router.get("/billing-history", response_model=PaginatedBillingHistoryResponse)
async def billing_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    events, total = await SubscriptionDbContext(session).get_billing_history(
        current_user.id, page, page_size
    )
    return PaginatedBillingHistoryResponse(
        events=[BillingEventResponse.model_validate(e) for e in events],
        total=total,
        page=page,
        page_size=page_size,
    )
