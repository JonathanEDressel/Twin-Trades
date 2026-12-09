"""What a user's subscription lets them do (plan 3.3): how many portfolios they can follow.

A slot is one portfolio followed, however many brokerage accounts copy it. Exempt users
and the Unlimited tier have no limit.

After a downgrade a user can follow more portfolios than their plan covers. Nothing is
sold or left for them: they choose which portfolios to keep (`keep`). Until they do, they
can't start a new portfolio or add money; rebalances, withdrawals, selling and leaving
keep working so they can always get out.
"""
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.SubscriptionDbContext import SubscriptionDbContext
from app.helper import Plans
from app.helper.ErrorHandler import AppError, BadRequestError, ForbiddenError
from app.models.PortfolioModel import Portfolio, UserPortfolio


class EntitlementService:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def followed(self, user_id: int) -> list[int]:
        rows = (await self.session.execute(
            select(UserPortfolio.portfolio_id)
            .where(UserPortfolio.user_id == user_id, UserPortfolio.left_at.is_(None))
            .distinct()
        )).scalars().all()
        return sorted(rows)

    async def summary(self, user) -> dict:
        used = len(await self.followed(user.id))
        if user.subscription_exempt:
            return {"active": True, "tier": "unlimited", "tier_name": "Unlimited", "slots": None,
                    "used": used, "over_limit": 0, "exempt": True, "renews_to_tier": None}
        sub = await SubscriptionDbContext(self.session).find_active_for_user(user.id)
        if sub is None:
            return {"active": False, "tier": None, "tier_name": None, "slots": 0, "used": used,
                    "over_limit": 0, "exempt": False, "renews_to_tier": None}
        product = Plans.product(sub.product_id)
        tier = product.tier if product else "unlimited"
        slots = sub.portfolio_slots
        renews_to = Plans.product(sub.renews_to_product_id)
        return {
            "active": True, "tier": tier, "tier_name": Plans.TIER_NAMES.get(tier, str(tier).title()), "slots": slots, "used": used,
            "over_limit": max(0, used - slots) if slots is not None else 0, "exempt": False,
            "renews_to_tier": renews_to.tier if renews_to and renews_to.tier != tier else None,
        }

    async def assert_can_start(self, user, portfolio_id: int) -> None:
        """Starting to follow a portfolio needs an active subscription with a free slot.
        Another copy of a portfolio already followed uses no new slot."""
        if user.subscription_exempt:
            return
        sub = await SubscriptionDbContext(self.session).find_active_for_user(user.id)
        if sub is None:
            raise ForbiddenError("An active subscription is required")
        if sub.portfolio_slots is None:
            return
        followed = await self.followed(user.id)
        if portfolio_id in followed:
            if len(followed) > sub.portfolio_slots:
                raise self._over_limit(len(followed), sub.portfolio_slots)
            return
        if len(followed) >= sub.portfolio_slots:
            raise AppError(403, f"Your plan covers {self._count(sub.portfolio_slots)}. Upgrade your plan "
                                "or leave a portfolio to follow another.", code="SLOT_LIMIT")

    async def assert_within_limit(self, user) -> None:
        """Adding money needs the user to be within their plan."""
        if user.subscription_exempt:
            return
        sub = await SubscriptionDbContext(self.session).find_active_for_user(user.id)
        if sub is None:
            raise ForbiddenError("An active subscription is required")
        if sub.portfolio_slots is None:
            return
        used = len(await self.followed(user.id))
        if used > sub.portfolio_slots:
            raise self._over_limit(used, sub.portfolio_slots)

    async def keep(self, user, portfolio_ids: list[int]) -> dict:
        """Stop following every portfolio not in `portfolio_ids`. Shares stay in the
        brokerage account; previewed batches for the others are cancelled."""
        followed = set(await self.followed(user.id))
        keep = set(portfolio_ids)
        if not keep <= followed:
            raise BadRequestError("You can only keep portfolios you follow")
        summary = await self.summary(user)
        slots = summary["slots"]
        if slots is not None and len(keep) > slots:
            raise AppError(400, f"Your plan covers {self._count(slots)}. Choose up to {slots}.", code="SLOT_LIMIT")
        from app.services.PortfolioService import PortfolioService
        left = sorted(followed - keep)
        names = {}
        if left:
            names = dict((await self.session.execute(
                select(Portfolio.id, Portfolio.name).where(Portfolio.id.in_(left))
            )).all())
        service = PortfolioService(self.session)
        for portfolio_id in left:
            await service.leave(user.id, portfolio_id)
        return {"kept": sorted(keep), "left": [{"id": pid, "name": names.get(pid)} for pid in left]}

    @staticmethod
    def _count(slots: Optional[int]) -> str:
        return "1 portfolio" if slots == 1 else f"{slots} portfolios"

    def _over_limit(self, used: int, slots: int) -> AppError:
        return AppError(403, f"You follow {used} portfolios and your plan covers {self._count(slots)}. "
                             "Choose which ones to keep first.", code="SLOT_LIMIT")
