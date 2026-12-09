"""Performance vs SPY (plan 3.1): the daily run refreshes prices, simulates each
portfolio and stores a labelled hypothetical result."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.congress.Common import SourceError
from app.models.PerformanceModel import PortfolioPerformance, PriceHistory
from app.models.PortfolioModel import Portfolio, PortfolioHolding
from app.models.UserModel import User
from app.performance.Simulate import BENCHMARK
from app.prices.Providers import PriceProvider
from app.services.PerformanceService import PerformanceService
from tests.helpers import auth_headers

TODAY = date.today()


def _weekdays(first: date, last: date):
    day = first
    while day <= last:
        if day.weekday() < 5:
            yield day.isoformat()
        day += timedelta(days=1)


class FakeProvider(PriceProvider):
    name = "fake"
    licensed = True
    batch = 2

    def __init__(self, series: dict, fail: bool = False):
        self.series, self.fail, self.asked = series, fail, []

    def daily_closes(self, symbols, start, end):
        self.asked.append(list(symbols))
        if self.fail:
            raise SourceError("down")
        return {s: self.series[s] for s in symbols if s in self.series}


def _stepped(before: float, after: float, change: date) -> dict:
    first = TODAY - timedelta(days=420)
    return {d: (after if d >= change.isoformat() else before) for d in _weekdays(first, TODAY)}


async def _curated(session, holdings: dict, days_old: int = 400) -> Portfolio:
    ticker_suffix = uuid.uuid4().hex[:3].upper()
    p = Portfolio(name=f"Curated {ticker_suffix}", is_active=True,
                  created_at=datetime.now(timezone.utc) - timedelta(days=days_old))
    session.add(p)
    await session.flush()
    for t, pct in holdings.items():
        session.add(PortfolioHolding(portfolio_id=p.id, ticker=t, target_pct=Decimal(str(pct))))
    await session.commit()
    return p


def _tickers():
    tag = uuid.uuid4().hex[:3].upper()
    return f"A{tag}", f"B{tag}"


async def test_daily_run_stores_hypothetical_performance(client, session):
    a, b = _tickers()
    portfolio = await _curated(session, {a: 50, b: 50})
    jump = TODAY - timedelta(days=60)
    provider = FakeProvider({a: _stepped(100, 130, jump), b: _stepped(100, 110, jump),
                             BENCHMARK: _stepped(400, 440, jump)})
    summary = await PerformanceService(session, lambda: provider).run()
    assert summary["price_source"] == "fake" and summary["stored"] >= 1

    row = await session.get(PortfolioPerformance, portfolio.id)
    assert row.basis == "holdings_history" and row.reliable and row.full_period
    assert row.return_pct == Decimal("20.00") and row.benchmark_pct == Decimal("10.00")
    await session.refresh(portfolio)
    assert portfolio.return_1y == Decimal("20.00")  # a full-year run fills the 1y figure
    assert portfolio.return_1m == Decimal("0.00") and portfolio.total_return_pct == Decimal("20.00")

    user = User(email=f"{uuid.uuid4().hex[:8]}@twintrades.dev", username=f"u{uuid.uuid4().hex[:8]}", password_hash="x")
    session.add(user)
    await session.commit()
    headers = await auth_headers(session, user)
    body = (await client.get(f"/portfolios/{portfolio.id}/performance", headers=headers)).json()
    assert body["return_pct"] == "20.00" and body["benchmark"] == "SPY" and body["benchmark_pct"] == "10.00"
    assert body["label"].startswith("Hypothetical") and "past performance" in body["label"]
    assert body["series"][0]["value"] == 100.0 and body["series"][0]["benchmark"] == 100.0


async def test_prices_are_replaced_whole_and_not_refetched_too_soon(session):
    a, b = _tickers()
    await _curated(session, {a: 100})
    old = {d: 50.0 for d in _weekdays(TODAY - timedelta(days=10), TODAY)}
    service = PerformanceService(session, lambda: FakeProvider({a: old}))
    await service.sync_prices([a, b], TODAY - timedelta(days=30), TODAY)
    row = await session.get(PriceHistory, a)
    assert row.status == "ok" and json.loads(row.closes) == old
    assert (await session.get(PriceHistory, b)).status == "missing"

    # Re-based after a split: the new series replaces the old one entirely.
    split = {d: 5.0 for d in _weekdays(TODAY - timedelta(days=5), TODAY)}
    again = FakeProvider({a: split})
    await PerformanceService(session, lambda: again).sync_prices([a, b], TODAY - timedelta(days=30), TODAY)
    assert again.asked == []                                       # fetched under 20 hours ago
    row.fetched_at = datetime.now(timezone.utc) - timedelta(hours=21)
    await session.commit()
    await PerformanceService(session, lambda: again).sync_prices([a, b], TODAY - timedelta(days=30), TODAY)
    assert again.asked == [[a]]                                    # the missing one waits a week
    await session.refresh(row)
    assert json.loads(row.closes) == split


async def test_a_provider_outage_changes_nothing(session):
    a, _ = _tickers()
    result = await PerformanceService(session, lambda: FakeProvider({}, fail=True)).sync_prices(
        [a], TODAY - timedelta(days=30), TODAY)
    assert result["prices_fetched"] == 0
    assert await session.get(PriceHistory, a) is None


async def test_no_provider_means_no_fetching(session):
    result = await PerformanceService(session, lambda: None).sync_prices(["SPY"], TODAY, TODAY)
    assert result == {"prices_fetched": 0, "prices_due": 1, "price_source": None}


async def test_unreliable_results_are_kept_off_the_cards(session):
    a, b = _tickers()
    portfolio = await _curated(session, {a: 50, b: 50})
    provider = FakeProvider({a: _stepped(100, 130, TODAY - timedelta(days=60)),
                             BENCHMARK: _stepped(400, 440, TODAY - timedelta(days=60))})   # b has no price
    await PerformanceService(session, lambda: provider).run()
    row = await session.get(PortfolioPerformance, portfolio.id)
    assert not row.reliable and row.coverage == Decimal("0.500")
    await session.refresh(portfolio)
    assert portfolio.return_1m is None and portfolio.total_return_pct is None


async def test_performance_404s_until_computed(client, session):
    portfolio = await _curated(session, {"ZZZZ": 100})
    user = User(email=f"{uuid.uuid4().hex[:8]}@twintrades.dev", username=f"u{uuid.uuid4().hex[:8]}", password_hash="x")
    session.add(user)
    await session.commit()
    r = await client.get(f"/portfolios/{portfolio.id}/performance", headers=await auth_headers(session, user))
    assert r.status_code == 404


async def test_job_is_off_by_default():
    from app.jobs.PortfolioSync import sync_portfolio_returns
    await sync_portfolio_returns()   # returns without touching the database or the network
