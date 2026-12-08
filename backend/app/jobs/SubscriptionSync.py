from pathlib import Path

from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.helper.JobLock import single_flight
from app.helper.Logger import logger


async def sync_subscriptions() -> None:
    """Daily at midnight UTC: ask Apple about every subscription that is about to expire
    (or should have), in case a server notification was missed. Apple's answer is
    signature-checked like everything else. Skipped until App Store API keys are set."""
    if not (settings.APPLE_KEY_ID and settings.APPLE_ISSUER_ID and Path(settings.APPLE_PRIVATE_KEY_PATH).is_file()):
        logger.info("subscription_sync_skipped", reason="not_configured")
        return
    from app.services.SubscriptionService import SubscriptionService

    async with SessionFactory() as lock_session, single_flight(lock_session, "subscription_sync") as mine:
        if not mine:
            logger.info("subscription_sync_skipped", reason="already_running")
            return
        async with SessionFactory() as session:
            summary = await SubscriptionService(session).reconcile_due()
            await session.commit()
        logger.info("subscription_sync_done", **summary)
