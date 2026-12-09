"""Robinhood through robin_stocks (ported from JonathanEDressel/TwinTrades RobinhoodBroker).

Runs only inside a DirectSession child process (app/direct/Session.py): one user, one
short-lived process, network limited to robinhood.com. robin_stocks keeps one global HTTP
session; in this process it only ever holds this user's token.

Two ways in:
  * linking: {"username", "password", "state"?} - the sign-in steps in Auth.py. A step
    that needs the user raises DirectError(needs_code | needs_approval) with the step
    state in `detail`; the API seals it and the phone sends it back with the code.
  * trading: {"session", "account_number"} - the stored tokens, refreshed when they're
    close to expiring. session_state() hands refreshed tokens back to be sealed again.

Stocks and ETFs only, market orders for the day. Whole shares go through a regular order;
fractions through Robinhood's fractional orders (regular market hours only).
"""
import io
import time
from decimal import Decimal, InvalidOperation
from typing import Optional

from app.brokerages.robinhood import Auth
from app.direct.Session import DirectError

REFRESH_MARGIN_SECONDS = 300


def _dec(value) -> Optional[Decimal]:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def cash_buying_power(profile: dict) -> Optional[Decimal]:
    """Cash the account can spend without borrowing (from the desktop app's rule).

    Robinhood's `buying_power` adds margin (Gold / Instant) and instant-deposit credit that
    hasn't arrived, so use the cash figure for the account type, never more than
    Robinhood's own number, and never below zero."""
    reported = _dec(profile.get("buying_power"))
    margin = profile.get("margin_balances") or {}
    cash_only = profile.get("cash_balances") or {}
    if margin.get("unallocated_margin_cash") is not None:
        cash = _dec(margin.get("unallocated_margin_cash"))
    elif cash_only.get("buying_power") is not None:
        cash = _dec(cash_only.get("buying_power"))
    else:
        cash = (_dec(profile.get("portfolio_cash") or profile.get("cash")) or Decimal("0")) - (
            _dec(profile.get("cash_held_for_orders")) or Decimal("0"))
    if cash is None:
        return reported
    if reported is not None:
        cash = min(cash, reported)
    return max(Decimal("0"), cash).quantize(Decimal("0.01"))


def order_state(state: Optional[str], filled: Optional[Decimal]) -> str:
    state = (state or "").lower()
    if state == "filled":
        return "filled"
    if state in ("cancelled", "canceled"):
        return "cancelled"
    if state in ("rejected", "failed"):
        return "rejected"
    return "open"


