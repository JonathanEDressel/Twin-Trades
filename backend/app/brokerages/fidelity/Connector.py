"""Fidelity through the unofficial fidelity-trader-api client (ported from the
JonathanEDressel/TwinTrades FidelityBroker). Runs only inside a DirectSession child
process (app/direct/Session.py), signed in with the user's login for one batch.

Whole shares only (Fidelity's equity API takes share quantities), market day orders.
Every order is previewed by Fidelity first and placed with that preview's confirmation
number, so what's sent is what Fidelity validated.
"""
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from app.direct.Session import DirectError

PREVIEW_OK = ("V", "A")   # respTypeCode: V = validated, A = accepted
PLACE_OK = ("A", "V")


def _dump(model: Any) -> Any:
    if model is None:
        return {}
    return model.model_dump() if hasattr(model, "model_dump") else model


def _get(data: Any, path: str, default=None):
    current = data
    for part in path.split("."):
        if current is None:
            return default
        if isinstance(current, list):
            try:
                current = current[int(part)]
            except (ValueError, IndexError):
                return default
        elif isinstance(current, dict):
            current = current.get(part)
        else:
            current = getattr(current, part, None)
    return default if current is None else current


def _find(data: Any, key: str):
    """First non-empty value for `key` anywhere in nested dicts/lists."""
    if isinstance(data, dict):
        if data.get(key) not in (None, ""):
            return data[key]
        values = data.values()
    elif isinstance(data, list):
        values = data
    else:
        return None
    for value in values:
        found = _find(value, key)
        if found not in (None, ""):
            return found
    return None


def _dec(value) -> Optional[Decimal]:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(",", "").replace("$", ""))
    except (InvalidOperation, ValueError):
        return None


def _is_core(position: dict) -> bool:
    """The account's core cash position (SPAXX** etc.), not a holding."""
    symbol = (position.get("symbol") or "").strip()
    kind = f"{position.get('security_type') or ''} {position.get('security_sub_type') or ''}".lower()
    return symbol.endswith("**") or "money market" in kind or "core" in kind


