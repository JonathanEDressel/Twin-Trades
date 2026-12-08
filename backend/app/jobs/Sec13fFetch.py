from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.helper.JobLock import single_flight
from app.helper.Logger import logger


async def fetch_13f(force: bool = False) -> None:
    """Latest 13F for every tracked fund -> re-estimated fund trackers -> drafts for admins.
    One worker at a time; `force` runs it even when the schedule is off (an admin asked)."""
    if not (settings.SEC13F_FETCH_ENABLED or force):
        return
    if not settings.SEC_USER_AGENT:
        logger.warning("sec13f_fetch_skipped", reason="no_user_agent")
        return
    from app.models.PortfolioModel import PortfolioSource
    from app.services.CongressService import TrackerService
    from app.services.Sec13fService import Sec13fFetcher, Sec13fService

    async with SessionFactory() as lock_session, single_flight(lock_session, "sec13f_fetch") as mine:
        if not mine:
            logger.info("sec13f_fetch_skipped", reason="already_running")
            return
        async with SessionFactory() as session:
            ciks = await Sec13fService(session).tracked_ciks()
            summary = await Sec13fFetcher(session).run(ciks) if ciks else {}
            drafts = await TrackerService(session).refresh_all(PortfolioSource.sec13f)
        logger.info("sec13f_fetch_done", drafts=drafts, filings=summary.get("filings", 0),
                    failed=summary.get("failed", 0), mapped=summary.get("mapped", 0))
