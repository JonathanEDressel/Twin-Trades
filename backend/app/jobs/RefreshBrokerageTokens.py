from app.helper.Database import SessionFactory
from app.helper.Logger import logger


async def refresh_expiring_tokens() -> None:
    """Refresh OAuth tokens that expire within the hour. A failed refresh is logged and
    skipped (BrokerageService.refresh_expiring_tokens); it never aborts the run.
    Direct brokers (Robinhood, Fidelity) have no stored OAuth tokens and aren't touched."""
    from app.helper.JobLock import single_flight
    from app.services.BrokerageService import BrokerageService
    async with SessionFactory() as session, single_flight(session, "refresh_brokerage_tokens") as mine:
        if not mine:
            return
        refreshed = await BrokerageService(session).refresh_expiring_tokens()
        logger.info("brokerage_tokens_refreshed", count=refreshed)
