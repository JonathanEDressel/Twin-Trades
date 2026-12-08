from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.TradeDbContext import TradeDbContext


class TradeService:
    """Trade history. Orders are placed only by OrderGateway, after a swiped
    confirmation (see TradeBatchService)."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.trade_db = TradeDbContext(session)

    async def get_history(self, user_id: int, page: int, page_size: int, **filters) -> tuple[list, int]:
        return await self.trade_db.find_user_trades(user_id, page, page_size, **filters)
