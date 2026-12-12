from pathlib import Path

from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.helper.JobLock import single_flight
from app.helper.Logger import logger


def _apple_configured() -> bool:
    return bool(settings.APPLE_KEY_ID and settings.APPLE_ISSUER_ID and Path(settings.APPLE_PRIVATE_KEY_PATH).is_file())


async def sync_subscriptions() -> None:
    """Daily at midnight UTC: ask each store about every subscription that is about to
    expire (or should have), in case a notification was missed, and acknowledge any
    Google purchase still waiting. Each store runs only once its keys are set, so a
    store that isn't configured never holds up the other."""
    from app.integrations import GooglePlayClient
    apple, google = _apple_configured(), GooglePlayClient.configured()
    if not (apple or google):
        logger.info("subscription_sync_skipped", reason="not_configured")
        return
    from app.services.SubscriptionService import SubscriptionService

    async with SessionFactory() as lock_session, single_flight(lock_session, "subscription_sync") as mine:
        if not mine:
            logger.info("subscription_sync_skipped", reason="already_running")
            return
        if apple:
            async with SessionFactory() as session:
                service = SubscriptionService(session)
                summary = await service.reconcile_due()
                summary.update(await service.reconcile_apple_lifetime())
                await session.commit()
            logger.info("subscription_sync_done", store="apple", **summary)
        if google:
            async with SessionFactory() as session:
                summary = await SubscriptionService(session).reconcile_google_due()
                await session.commit()
            logger.info("subscription_sync_done", store="google", **summary)
