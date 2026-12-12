from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.helper.Database import get_session
from app.middleware.AuthMiddleware import get_current_user
from app.middleware.RateLimiters import brokerage_auth_limiter, brokerage_auth_user_limiter
from app.schemas.Brokerage import (
    BrokerageConnectionResponse, OAuthInitiateResponse, OAuthCallbackPayload,
    OAuthInitiatePayload, DirectConsentResponse, DirectLinkPayload, NicknamePayload,
)
from app.services.DirectLoginService import DirectLoginService
from app.controllers.BrokerageDbContext import BrokerageDbContext
from app.services.BrokerageService import BrokerageService
from app.brokerages.Factory import BrokerageFactory

router = APIRouter(prefix="/brokerages", tags=["brokerages"])


@router.get("/available", response_model=list[str])
async def list_available(current_user=Depends(get_current_user)):
    return BrokerageFactory.list_available(current_user)


@router.get("/connections", response_model=list[BrokerageConnectionResponse])
async def list_connections(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await BrokerageDbContext(session).find_by_user(current_user.id)


# ── Generic OAuth flow (OAuth brokerages) ─────────────────────────────────────

@router.post("/oauth/initiate", response_model=OAuthInitiateResponse)
@brokerage_auth_limiter
@brokerage_auth_user_limiter
async def initiate_oauth(request: Request, body: OAuthInitiatePayload, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    svc = BrokerageService(session)
    return await svc.initiate_oauth(current_user, body.brokerage_slug)


@router.post("/oauth/callback", response_model=BrokerageConnectionResponse)
@brokerage_auth_limiter
@brokerage_auth_user_limiter
async def oauth_callback(request: Request, body: OAuthCallbackPayload, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    svc = BrokerageService(session)
    conn = await svc.handle_oauth_callback(current_user.id, body.brokerage_slug, body.code, body.state)
    return conn


@router.patch("/connections/{connection_id}", response_model=BrokerageConnectionResponse)
async def rename_connection(connection_id: int, body: NicknamePayload, current_user=Depends(get_current_user),
                            session: AsyncSession = Depends(get_session)):
    """Give an account a nickname ("Roth IRA"); null or blank clears it."""
    return await BrokerageService(session).rename(current_user.id, connection_id, body.nickname)


@router.delete("/connections/{connection_id}")
async def disconnect(connection_id: int, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    await BrokerageService(session).disconnect(current_user.id, connection_id)
    return {"message": "Brokerage disconnected"}


# ── Direct, user-present connectors (Fidelity) ───────────────────────────────

@router.get("/direct/{broker}/consent", response_model=DirectConsentResponse)
async def direct_consent(broker: str, current_user=Depends(get_current_user)):
    """The notice a user must accept before linking (terms-of-use and lockout risk)."""
    return DirectLoginService.consent(broker)


@router.post("/direct/{broker}/link", response_model=list[BrokerageConnectionResponse])
@brokerage_auth_limiter
@brokerage_auth_user_limiter
async def direct_link(request: Request, broker: str, body: DirectLinkPayload,
                      current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    """Sign in to list the accounts, then keep what signs in (Fidelity's login, Robinhood's
    session tokens) sealed with this phone's device key (X-Device-Key). The recorded
    consent is required. Robinhood may answer 409 DIRECT_CODE_REQUIRED or
    DIRECT_APPROVAL_REQUIRED with `step` and `pending`: call again with both the same
    fields and `pending` (plus `code`)."""
    return await DirectLoginService(session).link(
        current_user, broker, username=body.username, password=body.password,
        totp_secret=body.totp_secret.replace(" ", "").upper() if body.totp_secret else None, code=body.code,
        device_key=request.headers.get("x-device-key"), consented=body.consent,
        consent_version=body.consent_version, pending=body.pending,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
