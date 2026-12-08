from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime
from app.helper.Database import get_session
from app.middleware.AuthMiddleware import get_current_user, get_step_up, StepUpContext
from app.middleware.RateLimiters import trade_limiter
from app.schemas.TradeBatch import ConfirmPayload, PreviewPayload, TradePreviewResponse, TradeReceiptResponse
from app.services.TradeBatchService import TradeBatchService
from app.models.TradeModel import TradeAction, TradeStatus
from app.schemas.Trade import TradeHistoryResponse
from app.services.TradeService import TradeService

router = APIRouter(prefix="/trades", tags=["trades"])


@router.get("/history", response_model=TradeHistoryResponse)
async def get_my_trades(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    ticker: str | None = Query(None),
    action: TradeAction | None = Query(None),
    status: TradeStatus | None = Query(None),
    created_after: datetime | None = Query(None),
    created_before: datetime | None = Query(None),
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    filters = {
        k: v for k, v in {
            "ticker": ticker,
            "action": action,
            "status": status,
            "created_after": created_after,
            "created_before": created_before,
        }.items() if v is not None
    }

    trades, total = await TradeService(session).get_history(
        user_id=current_user.id,
        page=page,
        page_size=page_size,
        **filters,
    )

    return TradeHistoryResponse(trades=trades, total=total, page=page, page_size=page_size)


@router.post("/preview", response_model=TradePreviewResponse)
async def preview_trades(
    body: PreviewPayload,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """The exact orders a swipe would send, the safety checks, and a single-use
    token (valid 2 minutes) to confirm them with. Places nothing."""
    service = TradeBatchService(session)
    if body.kind == "initial_buy":
        return await service.preview_initial_buy(
            current_user, body.portfolio_id, body.brokerage_connection_id, body.amount
        )
    if body.kind == "rebalance":
        return await service.preview_rebalance(current_user, body.rebalance_event_id)
    if body.kind == "add_funds":
        return await service.preview_add(current_user, body.portfolio_id, body.brokerage_connection_id, body.amount)
    if body.kind == "withdraw":
        return await service.preview_withdraw(current_user, body.portfolio_id, body.brokerage_connection_id,
                                              body.amount)
    return await service.preview_full_sell(current_user, body.portfolio_id)


@router.post("/confirm", response_model=TradeReceiptResponse)
@trade_limiter
async def confirm_trades(
    request: Request,
    body: ConfirmPayload,
    step_up: StepUpContext = Depends(get_step_up),
    session: AsyncSession = Depends(get_session),
):
    """The swipe. Needs the preview's token, a fresh step-up token
    (X-Step-Up-Token) and the acknowledgement. Places exactly the previewed orders."""
    return await TradeBatchService(session).confirm(
        step_up.user,
        session_id=step_up.session_id,
        step_up_jti=step_up.jti,
        batch_token=body.batch_token,
        acknowledged=body.acknowledged,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        # The phone's device key (after Face ID), only for user-present accounts.
        device_key=request.headers.get("x-device-key"),
        direct_code=body.direct_code,
    )


@router.get("/batches/{batch_id}", response_model=TradeReceiptResponse)
async def get_receipt(
    batch_id: int,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await TradeBatchService(session).receipt(current_user.id, batch_id)
