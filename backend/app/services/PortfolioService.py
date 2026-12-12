from decimal import ROUND_HALF_UP, Decimal
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.PortfolioDbContext import PortfolioDbContext
from app.controllers.SubscriptionDbContext import SubscriptionDbContext
from app.controllers.TradeDbContext import TradeDbContext
from app.controllers.BrokerageDbContext import BrokerageDbContext
from app.models.PortfolioModel import Portfolio, UserPortfolio
from app.schemas.Portfolio import PortfolioResponse, MarketplaceResponse, largest_first
from app.helper.ErrorHandler import AppError, NotFoundError, ForbiddenError, ConflictError
from app.services.CongressService import TrackerService


class PortfolioService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.portfolio_db = PortfolioDbContext(session)
        self.subscription_db = SubscriptionDbContext(session)
        self.trade_db = TradeDbContext(session)
        self.brokerage_db = BrokerageDbContext(session)

    async def _build_response(self, portfolio: Portfolio, user_count: int = 0) -> PortfolioResponse:
        holdings = await self.portfolio_db.find_holdings(portfolio.id)
        return PortfolioResponse(
            id=portfolio.id,
            name=portfolio.name,
            description=portfolio.description,
            icon_url=portfolio.icon_url,
            is_active=portfolio.is_active,
            total_return_pct=portfolio.total_return_pct,
            return_1w=portfolio.return_1w,
            return_1m=portfolio.return_1m,
            return_3m=portfolio.return_3m,
            return_6m=portfolio.return_6m,
            return_1y=portfolio.return_1y,
            return_3y=portfolio.return_3y,
            holdings=largest_first(holdings),
            created_at=portfolio.created_at,
            user_count=user_count,
            source=portfolio.source.value if portfolio.source else "curated",
            tracker=await TrackerService(self.session).info(portfolio),
        )

    async def list_marketplace(self, user, page: int, page_size: int) -> MarketplaceResponse:
        # No subscription required to browse — only joining is gated.
        joined_portfolios = await self.portfolio_db.find_user_portfolios(user.id)
        joined_ids = {p.id for p in joined_portfolios}

        all_active = await self.portfolio_db.find_all_active()
        available = [p for p in all_active if p.id not in joined_ids]
        total = len(available)
        page_items = available[(page - 1) * page_size: page * page_size]

        page_ids = [p.id for p in page_items]
        user_counts = await self.portfolio_db.find_user_counts(page_ids)

        portfolios = [await self._build_response(p, user_counts.get(p.id, 0)) for p in page_items]
        return MarketplaceResponse(portfolios=portfolios, total=total, page=page, page_size=page_size)

    async def get_my_portfolios(self, user_id: int) -> list[PortfolioResponse]:
        portfolios = await self.portfolio_db.find_user_portfolios(user_id)
        return [await self._build_response(p) for p in portfolios]

    async def get_detail(self, portfolio_id: int, user_id: int) -> PortfolioResponse:
        portfolio = await self.portfolio_db.find_visible(portfolio_id, user_id)
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        response = await self._build_response(portfolio)
        from app.helper.AppSettings import min_investment
        response.min_investment = await min_investment(self.session)
        response.my_copies = await self._my_copies(user_id, portfolio_id)
        response.community_invested = await self._community_invested(portfolio_id)
        return response

    # Shown on a portfolio once followers have put more than this into it, rounded.
    COMMUNITY_THRESHOLD = Decimal("50000")

    async def _community_invested(self, portfolio_id: int) -> Decimal | None:
        """Money followers have directed into open copies, to the nearest $1,000, or None
        at or below the threshold (small totals would say too much about a few people)."""
        from sqlalchemy import func, select
        total = (await self.session.execute(
            select(func.coalesce(func.sum(UserPortfolio.allocated_amount), 0))
            .where(UserPortfolio.portfolio_id == portfolio_id, UserPortfolio.left_at.is_(None))
        )).scalar_one()
        total = Decimal(str(total or 0))
        if total <= self.COMMUNITY_THRESHOLD:
            return None
        return (total / 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * 1000

    async def performance(self, portfolio_id: int, user_id: int | None = None) -> dict:
        portfolio = (await self.portfolio_db.find_visible(portfolio_id, user_id) if user_id is not None
                     else await self.portfolio_db.find_by_id(portfolio_id))
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        from app.services.PerformanceService import PerformanceService
        result = await PerformanceService(self.session).get(portfolio)
        if result is None:
            raise NotFoundError("No performance yet")
        return result

    async def _my_copies(self, user_id: int, portfolio_id: int) -> list:
        from sqlalchemy import func, select
        from app.models.BrokerageModel import BrokerageConnection
        from app.models.OrderModel import MembershipPosition
        from app.schemas.Portfolio import MyCopyResponse
        rows = (await self.session.execute(
            select(UserPortfolio, BrokerageConnection)
            .outerjoin(BrokerageConnection, BrokerageConnection.id == UserPortfolio.brokerage_connection_id)
            .where(UserPortfolio.user_id == user_id, UserPortfolio.portfolio_id == portfolio_id,
                   UserPortfolio.left_at.is_(None))
            .order_by(UserPortfolio.joined_at)
        )).all()
        copies = []
        for membership, conn in rows:
            basis, count = (await self.session.execute(
                select(func.coalesce(func.sum(MembershipPosition.cost_basis), 0), func.count(MembershipPosition.id))
                .where(MembershipPosition.membership_id == membership.id, MembershipPosition.units > 0)
            )).one()
            copies.append(MyCopyResponse(
                membership_id=membership.id, brokerage_connection_id=membership.brokerage_connection_id,
                brokerage_slug=conn.brokerage_slug if conn is not None else None,
                account_label=conn.label() if conn is not None else None,
                allocated_amount=membership.allocated_amount, cost_basis=Decimal(basis),
                positions=count, joined_at=membership.joined_at,
            ))
        return copies

    async def join(
        self,
        user,
        portfolio_id: int,
        investment_amount: Decimal | None = None,
        brokerage_connection_id: int | None = None,
    ) -> dict:
        if investment_amount is not None:
            # Investing places orders, which needs the preview and a swiped
            # confirmation: POST /trades/preview (kind=initial_buy) then /trades/confirm.
            raise AppError(400, "Please update the app to review and approve trades.", code="PREVIEW_REQUIRED")

        portfolio = await self.portfolio_db.find_by_id(portfolio_id)
        if portfolio is None:
            raise NotFoundError("Portfolio not found")

        from app.services.EntitlementService import EntitlementService
        await EntitlementService(self.session).assert_can_start(user, portfolio_id)

        # Validate brokerage connection ownership if one was supplied.
        if brokerage_connection_id is not None:
            conn = await self.brokerage_db.find_by_id_for_user(brokerage_connection_id, user.id)
            if conn is None:
                raise ForbiddenError("Brokerage connection not found or does not belong to you")

        # Duplicate guard. The same portfolio may be mirrored on different
        # brokerages, but not twice on the same one (Feature #7 duplicate guard).
        if brokerage_connection_id is not None:
            dup = await self.portfolio_db.find_membership_on_brokerage(
                user.id, portfolio_id, brokerage_connection_id
            )
            if dup is not None:
                raise ConflictError("You are already mirroring this portfolio on this brokerage")
        else:
            existing = await self.portfolio_db.find_user_portfolio(user.id, portfolio_id)
            if existing is not None:
                raise ConflictError("Already a member of this portfolio")

        await self.portfolio_db.insert_user_portfolio(user.id, portfolio_id, brokerage_connection_id)
        await self.session.commit()
        return {"trades_queued": 0}

    async def leave(self, user_id: int, portfolio_id: int, membership_id: int | None = None) -> None:
        """Stop following without selling: the shares stay in the account. With a membership,
        only that copy (one account); otherwise every copy. Selling goes through a full_sell
        preview and a swiped confirmation instead."""
        copies = await self.portfolio_db.find_active_memberships(user_id, portfolio_id)
        if membership_id is not None:
            copies = [c for c in copies if c.id == membership_id]
        if not copies:
            raise NotFoundError("Not a member of this portfolio")

        from app.services.OrderGateway import cancel_open_orders
        await self.portfolio_db.set_user_portfolio_left_at(user_id, portfolio_id, membership_id)
        await cancel_open_orders(self.session, user_id, portfolio_id, membership_id=membership_id)
        await self.session.commit()
