from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.helper.JobLock import single_flight
from app.helper.Logger import logger


async def fetch_congress(force: bool = False) -> None:
    """New disclosures -> re-estimated trackers -> drafts for admins to review.
    Runs on one worker at a time; `force` runs it even when the schedule is off
    (an admin asked)."""
    if not (settings.CONGRESS_FETCH_ENABLED or force):
        return
    from app.services.CongressService import CongressFetcher, TrackerService, sync_photos

    async with SessionFactory() as lock_session, single_flight(lock_session, "congress_fetch") as mine:
        if not mine:
            logger.info("congress_fetch_skipped", reason="already_running")
            return
        async with SessionFactory() as session:
            summary = await CongressFetcher(session).run()
            drafts = await TrackerService(session).refresh_all()
            photos = await sync_photos(session)
        logger.info("congress_fetch_done", drafts=drafts, photos=photos,
                    failed=summary.get("failed", 0), complete=summary.get("complete"))
