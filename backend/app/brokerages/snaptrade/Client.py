from decimal import Decimal, InvalidOperation

from app.helper.Config import settings
from app.helper.ErrorHandler import BadRequestError
from app.helper.Security import Security


def _to_decimal(value, default: Decimal | None = None) -> Decimal | None:
    if value is None or value == "":
        return default
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default


def _body(response):
    """Return the parsed payload from a SnapTrade SDK response object."""
    body = getattr(response, "body", response)
    return body


def _get(obj, *keys, default=None):
    """Read ``keys`` from a dict-or-attribute object, returning the first present."""
    for key in keys:
        if obj is None:
            return default
        if isinstance(obj, dict):
            if key in obj and obj[key] is not None:
                return obj[key]
        else:
            val = getattr(obj, key, None)
            if val is not None:
                return val
    return default


class SnapTradeClient:
    """Thin async wrapper over the official ``snaptrade-python-sdk``.

    The SDK is imported lazily so the app/tests can boot without it installed; a
    missing package only fails when a real SnapTrade call is attempted. All
    monetary values are returned as ``Decimal``.

    Field extraction is defensive against minor SDK response-shape differences —
    verify against the live API when wiring sandbox credentials.
    """

    def __init__(self) -> None:
        self._sdk = None

    def _client(self):
        if self._sdk is None:
            try:
                from snaptrade_client import SnapTrade
            except ImportError as exc:  # pragma: no cover - only when dep missing
                raise BadRequestError(
                    "SnapTrade SDK is not installed (pip install snaptrade-python-sdk)"
                ) from exc
            if not settings.SNAPTRADE_CLIENT_ID or not settings.SNAPTRADE_CONSUMER_KEY:
                raise BadRequestError("SnapTrade credentials are not configured")
            self._sdk = SnapTrade(
                client_id=settings.SNAPTRADE_CLIENT_ID,
                consumer_key=settings.SNAPTRADE_CONSUMER_KEY,
            )
        return self._sdk

    # ── Registration & connection ───────────────────────────────────────────

    async def register_user(self, user_id: str) -> dict:
        sdk = self._client()
        resp = await sdk.authentication.aregister_snap_trade_user(body={"user_id": user_id})
        data = _body(resp)
        secret = _get(data, "user_secret", "userSecret")
        returned_id = _get(data, "user_id", "userId", default=user_id)
        if not secret:
            raise BadRequestError("SnapTrade did not return a user secret")
        return {"user_id": str(returned_id), "user_secret": str(secret)}

    async def login_portal_url(self, user_id: str, user_secret: str, redirect_uri: str | None = None, *,
                               connection_type: str = "trade-if-available", reconnect: str | None = None) -> str:
        """A short-lived Connection Portal link. By default it asks for trading access where
        the brokerage offers it and falls back to read-only; `reconnect` re-authorises an
        existing login (e.g. to upgrade it to trading)."""
        sdk = self._client()
        kwargs: dict = {"user_id": user_id, "user_secret": user_secret, "connection_type": connection_type}
        if redirect_uri:
            kwargs["custom_redirect"] = redirect_uri
        if reconnect:
            kwargs["reconnect"] = reconnect
        resp = await sdk.authentication.alogin_snap_trade_user(**kwargs)
        data = _body(resp)
        url = _get(data, "redirect_uri", "redirectURI", "redirectUri")
        if not url:
            raise BadRequestError("SnapTrade did not return a connection portal URL")
        return str(url)

    async def list_authorizations(self, user_id: str, user_secret: str) -> dict[str, dict]:
        """Each brokerage login: whether it can trade ("trade" type, not disabled)."""
        sdk = self._client()
        resp = await sdk.connections.alist_brokerage_authorizations(user_id=user_id, user_secret=user_secret)
        out: dict[str, dict] = {}
        for auth in _body(resp) or []:
            auth_id = _get(auth, "id")
            if not auth_id:
                continue
            kind = str(_get(auth, "type", default="") or "").lower()
            disabled = bool(_get(auth, "disabled", default=False))
            out[str(auth_id)] = {"type": kind, "disabled": disabled, "can_trade": kind == "trade" and not disabled}
        return out

    async def list_accounts(self, user_id: str, user_secret: str) -> list[dict]:
        sdk = self._client()
        resp = await sdk.account_information.alist_user_accounts(
            user_id=user_id, user_secret=user_secret
        )
        accounts = _body(resp) or []
        try:
            authorizations = await self.list_authorizations(user_id, user_secret)
        except Exception:  # noqa: BLE001 - capability unknown; the broker still decides
            authorizations = {}
        out: list[dict] = []
        for acct in accounts:
            auth_id = str(_get(acct, "brokerage_authorization")) if _get(acct, "brokerage_authorization") else None
            out.append({
                "can_trade": authorizations[auth_id]["can_trade"] if auth_id in authorizations else None,
                "snaptrade_account_id": str(_get(acct, "id", default="")),
                "brokerage_name": _get(acct, "institution_name", "brokerage_name"),
                "account_name": _get(acct, "name"),
                "brokerage_authorization_id": (
                    str(_get(acct, "brokerage_authorization")) if _get(acct, "brokerage_authorization") else None
                ),
                # Only the last 4 characters ever leave this function.
                "account_number_masked": Security.mask_account_number(_get(acct, "number", "account_number")),
            })
        return out

    async def remove_account(self, user_id: str, user_secret: str, authorization_id: str) -> None:
        sdk = self._client()
        await sdk.connections.aremove_brokerage_authorization(
            authorization_id=authorization_id, user_id=user_id, user_secret=user_secret
        )

    # ── Balances & positions ────────────────────────────────────────────────

    async def get_balance(self, user_id: str, user_secret: str, account_id: str) -> Decimal:
        sdk = self._client()
        resp = await sdk.account_information.aget_user_account_balance(
            user_id=user_id, user_secret=user_secret, account_id=account_id
        )
        balances = _body(resp) or []
        total = Decimal("0")
        for bal in balances:
            cash = _to_decimal(_get(bal, "cash", "buying_power"), Decimal("0"))
            if cash is not None:
                total += cash
        return total

    async def get_positions(self, user_id: str, user_secret: str, account_id: str) -> list[dict]:
        sdk = self._client()
        resp = await sdk.account_information.aget_all_account_positions(
            user_id=user_id, user_secret=user_secret, account_id=account_id
        )
        positions = _body(resp) or []
        out: list[dict] = []
        for pos in positions:
            symbol = _get(pos, "symbol")
            # SnapTrade nests the ticker: position.symbol.symbol.symbol
            ticker = None
            inner = _get(symbol, "symbol") if symbol is not None else None
            if inner is not None:
                ticker = _get(inner, "symbol", "raw_symbol")
            if ticker is None:
                ticker = _get(symbol, "symbol", "raw_symbol") if symbol is not None else None
            if not ticker:
                continue
            units = _to_decimal(_get(pos, "units", "quantity"), Decimal("0"))
            price = _to_decimal(_get(pos, "price"))
            market_value = _to_decimal(_get(pos, "market_value"))
            if market_value is None and price is not None:
                market_value = (units * price).quantize(Decimal("0.01"))
            out.append({
                "ticker": str(ticker),
                "quantity": units,
                "market_value": market_value or Decimal("0"),
                "price": price,
            })
        return out

    # ── Trading ─────────────────────────────────────────────────────────────

    async def place_order(
        self,
        user_id: str,
        user_secret: str,
        account_id: str,
        ticker: str,
        action: str,
        *,
        notional: Decimal | None = None,
        units: Decimal | None = None,
    ) -> dict:
        if not settings.SNAPTRADE_TRADING_ENABLED:
            raise BadRequestError("SnapTrade trading is disabled (SNAPTRADE_TRADING_ENABLED=false)")
        sdk = self._client()
        body: dict = {
            "account_id": account_id,
            "action": action.upper(),
            "order_type": "Market",
            "time_in_force": "Day",
            "symbol": ticker,
        }
        # Exact decimals, never floats: a float can turn 0.1 shares into
        # 0.1000000000000000055 and be rejected or over-buy.
        if notional is not None:
            body["notional_value"] = str(Decimal(notional).quantize(Decimal("0.01")))
        if units is not None:
            body["units"] = Decimal(units)
        resp = await sdk.trading.aplace_force_order(
            query_params={"user_id": user_id, "user_secret": user_secret},
            body=body,
        )
        data = _body(resp)
        return {
            "broker_order_id": str(_get(data, "brokerage_order_id", "id", default="") or ""),
            "status": str(_get(data, "status", default="pending") or "pending"),
            "filled_price": _to_decimal(_get(data, "execution_price", "price")),
            "filled_units": _to_decimal(_get(data, "filled_quantity", "units")),
        }

    # ── Order status & quotes ───────────────────────────────────────────────

    async def get_order(self, user_id: str, user_secret: str, account_id: str, broker_order_id: str) -> dict | None:
        """The broker's current view of one order, or None if it isn't listed."""
        sdk = self._client()
        resp = await sdk.account_information.aget_user_account_orders(
            user_id=user_id, user_secret=user_secret, account_id=account_id, state="all", days=30,
        )
        for order in _body(resp) or []:
            if str(_get(order, "brokerage_order_id", "id", default="")) != broker_order_id:
                continue
            return {
                "status": str(_get(order, "status", default="") or "").lower(),
                "filled_units": _to_decimal(_get(order, "filled_quantity")),
                "filled_price": _to_decimal(_get(order, "execution_price")),
            }
        return None

    async def get_quotes(self, user_id: str, user_secret: str, account_id: str, tickers: list[str]) -> dict[str, Decimal]:
        if not tickers:
            return {}
        sdk = self._client()
        resp = await sdk.trading.aget_user_account_quotes(
            user_id=user_id, user_secret=user_secret, account_id=account_id,
            symbols=",".join(tickers), use_ticker=True,
        )
        out: dict[str, Decimal] = {}
        for quote in _body(resp) or []:
            symbol = _get(quote, "symbol")
            ticker = _get(symbol, "symbol", "raw_symbol") if symbol is not None else None
            price = _to_decimal(_get(quote, "last_trade_price", "ask_price", "bid_price"))
            if ticker and price and price > 0:
                out[str(ticker).upper()] = price
        return out