class FidelityConnector:

    def __init__(self, login: dict):
        self._username = login.get("username") or ""
        self._password = login.get("password") or ""
        self._totp_secret = login.get("totp_secret") or None
        self._account = login.get("account_number") or None
        self._client = None
        self._meta: dict[str, dict] = {}

    # ── Session ─────────────────────────────────────────────────────────────

    def sign_in(self, code: Optional[str] = None) -> None:
        from fidelity_trader import FidelityClient
        from fidelity_trader.exceptions import AuthenticationError

        # live_trading=True only lifts the client's own dry-run guard; Twin Trades has
        # already checked the confirmation, limits and live-trading switch.
        client = FidelityClient(live_trading=True)
        try:
            client.login(self._username, self._password, totp_secret=self._totp_secret or code or None)
        except AuthenticationError as e:
            if "2FA is required" in str(e):
                raise DirectError("needs_code") from None
            raise DirectError("sign_in_failed") from None
        except Exception:
            raise DirectError("sign_in_failed") from None
        finally:
            self._password = ""
        self._client = client

    def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                client.logout()
            finally:
                client.close()

    def _signed_in(self):
        if self._client is None:
            raise DirectError("unavailable")
        return self._client

    # ── Accounts ────────────────────────────────────────────────────────────

    def accounts(self) -> list[dict]:
        """Brokerage accounts that can hold stocks (crypto and workplace plans left out)."""
        found = _dump(self._signed_in().accounts.discover_accounts(include_crypto=True))
        out = []
        for a in found.get("accounts") or []:
            number = a.get("acct_num")
            desc = f"{a.get('acct_sub_type_desc') or ''} {a.get('acct_type') or ''}"
            name = _get(a, "preference_detail.name") or a.get("acct_sub_type_desc") or "Account"
            retirement = any(w in desc.lower() for w in ("ira", "roth", "retire", "401"))
            workplace = bool(a.get("workplace_plan_detail")) or (a.get("acct_type") or "").upper() == "WPS"
            crypto = "crypto" in desc.lower() or "digital" in desc.lower()
            if not number:
                continue
            self._meta[number] = {"retirement": retirement}
            if crypto or workplace:
                continue
            out.append({"number": number, "name": str(name)[:100], "retirement": retirement})
        return out

    def _account_number(self) -> str:
        if not self._account:
            raise DirectError("unavailable")
        return self._account

    def _position_detail(self, number: str, retirement: bool) -> dict:
        return {"retirementInd": retirement, "tradable": False, "acctNum": number, "acctType": "Brokerage",
                "acctSubType": "Brokerage", "isTradable": True, "managedAcctCode": None, "filiSystem": None,
                "filiProdDesc": None, "filiProdCode": None}

    def positions(self) -> list[dict]:
        client, number = self._signed_in(), self._account_number()
        if not self._meta:
            self.accounts()
        retirement = bool((self._meta.get(number) or {}).get("retirement"))
        # Fidelity answers a wrong retirement flag with an empty envelope: try both.
        for flag in (retirement, not retirement):
            try:
                data = _dump(client.positions.get_positions([number],
                                                            account_types=[self._position_detail(number, flag)]))
            except Exception:  # noqa: BLE001
                continue
            for account in data.get("accounts") or []:
                if account.get("acct_num") != number:
                    continue
                rows = []
                for p in account.get("positions") or []:
                    symbol = (p.get("symbol") or "").strip().upper()
                    if not symbol or _is_core(p):
                        continue
                    quantity = _dec(p.get("quantity")) or Decimal("0")
                    price = _dec(_get(p, "price_detail.last_price"))
                    rows.append({"ticker": symbol, "quantity": str(quantity),
                                 "price": str(price) if price is not None else None})
                return rows
        raise DirectError("broker_error")

    def buying_power(self) -> Optional[str]:
        client, number = self._signed_in(), self._account_number()
        try:
            balances = _dump(client.balances.get_balances([number]))
        except Exception:  # noqa: BLE001
            return None
        for b in balances.get("accounts") or []:
            if b.get("acct_num") != number:
                continue
            recent = b.get("recent_balance_detail") or b.get("intraday_balance_detail") or {}
            # Cash buying power, never margin; then the core cash balance.
            value = _dec(_get(recent, "buying_power_detail.cash")) or _dec(_get(recent, "cash_detail.core_balance"))
            return str(value) if value is not None else None
        return None

    # ── Orders ──────────────────────────────────────────────────────────────

    def _request(self, ticker: str, action: str, units: Decimal):
        from fidelity_trader.models.equity_order import EquityOrderRequest
        return EquityOrderRequest(acctNum=self._account_number(), symbol=ticker,
                                  orderActionCode="B" if action == "buy" else "S", acctTypeCode="C",
                                  qty=int(units), qtyTypeCode="S", tifCode="D", priceTypeCode="M", limitPrice=None)

    def place(self, ticker: str, action: str, units: str) -> dict:
        quantity = _dec(units)
        if quantity is None or quantity <= 0 or quantity != quantity.to_integral_value():
            raise DirectError("broker_error", "Fidelity orders here are whole shares only.")
        if action not in ("buy", "sell"):
            raise DirectError("broker_error")
        client = self._signed_in()
        request = self._request(ticker.upper(), action, quantity)
        try:
            preview = _dump(client.equity_orders.preview_order(request))
        except Exception:  # noqa: BLE001
            raise DirectError("broker_error") from None
        conf = _find(preview, "conf_num")
        code = _find(preview, "resp_type_code")
        if not conf or (code and code not in PREVIEW_OK):
            raise DirectError("broker_error")
        try:
            placed = _dump(client.equity_orders.place_order(request, conf))
        except Exception:  # noqa: BLE001
            raise DirectError("broker_error") from None
        # Fidelity answers 200 even when it refuses; respTypeCode says which. With no
        # code at all the order may be live, so it is reported as submitted, never failed.
        code = _find(placed, "resp_type_code")
        if code and code not in PLACE_OK:
            raise DirectError("broker_error")
        return {"broker_order_id": str(_find(placed, "conf_num") or conf), "status": "submitted",
                "filled_price": None, "filled_units": None}

    def order_status(self, broker_order_id: str) -> Optional[dict]:
        client, number = self._signed_in(), self._account_number()
        try:
            data = _dump(client.order_status.get_order_status([number]))
        except Exception:  # noqa: BLE001
            return None
        for o in data.get("orders") or []:
            if str(_get(o, "id_detail.conf_num") or "") != broker_order_id:
                continue
            text = (_get(o, "status_detail.status_desc") or "").lower()
            filled = _dec(_get(o, "status_detail.amount_detail.qty_exec"))
            price = _dec(_get(o, "status_detail.amount_detail.avg_exec_price"))
            if "fill" in text and "partial" not in text:
                status = "filled"
            elif "reject" in text:
                status = "rejected"
            elif ("cancel" in text or "expire" in text) and "pending" not in text:
                status = "cancelled"
            else:
                status = "open"
            return {"status": status, "filled_units": str(filled) if filled is not None else None,
                    "filled_price": str(price) if price is not None else None}
        return None
