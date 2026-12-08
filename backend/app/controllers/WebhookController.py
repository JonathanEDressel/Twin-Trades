from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.middleware.RateLimiters import api_limiter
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
