"""The adapter side of a direct, user-present brokerage (Robinhood, Fidelity).

There is no OAuth: what signs in is sealed with a key that also needs the user's phone,
and a session (app/direct/Session.py) only exists while they confirm a batch. So:

  * at preview, prices come from the market-data provider and the account's holdings and
    cash are checked at placement instead (USER_PRESENT);
  * at placement, OrderGateway hands the adapter the batch's open session in
    `creds.direct`; without one every call refuses.

Each broker is off unless its flag is on (FLAG); turning it off stops linking and orders.
"""
import asyncio
from datetime import date, timedelta
from decimal import Decimal

from app.brokerages.Base import BrokerageCreds, IBrokerageAdapter
from app.direct.Session import DirectError
from app.helper.Config import settings
from app.helper.ErrorHandler import BadRequestError


def _dec(value) -> Decimal | None:
    return Decimal(str(value)) if value not in (None, "") else None


class DirectBrokerAdapter(IBrokerageAdapter):

    SLUG = ""
    NAME = ""
    FLAG = ""                 # the settings attribute that turns this broker on
    USER_PRESENT = True
    IS_LIVE = True

    @property
    def IS_AVAILABLE(self) -> bool:   # noqa: N802 - matches the adapter interface
        return bool(getattr(settings, self.FLAG, False))

    # ── No OAuth: linking is DirectLoginService.link ────────────────────────

    def get_auth_url(self, state: str) -> str:
        raise BadRequestError(f"{self.NAME} is linked from Settings › Brokerages › {self.NAME}")

    async def exchange_code(self, code: str) -> dict:
        raise BadRequestError(f"{self.NAME} is linked from Settings › Brokerages › {self.NAME}")

    async def refresh_token(self, token: str) -> dict:
        raise BadRequestError(f"{self.NAME} tokens are refreshed only while you approve trades")

    async def revoke(self, creds: BrokerageCreds) -> None:
        return None      # disconnect deletes the sealed login; nothing else is held

    # ── Calls that need the user's session ──────────────────────────────────

    def _session(self, creds: BrokerageCreds):
        if not self.IS_AVAILABLE:
            raise DirectError("unavailable", f"{self.NAME} trading is turned off right now.")
        if creds.direct is None:
            raise DirectError("unavailable", f"{self.NAME} can only be used while you approve trades.")
        return creds.direct

    async def place_order(self, creds: BrokerageCreds, ticker: str, action: str, *,
                          quantity: Decimal | None = None, notional: Decimal | None = None) -> dict:
        result = await self._session(creds).call("place", ticker=ticker, action=action,
                                                 **self._order_args(quantity, notional))
        return {"broker_order_id": result["broker_order_id"], "status": result.get("status") or "submitted",
                "filled_price": _dec(result.get("filled_price")), "filled_units": _dec(result.get("filled_units"))}

    def _order_args(self, quantity: Decimal | None, notional: Decimal | None) -> dict:
        raise NotImplementedError

    async def get_positions(self, creds: BrokerageCreds) -> list[dict]:
        rows = await self._session(creds).call("positions")
        out = []
        for r in rows:
            quantity, price = _dec(r["quantity"]) or Decimal("0"), _dec(r.get("price"))
            out.append({"ticker": r["ticker"], "quantity": quantity, "price": price,
                        "market_value": (quantity * price).quantize(Decimal("0.01")) if price else Decimal("0")})
        return out

    async def get_buying_power(self, creds: BrokerageCreds) -> Decimal | None:
        if creds.direct is None:
            return None      # checked at placement
        return _dec(await self._session(creds).call("buying_power"))

    async def get_order(self, creds: BrokerageCreds, broker_order_id: str) -> dict | None:
        if creds.direct is None:
            return None      # looked up the next time the user is present
        info = await self._session(creds).call("order_status", broker_order_id=broker_order_id)
        if not info:
            return None
        return {"status": info["status"], "filled_units": _dec(info.get("filled_units")),
                "filled_price": _dec(info.get("filled_price"))}

    # ── Prices for previews (no session needed) ─────────────────────────────

    async def get_quote(self, ticker: str) -> Decimal:
        quotes = await self.get_quotes(BrokerageCreds(), [ticker])
        if ticker.upper() not in quotes:
            raise BadRequestError(f"No price for {ticker}")
        return quotes[ticker.upper()]

    async def get_quotes(self, creds: BrokerageCreds, tickers: list[str]) -> dict[str, Decimal]:
        """Latest daily close from the market-data provider (app/prices)."""
        from app.prices.Providers import get_provider
        provider = get_provider(settings)
        if provider is None or not tickers:
            return {}
        today = date.today()
        try:
            closes = await asyncio.to_thread(provider.daily_closes, [t.upper() for t in tickers],
                                             today - timedelta(days=10), today)
        except Exception:  # noqa: BLE001 - no price means the order is left out at preview
            return {}
        out = {}
        for symbol, series in closes.items():
            if series:
                out[symbol.upper()] = Decimal(str(series[max(series)]))
        return out
