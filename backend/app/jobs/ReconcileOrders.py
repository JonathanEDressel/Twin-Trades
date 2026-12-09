"""Keep trades in step with the broker.

* submitted orders: ask the broker for their status; record fills (and update
  the copy's positions) or cancellations;
* submitting orders older than 10 minutes: the app stopped between writing the
  trade and hearing back from the broker. Never re-sent automatically (it may
  have gone through); marked for the user to check at their brokerage;
* deferred buys of confirmed batches: try again once sale proceeds settle (not in
  user-present accounts, which wait for the user's next approval there);
* batches left confirmed or executing by a crash: their unsent orders are failed,
  so they stop holding cash back and get a final status.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, select

from app.helper.Database import SessionFactory
from app.helper.Logger import logger
from app.models.OrderModel import BatchOrderStatus, TradeBatch, TradeBatchOrder, TradeBatchStatus
from app.models.TradeModel import Trade, TradeStatus
from app.services.OrderGateway import OrderGateway

STUCK_AFTER = timedelta(minutes=10)
# A confirm places its orders within the request; anything older never ran.
ABANDONED_AFTER = timedelta(minutes=30)


async def reconcile_orders() -> None:
    from app.helper.JobLock import single_flight
    async with SessionFactory() as session:
        async with single_flight(session, "reconcile_orders") as mine:
            if mine:
                await run_reconciliation(session)


async def run_reconciliation(session) -> dict:
    gateway = OrderGateway(session)
    counts = {"checked": 0, "stuck": 0, "retried": 0, "abandoned": 0}

    # Ids, not rows: a rollback after one failure expires every loaded row.
    submitted = (await session.execute(
        select(Trade.id).where(Trade.status == TradeStatus.submitted, Trade.broker_order_id.is_not(None)).limit(500)
    )).scalars().all()
    for trade_id in submitted:
        try:
            trade = await session.get(Trade, trade_id, populate_existing=True)
            if trade is None or trade.status != TradeStatus.submitted:
                continue
            await gateway.reconcile_trade(trade)
            counts["checked"] += 1
        except Exception as exc:
            await session.rollback()
            logger.warning("reconcile_failed", trade_id=trade_id, error=type(exc).__name__)

    cutoff = datetime.now(timezone.utc) - STUCK_AFTER
    stuck = (await session.execute(
        select(Trade).where(Trade.status == TradeStatus.submitting, Trade.created_at < cutoff).limit(500)
    )).scalars().all()
    for trade in stuck:
        trade.status = TradeStatus.failed
        trade.error_message = "outcome_unknown_check_brokerage"
        order = (await session.execute(
            select(TradeBatchOrder).where(TradeBatchOrder.trade_id == trade.id)
        )).scalar_one_or_none()
        if order is not None:
            order.status = BatchOrderStatus.failed
            order.block_reason = "outcome_unknown"
        counts["stuck"] += 1
    await session.commit()

    abandoned = (await session.execute(
        select(TradeBatch.id).where(
            TradeBatch.status.in_((TradeBatchStatus.confirmed, TradeBatchStatus.executing)),
            TradeBatch.confirmed_at < datetime.now(timezone.utc) - ABANDONED_AFTER,
        ).limit(200)
    )).scalars().all()
    for batch_id in abandoned:
        batch = await session.get(TradeBatch, batch_id, populate_existing=True)
        unsent = (await session.execute(
            select(TradeBatchOrder).where(TradeBatchOrder.batch_id == batch_id,
                                          TradeBatchOrder.status == BatchOrderStatus.planned)
        )).scalars().all()
        for order in unsent:
            order.status = BatchOrderStatus.failed
            order.block_reason = "not_placed"
        await gateway._finish(batch)
        counts["abandoned"] += 1
    await session.commit()

    # Only batches with buys still waiting: finished partial batches are never looked at again.
    batch_ids = (await session.execute(
        select(TradeBatch.id).where(
            TradeBatch.status == TradeBatchStatus.partial,
            exists().where(TradeBatchOrder.batch_id == TradeBatch.id,
                           TradeBatchOrder.status == BatchOrderStatus.deferred),
        ).order_by(TradeBatch.id).limit(200)
    )).scalars().all()
    for batch_id in batch_ids:
        try:
            await gateway.retry_deferred(batch_id)
            counts["retried"] += 1
        except Exception as exc:
            await session.rollback()
            logger.warning("deferred_retry_failed", batch_id=batch_id, error=type(exc).__name__)
    if any(counts.values()):
        logger.info("reconciled_orders", **counts)
    return counts
