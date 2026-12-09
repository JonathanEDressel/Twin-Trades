"""Robinhood's sign-in steps and order routing, against a fake Robinhood API and a fake
robin_stocks (no network)."""
import sys
import types
from decimal import Decimal

import pytest

from app.brokerages.robinhood import Auth
from app.brokerages.robinhood import Connector as C
from app.direct.Session import DirectError


class _Resp:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


class FakeHttp:
    """Scripted Robinhood: answers by (method, path suffix)."""

    def __init__(self, script: dict):
        self.script = {k: list(v) if isinstance(v, list) else [v] for k, v in script.items()}
        self.calls = []

    def _answer(self, method, url, body):
        self.calls.append((method, url.replace(Auth.API, ""), body))
        for (m, suffix), answers in self.script.items():
            if m == method and url.endswith(suffix):
                return _Resp(answers.pop(0) if len(answers) > 1 else answers[0])
        raise AssertionError(f"unexpected {method} {url}")

    def post(self, url, timeout=None, data=None, json=None):
        return self._answer("POST", url, data or json)

    def get(self, url, timeout=None):
        return self._answer("GET", url, None)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(Auth.time, "sleep", lambda s: None)


TOKEN = {"access_token": "AT", "refresh_token": "RT", "token_type": "Bearer", "expires_in": 86400}


def test_a_plain_sign_in_returns_tokens_without_the_password():
    http = FakeHttp({("POST", "/oauth2/token/"): TOKEN})
    out = Auth.start(http, "ann", "pw", device_token="D")
    assert out["status"] == "connected"
    assert out["session"]["access_token"] == "AT" and out["session"]["device_token"] == "D"
    assert "pw" not in str(out)


def test_authenticator_code_is_a_second_step():
    http = FakeHttp({("POST", "/oauth2/token/"): [{"mfa_required": True}, TOKEN]})
    first = Auth.start(http, "ann", "pw", device_token="D")
    assert first == {"status": "needs_code", "state": {"device_token": "D", "stage": "mfa", "kind": "app"}}
    second = Auth.resume(http, "ann", "pw", first["state"], "123456")
    assert second["status"] == "connected"
    assert http.calls[-1][2]["mfa_code"] == "123456"


def test_a_text_message_challenge_follows_the_verification_workflow():
    http = FakeHttp({
        ("POST", "/oauth2/token/"): [{"verification_workflow": {"id": "W"}}, TOKEN],
        ("POST", "/pathfinder/user_machine/"): {"id": "M"},
        ("GET", "/pathfinder/inquiries/M/user_view/"): {"context": {"sheriff_challenge": {"id": "CH", "type": "sms"}}},
        ("POST", "/challenge/CH/respond/"): [{"status": "failed"}, {"status": "validated"}],
        ("POST", "/pathfinder/inquiries/M/user_view/"): {"type_context": {"result": "workflow_status_approved"}},
    })
    first = Auth.start(http, "ann", "pw", device_token="D")
    assert first["status"] == "needs_code" and first["state"]["kind"] == "sms"
    assert first["state"]["machine_id"] == "M" and first["state"]["challenge_id"] == "CH"
    wrong = Auth.resume(http, "ann", "pw", first["state"], "000000")
    assert wrong["status"] == "needs_code" and wrong["wrong_code"]
    ok = Auth.resume(http, "ann", "pw", first["state"], "111111")
    assert ok["status"] == "connected"


def test_an_app_prompt_waits_for_approval():
    http = FakeHttp({
        ("POST", "/oauth2/token/"): [{"verification_workflow": {"id": "W"}}, TOKEN],
        ("POST", "/pathfinder/user_machine/"): {"id": "M"},
        ("GET", "/pathfinder/inquiries/M/user_view/"): {"context": {"sheriff_challenge": {"id": "CH", "type": "prompt"}}},
        ("GET", "/push/CH/get_prompts_status/"): [{"challenge_status": "issued"}, {"challenge_status": "validated"}],
        ("POST", "/pathfinder/inquiries/M/user_view/"): {"verification_workflow": {"workflow_status": "workflow_status_approved"}},
    })
    first = Auth.start(http, "ann", "pw", device_token="D")
    assert first["status"] == "needs_approval"
    assert Auth.resume(http, "ann", "pw", first["state"], None)["status"] == "needs_approval"
    assert Auth.resume(http, "ann", "pw", first["state"], None)["status"] == "connected"


def test_a_wrong_password_fails_and_refresh_can_end():
    http = FakeHttp({("POST", "/oauth2/token/"): {"detail": "Unable to log in with provided credentials."}})
    with pytest.raises(Auth.AuthError) as e:
        Auth.start(http, "ann", "bad", device_token="D")
    assert e.value.kind == "sign_in_failed"
    assert Auth.refresh(http, {"refresh_token": "RT", "device_token": "D"}) is None
    assert Auth.refresh(FakeHttp({("POST", "/oauth2/token/"): TOKEN}), {"refresh_token": "RT"})["access_token"] == "AT"


