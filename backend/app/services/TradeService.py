from decimal import Decimal
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.TradeDbContext import TradeDbContext
from app.controllers.BrokerageDbContext import BrokerageDbContext
from app.controllers.PortfolioDbContext import PortfolioDbContext
from app.controllers.RebalanceDbContext import RebalanceDbContext
from app.brokerages.Factory import BrokerageFactory
from app.models.TradeModel import TradeStatus, RebalanceEventStatus
from app.helper.Logger import configure_logging
import logging

logger = logging.getLogger(__name__)


class TradeService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.trade_db = TradeDbContext(session)
        self.brokerage_db = BrokerageDbContext(session)
        self.portfolio_db = PortfolioDbContext(session)
        self.rebalance_db = RebalanceDbContext(session)

    async def get_history(self, user_id: int, page: int, page_size: int, **filters) -> tuple[list, int]:
        return await self.trade_db.find_user_trades(user_id, page, page_size, **filters)

    async def execute_rebalance(self, event_id: int, user_id: int) -> None:
        """Execute trades for a confirmed rebalance event.

        Fetches the holdings snapshot at the time the rebalance was triggered,
        computes the delta between current brokerage positions and targets, and
        places buy/sell orders to bring the portfolio back into alignment.

        For adapters that return no positions (e.g. SimulatedAdapter), a default
        total investment of $100 is assumed so that test trades are still generated.
        """
        event = await self.rebalance_db.find_by_id(event_id)
        if event is None:
            return

        await self.rebalance_db.set_status(event_id, RebalanceEventStatus.executing)
        await self.session.commit()

        connections = await self.brokerage_db.find_by_user(user_id)
        if not connections:
            logger.warning("execute_rebalance: no brokerage connection for user %s", user_id)
            await self.rebalance_db.set_status(event_id, RebalanceEventStatus.failed)
            await self.session.commit()
            return

        connection = connections[0]
        adapter = BrokerageFactory.get(connection.brokerage_slug)

        holdings = await self.rebalance_db.find_event_holdings(event_id)
        positions = await adapter.get_positions(connection.access_token_enc)

        current_map = {p["ticker"]: p for p in positions}
        total_value = sum(
            Decimal(str(p["market_value"])) for p in positions
        ) or Decimal("100.00")

        any_failed = False

        for holding in holdings:
            target_value = total_value * (Decimal(str(holding.target_pct)) / Decimal("100"))
            price = await adapter.get_quote(holding.ticker)
            target_qty = (target_value / price).quantize(Decimal("0.01"))

            current = current_map.get(holding.ticker)
            current_qty = Decimal(str(current["quantity"])) if current else Decimal("0")
            delta = target_qty - current_qty

            if delta == Decimal("0"):
                continue

            action = "buy" if delta > Decimal("0") else "sell"
            qty = abs(delta)

            trade = await self.trade_db.insert_trade(
                user_id, event_id, connection.id, holding.ticker, action, qty
            )
            await self.session.flush()

            try:
                result = await adapter.place_order(
                    connection.access_token_enc, holding.ticker, action, qty
                )
                await self.trade_db.update_trade_status(
                    trade.id,
                    TradeStatus.filled,
                    broker_order_id=result.get("broker_order_id"),
                    price=result.get("filled_price"),
                    executed_at=datetime.now(timezone.utc),
                )
            except Exception as exc:
                any_failed = True
                logger.error("execute_rebalance: order failed for %s %s: %s", action, holding.ticker, exc)
                await self.trade_db.update_trade_status(
                    trade.id,
                    TradeStatus.failed,
                    error_message=str(exc),
                )

            await self.session.commit()

        final_status = (
            RebalanceEventStatus.failed if any_failed else RebalanceEventStatus.completed
        )
        await self.rebalance_db.set_status(event_id, final_status)
        await self.session.commit()

    async def execute_initial_buy(self, user_id: int, portfolio_id: int) -> None:
        """Buy the portfolio's target allocations when a user first joins.

        Total investment is always $100. Each holding receives a proportional
        dollar amount based on its target_pct, converted to a share quantity
        using the adapter's get_quote() price.
        """
        connections = await self.brokerage_db.find_by_user(user_id)
        if not connections:
            logger.warning("execute_initial_buy: no brokerage connection for user %s", user_id)
            return

        connection = connections[0]
        adapter = BrokerageFactory.get(connection.brokerage_slug)
        holdings = await self.portfolio_db.find_holdings(portfolio_id)
        total = Decimal("100.00")

        for holding in holdings:
            dollar_amount = total * (Decimal(str(holding.target_pct)) / Decimal("100"))
            price = await adapter.get_quote(holding.ticker)
            quantity = (dollar_amount / price).quantize(Decimal("0.01"))

            if quantity <= Decimal("0"):
                continue

            trade = await self.trade_db.insert_trade(
                user_id, None, connection.id, holding.ticker, "buy", quantity
            )
            await self.session.flush()

            try:
                result = await adapter.place_order(
                    connection.access_token_enc, holding.ticker, "buy", quantity
                )
                await self.trade_db.update_trade_status(
                    trade.id,
                    TradeStatus.filled,
                    broker_order_id=result.get("broker_order_id"),
                    price=result.get("filled_price"),
                    executed_at=datetime.now(timezone.utc),
                )
            except Exception as exc:
                logger.error("execute_initial_buy: order failed for %s: %s", holding.ticker, exc)
                await self.trade_db.update_trade_status(
                    trade.id,
                    TradeStatus.failed,
                    error_message=str(exc),
                )

            await self.session.commit()

    async def execute_full_sell(self, user_id: int, portfolio_id: int) -> None:
        """Liquidate all positions when a user leaves a portfolio.

        Fetches current positions from the brokerage adapter and places a
        market sell for each held ticker.
        """
        connections = await self.brokerage_db.find_by_user(user_id)
        if not connections:
            logger.warning("execute_full_sell: no brokerage connection for user %s", user_id)
            return

        connection = connections[0]
        adapter = BrokerageFactory.get(connection.brokerage_slug)
        positions = await adapter.get_positions(connection.access_token_enc)

        for position in positions:
            qty = Decimal(str(position["quantity"]))
            if qty <= Decimal("0"):
                continue

            trade = await self.trade_db.insert_trade(
                user_id, None, connection.id, position["ticker"], "sell", qty
            )
            await self.session.flush()

            try:
                result = await adapter.place_order(
                    connection.access_token_enc, position["ticker"], "sell", qty
                )
                await self.trade_db.update_trade_status(
                    trade.id,
                    TradeStatus.filled,
                    broker_order_id=result.get("broker_order_id"),
                    price=result.get("filled_price"),
                    executed_at=datetime.now(timezone.utc),
                )
            except Exception as exc:
                logger.error("execute_full_sell: order failed for %s: %s", position["ticker"], exc)
                await self.trade_db.update_trade_status(
                    trade.id,
                    TradeStatus.failed,
                    error_message=str(exc),
                )

            await self.session.commit()
