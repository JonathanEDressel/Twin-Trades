from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from datetime import datetime, timezone
from app.models.TradeModel import RebalanceEvent, RebalanceEventHolding, RebalanceEventStatus, UserRebalanceDecision
from app.models.PortfolioModel import UserPortfolio


class RebalanceDbContext:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_pending_for_user(self, user_id: int) -> list[RebalanceEvent]:
        already_decided = (
            select(UserRebalanceDecision.id)
            .where(
                UserRebalanceDecision.user_id == user_id,
                UserRebalanceDecision.event_id == RebalanceEvent.id,
            )
            .correlate(RebalanceEvent)
            .exists()
        )
        result = await self.session.execute(
            # One row per event, however many accounts copy the portfolio.
            select(RebalanceEvent)
            .where(
                RebalanceEvent.portfolio_id.in_(
                    select(UserPortfolio.portfolio_id).where(
                        UserPortfolio.user_id == user_id,
                        UserPortfolio.left_at.is_(None),
                    )
                ),
                RebalanceEvent.status == RebalanceEventStatus.pending_confirmation,
                RebalanceEvent.expires_at > datetime.now(timezone.utc),
                ~already_decided,
            )
        )
        return list(result.scalars().all())

    async def find_by_id(self, event_id: int) -> RebalanceEvent | None:
        result = await self.session.execute(
            select(RebalanceEvent).where(RebalanceEvent.id == event_id)
        )
        return result.scalar_one_or_none()

    async def find_event_holdings(self, event_id: int) -> list[RebalanceEventHolding]:
        result = await self.session.execute(
            select(RebalanceEventHolding).where(RebalanceEventHolding.event_id == event_id)
        )
        return list(result.scalars().all())

    async def insert_pending_rebalance(
        self, portfolio_id: int, triggered_by_id: int, expires_at: datetime
    ) -> RebalanceEvent:
        event = RebalanceEvent(
            portfolio_id=portfolio_id,
            triggered_by_id=triggered_by_id,
            status=RebalanceEventStatus.pending_confirmation,
            expires_at=expires_at,
        )
        self.session.add(event)
        await self.session.flush()  # populate auto-generated id
        event.deep_link = f"twintrades://rebalance/{event.id}"
        return event

    async def set_status(self, event_id: int, status: RebalanceEventStatus, confirmed_at: datetime | None = None) -> None:
        values: dict = {"status": status}
        if confirmed_at is not None:
            values["confirmed_at"] = confirmed_at
        await self.session.execute(
            update(RebalanceEvent)
            .where(RebalanceEvent.id == event_id)
            .values(**values)
        )

    async def find_expired_pending(self) -> list[RebalanceEvent]:
        # Return all events with status = "pending_confirmation" and expires_at < now().
        # Called by the PendingRebalances cron job every 30 minutes.
        pass

    async def insert_rebalance_event(self, portfolio_id: int, triggered_by_id: int | None) -> RebalanceEvent:
        # Insert a confirmed rebalance event (status = "confirmed") that skips the user confirmation step.
        # Used internally when the admin force-triggers a rebalance without user approval.
        pass

    async def insert_event_holdings(self, event_id: int, holdings: list[dict]) -> None:
        for h in holdings:
            self.session.add(RebalanceEventHolding(
                event_id=event_id,
                ticker=h["ticker"],
                target_pct=h["target_pct"],
                previous_target_pct=h.get("previous_target_pct"),
            ))
        await self.session.flush()

    async def find_user_decision(self, user_id: int, event_id: int) -> UserRebalanceDecision | None:
        result = await self.session.execute(
            select(UserRebalanceDecision).where(
                UserRebalanceDecision.user_id == user_id,
                UserRebalanceDecision.event_id == event_id,
            )
        )
        return result.scalar_one_or_none()

    async def insert_user_decision(self, user_id: int, event_id: int, decision: str) -> None:
        """Upsert a per-user decision. Safe to call multiple times (e.g. snooze then confirm)."""
        existing = await self.find_user_decision(user_id, event_id)
        if existing is not None:
            existing.decision = decision
            existing.decided_at = datetime.now(timezone.utc)
        else:
            self.session.add(UserRebalanceDecision(
                user_id=user_id,
                event_id=event_id,
                decision=decision,
                decided_at=datetime.now(timezone.utc),
            ))
        await self.session.flush()