# ── Buying power (the desktop app's rule) ───────────────────────────────────

@pytest.mark.parametrize("profile, expected", [
    ({"buying_power": "5000", "margin_balances": {"unallocated_margin_cash": "1200.50"}}, "1200.50"),
    ({"buying_power": "800", "cash_balances": {"buying_power": "900"}}, "800.00"),
    ({"buying_power": "900", "portfolio_cash": "700", "cash_held_for_orders": "100"}, "600.00"),
    ({"buying_power": "100", "margin_balances": {"unallocated_margin_cash": "-50"}}, "0.00"),
])
def test_cash_buying_power_never_counts_margin(profile, expected):
    assert C.cash_buying_power(profile) == Decimal(expected)


# ── Orders through robin_stocks ─────────────────────────────────────────────

@pytest.fixture
def fake_rh(monkeypatch):
    calls = []
    orders = types.SimpleNamespace(
        order=lambda *a, **k: calls.append(("order", a, k)) or {"id": "O1"},
        order_buy_fractional_by_quantity=lambda *a, **k: calls.append(("buy_qty", a, k)) or {"id": "O2"},
        order_sell_fractional_by_quantity=lambda *a, **k: calls.append(("sell_qty", a, k)) or {"id": "O3"},
        order_buy_fractional_by_price=lambda *a, **k: calls.append(("buy_usd", a, k)) or {"id": "O4"},
        get_stock_order_info=lambda oid: {"id": oid, "state": "filled", "cumulative_quantity": "2.5",
                                          "average_price": "101.20"},
    )
    rh = types.SimpleNamespace(
        orders=orders,
        profiles=types.SimpleNamespace(load_account_profile=lambda account_number=None: {
            "account_number": "5RH1", "type": "cash", "buying_power": "50", "cash_balances": {"buying_power": "40"}}),
        account=types.SimpleNamespace(get_open_stock_positions=lambda account_number=None: [
            {"quantity": "3.0000", "instrument": "https://api.robinhood.com/instruments/x/"},
            {"quantity": "0.0000", "instrument": "https://api.robinhood.com/instruments/y/"}]),
        stocks=types.SimpleNamespace(get_symbol_by_url=lambda url: "spy"),
    )
    conn = C.RobinhoodConnector({"session": {"access_token": "A"}, "account_number": "5RH1"})
    conn._rh = rh
    return conn, calls


def test_whole_fractional_and_dollar_orders(fake_rh):
    conn, calls = fake_rh
    assert conn.place("aapl", "buy", units="2")["broker_order_id"] == "O1"
    conn.place("AAPL", "sell", units="0.5")
    conn.place("AAPL", "buy", notional="25.004")
    kinds = [c[0] for c in calls]
    assert kinds == ["order", "sell_qty", "buy_usd"]
    assert calls[0][1] == ("AAPL", 2, "buy") and calls[0][2]["account_number"] == "5RH1"
    assert calls[2][1] == ("AAPL", 25.0) and all(c[2]["timeInForce"] == "gfd" for c in calls)
    with pytest.raises(DirectError):
        conn.place("AAPL", "sell", notional="10")       # dollar sells aren't offered
    with pytest.raises(DirectError):
        conn.place("AAPL", "short", units="1")


def test_positions_status_and_cash(fake_rh):
    conn, _ = fake_rh
    assert conn.positions() == [{"ticker": "SPY", "quantity": "3.0000", "price": None}]
    assert conn.order_status("O1") == {"status": "filled", "filled_units": "2.5", "filled_price": "101.20"}
    assert conn.buying_power() == "40.00"
    assert conn.accounts() == [{"number": "5RH1", "name": "Individual", "retirement": False}]


def test_a_refused_order_gives_a_plain_reason(fake_rh):
    conn, _ = fake_rh
    conn._rh.orders.order = lambda *a, **k: {"detail": "Not enough buying power."}
    with pytest.raises(DirectError) as e:
        conn.place("AAPL", "buy", units="1")
    assert "isn't enough cash" in e.value.message and "Not enough" not in e.value.message


def test_robin_stocks_has_what_the_connector_uses():
    import robin_stocks.robinhood as rh
    from robin_stocks.robinhood import helper
    for name in ("order", "order_buy_fractional_by_quantity", "order_sell_fractional_by_quantity",
                 "order_buy_fractional_by_price", "get_stock_order_info"):
        assert callable(getattr(rh.orders, name))
    assert callable(rh.profiles.load_account_profile) and callable(rh.account.get_open_stock_positions)
    assert callable(rh.stocks.get_symbol_by_url)
    assert callable(helper.update_session) and callable(helper.set_login_state) and callable(helper.set_output)
    from robin_stocks.robinhood.authentication import generate_device_token
    assert len(generate_device_token()) > 20
    assert "robin_stocks" in sys.modules
