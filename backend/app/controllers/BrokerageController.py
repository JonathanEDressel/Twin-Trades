from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.helper.Database import get_session
from app.middleware.AuthMiddleware import get_current_user, require_step_up
from app.middleware.RateLimiters import brokerage_auth_limiter
from app.schemas.Brokerage import (
    BrokerageConnectionResponse, OAuthInitiateResponse, OAuthCallbackPayload,
    OAuthInitiatePayload, SnapTradePortalResponse, AccountBalanceResponse, PositionResponse,
)
from app.controllers.BrokerageDbContext import BrokerageDbContext
from app.services.BrokerageService import BrokerageService
from app.services.SnapTradeService import SnapTradeService
from app.brokerages.Factory import BrokerageFactory

router = APIRouter(prefix="/brokerages", tags=["brokerages"])


@router.get("/available", response_model=list[str])
async def list_available(current_user=Depends(get_current_user)):
    return BrokerageFactory.list_available(role=current_user.role.value)


@router.get("/connections", response_model=list[BrokerageConnectionResponse])
async def list_connections(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await BrokerageDbContext(session).find_by_user(current_user.id)


# ── Generic OAuth flow (used by OAuth brokerages — SnapTrade uses the portal) ──

@router.post("/oauth/initiate", response_model=OAuthInitiateResponse)
@brokerage_auth_limiter
async def initiate_oauth(request: Request, body: OAuthInitiatePayload, current_user=Depends(require_step_up), session: AsyncSession = Depends(get_session)):
    svc = BrokerageService(session)
    return await svc.initiate_oauth(current_user, body.brokerage_slug)


@router.post("/oauth/callback", response_model=BrokerageConnectionResponse)
async def oauth_callback(body: OAuthCallbackPayload, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    svc = BrokerageService(session)
    conn = await svc.handle_oauth_callback(current_user.id, body.brokerage_slug, body.code, body.state)
    return conn


@router.delete("/connections/{connection_id}")
async def disconnect(connection_id: int, current_user=Depends(require_step_up), session: AsyncSession = Depends(get_session)):
    await BrokerageService(session).disconnect(current_user.id, connection_id)
    return {"message": "Brokerage disconnected"}


# ── SnapTrade hosted connection portal flow ───────────────────────────────────

@router.post("/snaptrade/portal", response_model=SnapTradePortalResponse)
@brokerage_auth_limiter
async def snaptrade_portal(request: Request, current_user=Depends(require_step_up), session: AsyncSession = Depends(get_session)):
    return await SnapTradeService(session).get_connection_portal(current_user)


@router.post("/snaptrade/connections/{connection_id}/enable-trading", response_model=SnapTradePortalResponse)
@brokerage_auth_limiter
async def snaptrade_enable_trading(request: Request, connection_id: int, current_user=Depends(require_step_up),
                                   session: AsyncSession = Depends(get_session)):
    """Re-authorise a read-only account with trading access (step-up required)."""
    return await SnapTradeService(session).enable_trading_portal(current_user, connection_id)


@router.post("/snaptrade/accounts/sync", response_model=list[BrokerageConnectionResponse])
async def snaptrade_sync_accounts(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await SnapTradeService(session).sync_accounts(current_user)


@router.get("/connections/{connection_id}/balance", response_model=AccountBalanceResponse)
async def get_balance(connection_id: int, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    cash = await SnapTradeService(session).get_balance(current_user, connection_id)
    return AccountBalanceResponse(connection_id=connection_id, available_cash=cash)


@router.get("/connections/{connection_id}/positions", response_model=list[PositionResponse])
async def get_positions(connection_id: int, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    positions = await SnapTradeService(session).get_positions(current_user, connection_id)
    return [PositionResponse(**p) for p in positions]
