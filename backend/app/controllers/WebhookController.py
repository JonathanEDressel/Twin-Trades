from fastapi import APIRouter, Body, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.middleware.RateLimiters import api_limiter, webhook_limiter
from app.services.GooglePlayService import verify_pubsub_push
from app.schemas.Subscription import AppleWebhookPayload
from app.services.SubscriptionService import SubscriptionService

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/apple")
@api_limiter
async def apple_notifications(request: Request, body: AppleWebhookPayload, session: AsyncSession = Depends(get_session)):
    """App Store Server Notifications V2. The signed payload is verified against Apple's
    root certificates before anything in it is used; a bad signature gets a 400 (Apple
    retries), and a replayed notification is acknowledged without being applied again."""
    outcome = await SubscriptionService(session).handle_apple_notification(body.signedPayload)
    await session.commit()
    return {"status": "ok", "outcome": outcome}


@router.post("/google")
@webhook_limiter
async def google_notifications(
    request: Request,
    body: dict = Body(...),
    authorization: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    """Google Play real-time developer notifications, pushed by Pub/Sub. The push's
    OIDC token is verified first (401 otherwise; fails closed when not configured).
    The purchase is then fetched from Google again; nothing in the message is trusted.
    Any 2xx acknowledges the message; a 503 (Google unreachable) makes Pub/Sub retry."""
    await verify_pubsub_push(authorization)
    service = SubscriptionService(session)
    outcome = await service.handle_google_notification(body)
    await session.commit()
    if await service.finish_pending():
        await session.commit()
    return {"status": "ok", "outcome": outcome}
