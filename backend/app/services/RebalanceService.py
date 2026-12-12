from datetime import datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.RebalanceDbContext import RebalanceDbContext
from app.controllers.PortfolioDbContext import PortfolioDbContext
from app.models.TradeModel import RebalanceEvent, RebalanceEventStatus
from app.schemas.Rebalance import PendingRebalanceResponse, RebalanceHoldingDiff, ConfirmRebalanceResponse
from app.helper.ErrorHandler import ConflictError, NotFoundError
import logging

logger = logging.getLogger(__name__)

# How long followers have to review an update. Each review re-prices the
# orders, so a longer window doesn't mean stale prices.
REBALANCE_WINDOW_HOURS = 72


class RebalanceService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.rebalance_db = RebalanceDbContext(session)
        self.portfolio_db = PortfolioDbContext(session)

    async def trigger_rebalance(
        self,
        portfolio_id: int,
        triggered_by_id: int,
        old_holdings_map: dict | None = None,
    ) -> RebalanceEvent | None:
        from app.integrations.ApnsClient import send_push

        holdings = await self.portfolio_db.find_holdings(portfolio_id)
        if not holdings:
            return None

        members = await self.portfolio_db.find_active_members(portfolio_id)
        if not members:
            return None

        # Build per-holding diff so users can review allocation changes before approving.
        old_map: dict[str, Decimal] = (
            {k.upper(): Decimal(str(v)) for k, v in old_holdings_map.items()}
            if old_holdings_map else {}
        )
        new_ticker_set = {h.ticker.upper() for h in holdings}
        event_holdings: list[dict] = []
        for h in holdings:
            ticker = h.ticker.upper()
            old_pct = old_map.get(ticker)
            if old_pct is not None and abs(old_pct - Decimal(str(h.target_pct))) <= Decimal("0.001"):
                # Allocation unchanged — store previous = current so the UI can flag it as unchanged
                prev_pct = h.target_pct
            else:
                prev_pct = old_pct  # None if ticker is new; old value if allocation changed
            event_holdings.append({"ticker": h.ticker, "target_pct": h.target_pct, "previous_target_pct": prev_pct})
        # Record tickers that existed before but were removed from the portfolio
        for ticker, old_pct in old_map.items():
            if ticker not in new_ticker_set:
                event_holdings.append({"ticker": ticker, "target_pct": Decimal("0"), "previous_target_pct": old_pct})

        # A newer update replaces any still open for this portfolio, so nobody can approve
        # trades back to targets that no longer apply.
        from sqlalchemy import update
        await self.session.execute(
            update(RebalanceEvent)
            .where(RebalanceEvent.portfolio_id == portfolio_id,
                   RebalanceEvent.status == RebalanceEventStatus.pending_confirmation)
            .values(status=RebalanceEventStatus.expired)
            .execution_options(synchronize_session=False)
        )

        expires_at = datetime.now(timezone.utc) + timedelta(hours=REBALANCE_WINDOW_HOURS)
        event = await self.rebalance_db.insert_pending_rebalance(
            portfolio_id=portfolio_id,
            triggered_by_id=triggered_by_id,
            expires_at=expires_at,
        )
        await self.rebalance_db.insert_event_holdings(event.id, event_holdings)
        await self.session.commit()

        for member in members:
            try:
                if member.rebalance_confirmation.value == "push" and member.apns_device_token:
                    await send_push(
                        device_token=member.apns_device_token,
                        title="Portfolio update",
                        body="The source data for this portfolio has changed. View the updates to realign your portfolio.",
                        data={"deep_link": event.deep_link},
                    )
            except Exception:
                logger.exception(
                    "Failed to notify user %s for rebalance event %s", member.id, event.id
                )

        return event

    async def list_pending(self, user_id: int) -> list[PendingRebalanceResponse]:
        events = await self.rebalance_db.find_pending_for_user(user_id)
        result = []
        for event in events:
            holdings = await self.rebalance_db.find_event_holdings(event.id)
            result.append(PendingRebalanceResponse(
                id=event.id,
                portfolio_id=event.portfolio_id,
                deep_link=event.deep_link,
                expires_at=event.expires_at,
                holdings=[
                    RebalanceHoldingDiff(
                        ticker=h.ticker,
                        new_target_pct=h.target_pct if h.target_pct else None,
                        previous_target_pct=h.previous_target_pct,
                    )
                    for h in holdings
                ],
                created_at=event.created_at,
            ))
        return result

    async def reject(self, event_id: int, user_id: int) -> ConfirmRebalanceResponse:
        event = await self.rebalance_db.find_by_id(event_id)
        if event is None or event.status != RebalanceEventStatus.pending_confirmation:
            raise NotFoundError("Rebalance not found or no longer pending")
        membership = await self.portfolio_db.find_user_portfolio(user_id, event.portfolio_id)
        if membership is None:
            # Same answer as a missing event, so ids can't be probed for pending updates.
            raise NotFoundError("Rebalance not found or no longer pending")
        existing = await self.rebalance_db.find_user_decision(user_id, event_id)
        if existing is not None and existing.decision == "confirmed":
            raise ConflictError("You already approved this update")
        await self.rebalance_db.insert_user_decision(user_id, event_id, "ignored")
        await self.session.commit()
        return ConfirmRebalanceResponse(
            event_id=event_id,
            status="ignored",
            message="Rebalance ignored.",
        )

    async def expire_pending(self) -> int:
        """Mark pending updates past their window as expired. The shared event
        status is only ever changed here, never by one user's trades."""
        from sqlalchemy import update
        result = await self.session.execute(
            update(RebalanceEvent)
            .where(
                RebalanceEvent.status == RebalanceEventStatus.pending_confirmation,
                RebalanceEvent.expires_at < datetime.now(timezone.utc),
            )
            .values(status=RebalanceEventStatus.expired)
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        return result.rowcount or 0
