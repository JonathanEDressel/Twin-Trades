from decimal import Decimal
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.TradeDbContext import TradeDbContext
from app.controllers.BrokerageDbContext import BrokerageDbContext
from app.controllers.PortfolioDbContext import PortfolioDbContext
from app.controllers.RebalanceDbContext import RebalanceDbContext
from app.brokerages.Factory import BrokerageFactory
from app.brokerages.Credentials import build_creds
from app.models.BrokerageModel import BrokerageConnection
from app.models.TradeModel import TradeStatus, RebalanceEventStatus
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

    # ── Connection resolution ────────────────────────────────────────────────

    async def _connections_for_portfolio(self, user_id: int, portfolio_id: int) -> list[BrokerageConnection]:
        """Return the brokerage connection(s) this user mirrors the portfolio on.

        Supports mirroring the same portfolio on multiple brokerages: one
        connection per active membership row. Falls back to the user's first
        connection for legacy memberships with no recorded brokerage.
        """
        memberships = await self.portfolio_db.find_active_memberships(user_id, portfolio_id)
        conns: list[BrokerageConnection] = []
        seen: set[int] = set()
        for m in memberships:
            if m.brokerage_connection_id and m.brokerage_connection_id not in seen:
                conn = await self.brokerage_db.find_by_id(m.brokerage_connection_id)
                if conn is not None:
                    conns.append(conn)
                    seen.add(conn.id)
        if not conns:
            all_conns = await self.brokerage_db.find_by_user(user_id)
            if all_conns:
                conns.append(all_conns[0])
        return conns

    # ── Buy on first join / clone ────────────────────────────────────────────

    async def execute_initial_buy(
        self,
        user_id: int,
        portfolio_id: int,
        amount: Decimal | None = None,
        brokerage_connection_id: int | None = None,
    ) -> int:
        """Place proportional notional buy orders for a portfolio on one brokerage.

        ``amount`` is the user's contribution; each holding receives
        ``amount * target_pct / 100`` as a notional (dollar) market buy. Returns
        the number of trades queued.
        """
        if brokerage_connection_id is not None:
            connection = await self.brokerage_db.find_by_id_for_user(brokerage_connection_id, user_id)
        else:
            conns = await self.brokerage_db.find_by_user(user_id)
            connection = conns[0] if conns else None
        if connection is None:
            logger.warning("execute_initial_buy: no brokerage connection for user %s", user_id)
            return 0

        adapter = BrokerageFactory.get(connection.brokerage_slug)
        creds = await build_creds(self.session, connection)
        holdings = await self.portfolio_db.find_holdings(portfolio_id)
        total = Decimal(str(amount)) if amount is not None else Decimal("100.00")

        queued = 0
        for holding in holdings:
            notional = (total * Decimal(str(holding.target_pct)) / Decimal("100")).quantize(Decimal("0.01"))
            if notional <= Decimal("0"):
                continue

            trade = await self.trade_db.insert_trade(
                user_id, None, connection.id, holding.ticker, "buy", notional
            )
            await self.session.flush()
            queued += 1

            try:
                result = await adapter.place_order(creds, holding.ticker, "buy", notional=notional)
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
                    trade.id, TradeStatus.failed, error_message=str(exc)
                )
            await self.session.commit()
        return queued

    # ── Rebalance ────────────────────────────────────────────────────────────

    async def execute_rebalance(self, event_id: int, user_id: int) -> None:
        """Execute a confirmed rebalance for the user on every brokerage they
        mirror the affected portfolio on."""
        event = await self.rebalance_db.find_by_id(event_id)
        if event is None:
            return

        await self.rebalance_db.set_status(event_id, RebalanceEventStatus.executing)
        await self.session.commit()

        connections = await self._connections_for_portfolio(user_id, event.portfolio_id)
        if not connections:
            logger.warning("execute_rebalance: no brokerage connection for user %s", user_id)
            await self.rebalance_db.set_status(event_id, RebalanceEventStatus.failed)
            await self.session.commit()
            return

        holdings = await self.rebalance_db.find_event_holdings(event_id)
        any_failed = False
        for connection in connections:
            failed = await self._rebalance_connection(event_id, user_id, connection, holdings)
            any_failed = any_failed or failed

        final_status = RebalanceEventStatus.failed if any_failed else RebalanceEventStatus.completed
        await self.rebalance_db.set_status(event_id, final_status)
        await self.session.commit()

    async def _rebalance_connection(self, event_id, user_id, connection, holdings) -> bool:
        adapter = BrokerageFactory.get(connection.brokerage_slug)
        creds = await build_creds(self.session, connection)
        positions = await adapter.get_positions(creds)
        current_map = {p["ticker"]: p for p in positions}
        total_value = sum(Decimal(str(p["market_value"])) for p in positions) or Decimal("100.00")

        any_failed = False
        for holding in holdings:
            target_value = (total_value * Decimal(str(holding.target_pct)) / Decimal("100")).quantize(Decimal("0.01"))
            current = current_map.get(holding.ticker)
            current_value = Decimal(str(current["market_value"])) if current else Decimal("0")
            delta_value = target_value - current_value
            if abs(delta_value) < Decimal("0.01"):
                continue

            if delta_value > Decimal("0"):
                action, kwargs, recorded = "buy", {"notional": delta_value}, delta_value
            else:
                action = "sell"
                price = Decimal(str(current["price"])) if current and current.get("price") else None
                if price and price > Decimal("0"):
                    units = (abs(delta_value) / price).quantize(Decimal("0.01"))
                else:  # no price available — fall back to selling the held units
                    units = Decimal(str(current["quantity"])) if current else Decimal("0")
                if units <= Decimal("0"):
                    continue
                kwargs, recorded = {"quantity": units}, units

            trade = await self.trade_db.insert_trade(
                user_id, event_id, connection.id, holding.ticker, action, recorded
            )
            await self.session.flush()

            try:
                result = await adapter.place_order(creds, holding.ticker, action, **kwargs)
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
                    trade.id, TradeStatus.failed, error_message=str(exc)
                )
            await self.session.commit()
        return any_failed

    # ── Full liquidation on leave ────────────────────────────────────────────

    async def execute_full_sell(self, user_id: int, portfolio_id: int) -> None:
        """Liquidate the portfolio's positions on every brokerage the user
        mirrors it on."""
        connections = await self._connections_for_portfolio(user_id, portfolio_id)
        if not connections:
            logger.warning("execute_full_sell: no brokerage connection for user %s", user_id)
            return

        for connection in connections:
            adapter = BrokerageFactory.get(connection.brokerage_slug)
            creds = await build_creds(self.session, connection)
            positions = await adapter.get_positions(creds)

            for position in positions:
                qty = Decimal(str(position["quantity"]))
                if qty <= Decimal("0"):
                    continue

                trade = await self.trade_db.insert_trade(
                    user_id, None, connection.id, position["ticker"], "sell", qty
                )
                await self.session.flush()

                try:
                    result = await adapter.place_order(creds, position["ticker"], "sell", quantity=qty)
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
                        trade.id, TradeStatus.failed, error_message=str(exc)
                    )
                await self.session.commit()
