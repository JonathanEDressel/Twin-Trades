"""Hypothetical performance (plan 3.1): the simulation only uses what was known at the time.
Ported from the desktop app's test_returns.py, plus holdings-history and 13F schedules."""
from datetime import date, timedelta

import pytest

from app.performance import Simulate as S
from app.performance import Sources
from app.prices.Providers import AlpacaDataProvider, get_provider, parse_chart, yahoo_symbol

START = date(2026, 1, 5)       # a Monday
END = date(2026, 6, 30)


def weekdays(first: date, last: date):
    day = first
    while day <= last:
        if day.weekday() < 5:
            yield day.isoformat()
        day += timedelta(days=1)


def flat(price=100.0, first=START - timedelta(days=30), last=END):
    return {d: price for d in weekdays(first, last)}


def stepped(before, after, change_day, first=START - timedelta(days=30), last=END):
    return {d: (after if d >= change_day else before) for d in weekdays(first, last)}


def trade(ticker, tx_type, tx_date, disclosed, low=1001, high=15000, member_id=1):
    return {"member_id": member_id, "ticker": ticker, "tx_type": tx_type, "tx_date": tx_date,
            "disclosed_date": disclosed, "amount_low": low, "amount_high": high, "owner": "self", "asset_type": "ST"}


def run(trades_by_member, closes, weekly=False):
    events, weights_for = Sources.congress(trades_by_member, 24, 15)
    return S.simulate(events, weights_for, S.Prices(closes), START, END, weekly=weekly)


# ── Congress (ported) ───────────────────────────────────────────────────────

def test_follower_buys_after_disclosure_not_on_trade_date():
    closes = {"AAA": stepped(100, 200, "2026-01-20"), "SPY": flat()}
    result = run({1: [trade("AAA", "buy", "2026-01-02", "2026-02-02")]}, closes)
    assert result["start"] == "2026-02-03"
    assert abs(result["return_pct"]) < 1e-6
    assert not result["full_period"]


def test_gain_after_disclosure_counts_and_spy_is_the_benchmark():
    closes = {"AAA": stepped(100, 150, "2026-03-02"), "SPY": stepped(400, 440, "2026-03-02")}
    result = run({1: [trade("AAA", "buy", "2025-11-01", "2025-12-01")]}, closes)
    assert result["start"] == START.isoformat() and result["full_period"]
    assert abs(result["return_pct"] - 50.0) < 1e-6
    assert abs(result["benchmark_pct"] - 10.0) < 1e-6
    assert result["reliable"] and result["coverage"] == 1.0
    assert result["series"][0]["value"] == 100.0 and result["series"][0]["benchmark"] == 100.0
    assert result["series"][-1]["benchmark"] == pytest.approx(110.0)


def test_disclosed_sale_moves_money_out():
    closes = {"AAA": stepped(100, 50, "2026-04-01"), "BBB": stepped(100, 120, "2026-04-01"), "SPY": flat()}
    trades = [trade("AAA", "buy", "2025-11-01", "2025-12-01"), trade("BBB", "buy", "2025-11-01", "2025-12-01"),
              trade("AAA", "sell_full", "2026-02-20", "2026-03-02")]
    result = run({1: trades}, closes)
    assert abs(result["return_pct"] - 20.0) < 1e-6
    assert result["rebalances"] == 2


def test_selling_everything_holds_cash():
    closes = {"AAA": stepped(100, 10, "2026-04-01"), "SPY": flat()}
    trades = [trade("AAA", "buy", "2025-11-01", "2025-12-01"), trade("AAA", "sell_full", "2026-02-20", "2026-03-02")]
    assert abs(run({1: trades}, closes)["return_pct"]) < 1e-6


def test_unpriced_stock_is_left_out_and_lowers_coverage():
    closes = {"AAA": stepped(100, 110, "2026-03-02"), "SPY": flat()}
    trades = [trade("AAA", "buy", "2025-11-01", "2025-12-01"), trade("NOPRICE", "buy", "2025-11-01", "2025-12-01")]
    result = run({1: trades}, closes)
    assert abs(result["return_pct"] - 10.0) < 1e-6
    assert result["coverage"] == 0.5 and not result["reliable"]


def test_too_little_history_gives_nothing():
    closes = {"AAA": flat(), "SPY": flat()}
    assert run({1: [trade("AAA", "buy", "2026-06-01", "2026-06-20")]}, closes) is None
    assert run({1: []}, closes) is None


def test_group_rebalances_at_most_weekly():
    closes = {s: flat() for s in ("AAA", "BBB", "CCC", "SPY")}
    trades = {1: [trade("AAA", "buy", "2025-11-01", "2025-12-01", member_id=1)],
              2: [trade("BBB", "buy", "2026-02-02", "2026-02-03", member_id=2)],
              3: [trade("CCC", "buy", "2026-02-02", "2026-02-04", member_id=3)]}
    assert (run(trades, closes, weekly=True)["rebalances"], run(trades, closes)["rebalances"]) == (2, 3)


def test_period_returns():
    closes = {"AAA": stepped(100, 120, "2026-06-25"), "SPY": flat()}
    result = run({1: [trade("AAA", "buy", "2025-11-01", "2025-12-01")]}, closes)
    assert result["periods"]["1w"] == pytest.approx(20.0)
    assert result["periods"]["1m"] == pytest.approx(20.0)
    assert result["periods"]["1y"] is None          # history is shorter than a year


