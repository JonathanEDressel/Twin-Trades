import uuid
from decimal import Decimal
from urllib.parse import urlencode
from app.brokerages.Base import IBrokerageAdapter, BrokerageCreds


class SimulatedAdapter(IBrokerageAdapter):
    """
    A fake brokerage used for end-to-end testing without hitting a real broker.

    - get_auth_url returns a deep link straight back into the app with a fake code
      so the OAuth callback can be exercised without a browser.
    - Orders fill at once at $100; holdings are the account's own filled trades.
    """

    SLUG = "simulated"
    IS_AVAILABLE = True
    IS_SIMULATED = True   # only for users an admin turned sim trading on for
    IS_LIVE = False   # no real money: the live-trading switch doesn't apply

    def get_auth_url(self, state: str) -> str:
        params = urlencode({"code": "simulated-auth-code", "state": state, "slug": self.SLUG})
        return f"twintrades://oauth/callback?{params}"

    async def exchange_code(self, code: str) -> dict:
        return {
            "access_token": f"sim-access-{uuid.uuid4().hex}",
            "refresh_token": f"sim-refresh-{uuid.uuid4().hex}",
            "expires_in": 3600,
            "account_id": f"SIM-{uuid.uuid4().hex[:8].upper()}",
        }

    async def refresh_token(self, token: str) -> dict:
        return {
            "access_token": f"sim-access-{uuid.uuid4().hex}",
            "refresh_token": f"sim-refresh-{uuid.uuid4().hex}",
            "expires_in": 3600,
            "account_id": None,
        }

    async def revoke(self, creds: BrokerageCreds) -> None:
        return None

    async def place_order(
        self,
        creds: BrokerageCreds,
        ticker: str,
        action: str,
        *,
        quantity: Decimal | None = None,
        notional: Decimal | None = None,
    ) -> dict:
        price = Decimal("100.00")
        units = quantity if quantity is not None else (
            (notional / price).quantize(Decimal("0.000001")) if notional else Decimal("0")
        )
        return {
            "broker_order_id": f"SIM-ORDER-{uuid.uuid4().hex[:10].upper()}",
            "status": "filled",
            "filled_price": price,
            "filled_units": units,
        }

    # Where the simulated account's holdings are read from (tests point it at their database).
    session_factory = None

    async def get_positions(self, creds: BrokerageCreds) -> list[dict]:
        """What this simulated account holds: every filled trade placed through it, buys less
        sells, so whatever was bought can be sold again."""
        from sqlalchemy import case, func, select
        from app.models.BrokerageModel import BrokerageConnection
        from app.models.TradeModel import Trade, TradeAction, TradeStatus
        if not creds.account_id:
            return []
        if self.session_factory is None:
            from app.helper.Database import SessionFactory
            factory = SessionFactory
        else:
            factory = self.session_factory
        signed = case((Trade.action == TradeAction.buy, Trade.filled_units), else_=-Trade.filled_units)
        async with factory() as session:
            rows = (await session.execute(
                select(Trade.ticker, func.sum(signed))
                .join(BrokerageConnection, Trade.brokerage_connection_id == BrokerageConnection.id)
                .where(BrokerageConnection.brokerage_slug == self.SLUG,
                       BrokerageConnection.account_id == creds.account_id,
                       Trade.status == TradeStatus.filled, Trade.filled_units.isnot(None))
                .group_by(Trade.ticker)
            )).all()
        price = Decimal("100.00")
        held = []
        for ticker, units in rows:
            units = Decimal(str(units or 0)).quantize(Decimal("0.000001"))
            if units > 0:
                held.append({"ticker": ticker, "quantity": units, "market_value": (units * price).quantize(Decimal("0.01")),
                             "price": price})
        return held

    async def get_quote(self, ticker: str) -> Decimal:
        return Decimal("100.00")

    async def get_buying_power(self, creds: BrokerageCreds) -> Decimal | None:
        return Decimal("100000.00")

    async def get_order(self, creds: BrokerageCreds, broker_order_id: str) -> dict | None:
        return {"status": "filled", "filled_units": None, "filled_price": Decimal("100.00")}
