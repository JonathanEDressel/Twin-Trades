from datetime import datetime, timezone

from sqlalchemy import update

from app.helper.Database import SessionFactory
from app.helper.Logger import logger
from app.models.OrderModel import TradeBatch, TradeBatchStatus
from app.services.RebalanceService import RebalanceService


async def expire_pending_rebalances() -> None:
    """Expire portfolio updates past their review window, and trade reviews
    (previews) nobody confirmed in time."""
    from app.helper.JobLock import single_flight
    async with SessionFactory() as session, single_flight(session, "expire_pending") as mine:
        if not mine:
            return
        expired_events = await RebalanceService(session).expire_pending()
        result = await session.execute(
            update(TradeBatch)
            .where(TradeBatch.status == TradeBatchStatus.previewed,
                   TradeBatch.expires_at < datetime.now(timezone.utc))
            .values(status=TradeBatchStatus.expired)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        logger.info("expired_pending", rebalance_events=expired_events, previews=result.rowcount or 0)