# ── Holdings history (curated portfolios) ───────────────────────────────────

def test_holdings_history_is_rebuilt_backwards():
    current = {"BBB": 100.0}
    history = [
        {"day": "2026-03-02", "ticker": "AAA", "change_type": "removed", "target_pct": 50, "old_target_pct": None},
        {"day": "2026-03-02", "ticker": "BBB", "change_type": "changed", "target_pct": 100, "old_target_pct": 50},
        {"day": "2026-01-02", "ticker": "AAA", "change_type": "added", "target_pct": 50, "old_target_pct": None},
        {"day": "2026-01-02", "ticker": "BBB", "change_type": "added", "target_pct": 50, "old_target_pct": None},
    ]
    snapshots = Sources.holdings_history(current, history, "2025-12-15")
    assert snapshots == [("2026-01-02", {"AAA": 0.5, "BBB": 0.5}), ("2026-03-02", {"BBB": 1.0})]


def test_a_curated_portfolio_follows_its_changes_from_the_next_day():
    snapshots = [("2026-01-02", {"AAA": 1.0}), ("2026-03-02", {"BBB": 1.0})]
    closes = {"AAA": stepped(100, 50, "2026-04-01"), "BBB": stepped(100, 130, "2026-04-01"), "SPY": flat()}
    events, weights_for = Sources.changes(snapshots)
    result = S.simulate(events, weights_for, S.Prices(closes), START, END)
    assert abs(result["return_pct"] - 30.0) < 1e-6 and result["rebalances"] == 2


def test_portfolio_without_history_uses_creation_day():
    assert Sources.holdings_history({"AAA": 60, "BBB": 40}, [], "2026-02-01") == [
        ("2026-02-01", {"AAA": 0.6, "BBB": 0.4})]


# ── Prices ──────────────────────────────────────────────────────────────────

def test_yahoo_chart_parsing_and_symbols():
    assert yahoo_symbol("BRK.B") == "BRK-B"
    data = {"chart": {"result": [{"meta": {"gmtoffset": -18000},
                                  "timestamp": [1767364200, 1767623400, 1767709800],
                                  "indicators": {"quote": [{"close": [10, 11, None]}],
                                                 "adjclose": [{"adjclose": [9.5, None, 12.25]}]}}]}}
    assert parse_chart(data) == {"2026-01-02": 9.5, "2026-01-06": 12.25}
    assert parse_chart({"chart": {"result": None}}) == {}


class _Settings:
    def __init__(self, **kw):
        self.PRICE_PROVIDER = kw.get("PRICE_PROVIDER", "auto")
        self.ALPACA_DATA_KEY_ID = kw.get("key", "")
        self.ALPACA_DATA_SECRET_KEY = kw.get("secret", "")
        self.ALPACA_DATA_FEED = "iex"
        self.ENV = kw.get("ENV", "development")


def test_yahoo_is_never_used_in_production():
    assert get_provider(_Settings(ENV="development")).name == "yahoo"
    assert get_provider(_Settings(ENV="production")) is None
    assert get_provider(_Settings(ENV="production", PRICE_PROVIDER="yahoo")) is None
    assert get_provider(_Settings(ENV="production", key="k", secret="s")).name == "alpaca"
    assert get_provider(_Settings(PRICE_PROVIDER="none")) is None


def test_production_refuses_to_start_with_yahoo():
    from app.helper.Config import Settings, settings_problems
    s = Settings(ENV="production", PRICE_PROVIDER="yahoo", JWT_SECRET="x" * 40, DB_PASSWORD="a-strong-password-1",
                 API_BASE_URL="https://api.example.com")
    assert any("PRICE_PROVIDER" in p for p in settings_problems(s))


def test_alpaca_bars_are_parsed_and_paged():
    import json

    import requests

    class Resp:
        def __init__(self, body):
            self.status_code, self.content = 200, json.dumps(body).encode()

    class Http:
        def __init__(self):
            self.session = requests.Session()
            self.calls = []

        def get(self, url, params=None, **kw):
            self.calls.append(dict(params))
            if "page_token" not in params:
                return Resp({"bars": {"AAPL": [{"t": "2026-01-02T05:00:00Z", "c": 250.5}],
                                      "EVIL": [{"t": "2026-01-02T05:00:00Z", "c": 1}]},
                             "next_page_token": "p2"})
            return Resp({"bars": {"AAPL": [{"t": "2026-01-05T05:00:00Z", "c": 251.0}, {"t": "bad", "c": -1}],
                                  "SPY": [{"t": "2026-01-05T05:00:00Z", "c": 600}]}, "next_page_token": None})

    http = Http()
    provider = AlpacaDataProvider("key", "secret", http=http)
    out = provider.daily_closes(["AAPL", "SPY"], date(2026, 1, 1), date(2026, 1, 9))
    assert out == {"AAPL": {"2026-01-02": 250.5, "2026-01-05": 251.0}, "SPY": {"2026-01-05": 600.0}}
    assert http.calls[0]["adjustment"] == "all" and http.calls[1]["page_token"] == "p2"
    assert http.session.headers["APCA-API-KEY-ID"] == "key"
