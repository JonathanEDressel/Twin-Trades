from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.helper.Logger import logger


async def check_security_alerts() -> None:
    """Every 5 minutes: email admins about failed-login spikes (SecurityAlertService).
    Single-flight; off when SECURITY_ALERTS_ENABLED is false."""
    if not settings.SECURITY_ALERTS_ENABLED:
        return
    from app.helper.JobLock import single_flight
    from app.services.SecurityAlertService import SecurityAlertService
    async with SessionFactory() as session, single_flight(session, "security_alerts") as mine:
        if not mine:
            return
        try:
            await SecurityAlertService(session).run()
        except Exception as exc:  # a failed check must never take the scheduler down
            logger.error("security_alert_job_failed", error_type=type(exc).__name__)