class RobinhoodConnector:

    def __init__(self, login: dict):
        self._login = dict(login)
        self._session: Optional[dict] = login.get("session")
        self._account = login.get("account_number") or None
        self._changed = False
        self._http = Auth.new_http()
        self._rh = None
        self._symbols: dict[str, str] = {}

    # ── Session ─────────────────────────────────────────────────────────────

    def sign_in(self, code: Optional[str] = None) -> None:
        try:
            if self._session:
                self._use_session()
            else:
                self._link_step(code)
        except Auth.AuthError as e:
            raise DirectError("unavailable" if e.kind == "unavailable" else "sign_in_failed") from None
        finally:
            self._login.pop("password", None)

    def _link_step(self, code: Optional[str]) -> None:
        username, password = self._login.get("username") or "", self._login.get("password") or ""
        state = self._login.get("state")
        result = (Auth.resume(self._http, username, password, state, code) if state
                  else Auth.start(self._http, username, password))
        if result["status"] == "connected":
            self._session, self._changed = result["session"], True
            self._activate()
            return
        step = result["state"]
        detail = {k: step.get(k) for k in ("stage", "kind", "machine_id", "challenge_id", "device_token")}
        if result["status"] == "needs_approval":
            raise DirectError("needs_approval", "Open the Robinhood app and approve this sign-in, then tap Continue.",
                              detail=detail)
        if result.get("wrong_code"):
            message = "That code didn't work. Try again."
        elif step.get("kind") == "app":
            message = "Enter the 6-digit code from the authenticator app you use for Robinhood."
        else:
            message = f"Robinhood sent a code by {'text message' if step.get('kind') == 'sms' else 'email'}. Enter it."
        raise DirectError("needs_code", message, detail=detail)

    def _use_session(self) -> None:
        if int(self._session.get("expires_at") or 0) < time.time() + REFRESH_MARGIN_SECONDS:
            self._refresh()
        self._activate()
        if not self._profile(quiet=True):
            # The token was refused although it hadn't expired: one refresh, then give up.
            self._refresh()
            self._activate()
            if not self._profile(quiet=True):
                raise DirectError("relink")

    def _refresh(self) -> None:
        refreshed = Auth.refresh(self._http, self._session)
        if not refreshed:
            raise DirectError("relink")
        self._session, self._changed = refreshed, True

    def _activate(self) -> None:
        import robin_stocks.robinhood as rh
        from robin_stocks.robinhood import helper
        helper.set_output(io.StringIO())     # robin_stocks prints errors; keep them out of logs
        helper.update_session("Authorization", f"{self._session['token_type']} {self._session['access_token']}")
        helper.set_login_state(True)
        self._rh = rh

    def close(self) -> None:
        if self._rh is not None:
            from robin_stocks.robinhood import helper
            helper.SESSION.headers.pop("Authorization", None)
            helper.set_login_state(False)
            self._rh = None
        self._session = None
        self._http.close()

    def _api(self):
        if self._rh is None:
            raise DirectError("unavailable")
        return self._rh

    def session_state(self) -> Optional[dict]:
        """The tokens to seal again, when they changed (new link or a refresh)."""
        return dict(self._session) if self._changed and self._session else None

    # ── Accounts ────────────────────────────────────────────────────────────

    def _profile(self, quiet: bool = False) -> dict:
        profile = self._api().profiles.load_account_profile(account_number=self._account) or {}
        if not isinstance(profile, dict) or not profile.get("account_number"):
            if quiet:
                return {}
            raise DirectError("broker_error")
        return profile

    def accounts(self) -> list[dict]:
        profile = self._profile()
        kind = (profile.get("brokerage_account_type") or profile.get("type") or "").lower()
        name = "Retirement" if "ira" in kind else "Individual"
        return [{"number": str(profile["account_number"]), "name": name, "retirement": "ira" in kind}]

    def _account_number(self) -> str:
        if not self._account:
            self._account = self.accounts()[0]["number"]
        return self._account

    def _symbol(self, instrument_url: str) -> Optional[str]:
        if instrument_url not in self._symbols:
            self._symbols[instrument_url] = self._api().stocks.get_symbol_by_url(instrument_url) or ""
        return self._symbols[instrument_url] or None

    def positions(self) -> list[dict]:
        rows = self._api().account.get_open_stock_positions(account_number=self._account_number()) or []
        out = []
        for p in rows:
            if not isinstance(p, dict):
                continue
            quantity = _dec(p.get("quantity")) or Decimal("0")
            symbol = self._symbol(p.get("instrument")) if quantity > 0 else None
            if not symbol:
                continue
            out.append({"ticker": symbol.upper(), "quantity": str(quantity), "price": None})
        return out

    def buying_power(self) -> Optional[str]:
        value = cash_buying_power(self._profile())
        return str(value) if value is not None else None

    # ── Orders ──────────────────────────────────────────────────────────────

    def place(self, ticker: str, action: str, units: Optional[str] = None, notional: Optional[str] = None) -> dict:
        """Shares (`units`), or dollars (`notional`, buys only) for a fractional buy."""
        if action not in ("buy", "sell"):
            raise DirectError("broker_error")
        rh, account, symbol = self._api(), self._account_number(), ticker.upper()
        if notional is not None:
            dollars = _dec(notional)
            if dollars is None or dollars <= 0 or action != "buy":
                raise DirectError("broker_error")
            result = rh.orders.order_buy_fractional_by_price(symbol, float(dollars.quantize(Decimal("0.01"))),
                                                            account_number=account, timeInForce="gfd")
            return self._placed(result)
        quantity = _dec(units)
        if quantity is None or quantity <= 0:
            raise DirectError("broker_error")
        if quantity == quantity.to_integral_value():
            result = rh.orders.order(symbol, int(quantity), action, account_number=account, timeInForce="gfd")
        else:
            fn = (rh.orders.order_buy_fractional_by_quantity if action == "buy"
                  else rh.orders.order_sell_fractional_by_quantity)
            result = fn(symbol, float(quantity), account_number=account, timeInForce="gfd")
        return self._placed(result)

    def _placed(self, result) -> dict:
        if not isinstance(result, dict) or not result.get("id"):
            raise DirectError("broker_error", self._rejection(result))
        return {"broker_order_id": str(result["id"]), "status": "submitted",
                "filled_price": None, "filled_units": None}

    @staticmethod
    def _rejection(result) -> str:
        """A plain reason for the common refusals; never Robinhood's own text."""
        text = str(result or "").lower()
        if "buying power" in text or "insufficient" in text:
            return "Robinhood says there isn't enough cash in this account for that order."
        if "market hours" in text or "market is closed" in text:
            return "Robinhood can't take this order while the market is closed."
        if "fractional" in text:
            return "Robinhood didn't accept a fractional order for this stock."
        return "Robinhood didn't accept the order."

    def order_status(self, broker_order_id: str) -> Optional[dict]:
        info = self._api().orders.get_stock_order_info(broker_order_id)
        if not isinstance(info, dict) or not info.get("id"):
            return None
        filled = _dec(info.get("cumulative_quantity"))
        price = _dec(info.get("average_price"))
        return {"status": order_state(info.get("state"), filled),
                "filled_units": str(filled) if filled is not None else None,
                "filled_price": str(price) if price is not None else None}
