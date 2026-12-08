from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.helper.JobLock import single_flight
from app.helper.Logger import logger


async def sync_portfolio_returns(force: bool = False) -> None:
    """Daily: refresh price histories, then recompute every portfolio's hypothetical
    performance against SPY (app/services/PerformanceService.py). One worker at a time;
    off unless PERFORMANCE_SYNC_ENABLED (or an admin forces it)."""
    if not (settings.PERFORMANCE_SYNC_ENABLED or force):
        return
    from app.services.PerformanceService import PerformanceService

    async with SessionFactory() as lock_session, single_flight(lock_session, "performance_sync") as mine:
        if not mine:
            logger.info("performance_sync_skipped", reason="already_running")
            return
        async with SessionFactory() as session:
            summary = await PerformanceService(session).run()
        logger.info("performance_sync_done", **summary)
