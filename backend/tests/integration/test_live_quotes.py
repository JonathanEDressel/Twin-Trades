"""Order previews price from live quotes through one shared, short-lived cache."""
import asyncio
from types import SimpleNamespace

import pytest

from app.congress.Common import SourceError
from app.prices.Providers import AlpacaDataProvider, snapshot_price
from app.prices.Quotes import QuoteCache, QuotesUnavailable


class FakeProvider:
    name = "fake"

    def __init__(self, prices=None, fail=False):
        self.prices = prices or {}
        self.fail = fail
        self.calls: list[list[str]] = []

    def latest_prices(self, symbols):
        self.calls.append(list(symbols))
        if self.fail:
            raise SourceError("down")
        return {s: self.prices[s] for s in symbols if s in self.prices}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


async def test_cached_for_a_minute_then_fetched_again():
    provider, clock = FakeProvider({"AAPL": 190.5, "MSFT": 410}), Clock()
    cache = QuoteCache(lambda: provider, ttl=60, clock=clock)
    first = await cache.get(["aapl", "MSFT"])
    assert {k: str(v) for k, v in first.items()} == {"AAPL": "190.5", "MSFT": "410"}
    await cache.get(["AAPL"])
    assert len(provider.calls) == 1                      # served from the cache
    clock.now += 61
    await cache.get(["AAPL"])
    assert provider.calls[-1] == ["AAPL"] and len(provider.calls) == 2


async def test_only_missing_symbols_are_fetched_and_unknown_ones_remembered():
    provider = FakeProvider({"AAPL": 190})
    cache = QuoteCache(lambda: provider, ttl=60, clock=Clock())
    assert set(await cache.get(["AAPL", "ZZZZ"])) == {"AAPL"}
    await cache.get(["AAPL", "ZZZZ"])                    # ZZZZ is known to be unknown for a minute
    assert len(provider.calls) == 1
    await cache.get(["AAPL", "NVDA"])
    assert provider.calls[-1] == ["NVDA"]


async def test_concurrent_previews_share_one_fetch():
    provider = FakeProvider({"AAPL": 190, "MSFT": 410})
    cache = QuoteCache(lambda: provider, ttl=60, clock=Clock())
    results = await asyncio.gather(*[cache.get(["AAPL", "MSFT"]) for _ in range(25)])
    assert all(len(r) == 2 for r in results)
    assert len(provider.calls) == 1


async def test_failure_is_never_cached_or_served_stale():
    provider, clock = FakeProvider({"AAPL": 190}), Clock()
    cache = QuoteCache(lambda: provider, ttl=60, clock=clock)
    await cache.get(["AAPL"])
    clock.now += 61
    provider.fail = True
    with pytest.raises(QuotesUnavailable):
        await cache.get(["AAPL"])                        # the old price isn't used for a new order
    provider.fail = False
    assert "AAPL" in await cache.get(["AAPL"])


async def test_no_provider_is_unavailable():
    cache = QuoteCache(lambda: None, ttl=60, clock=Clock())
    with pytest.raises(QuotesUnavailable):
        await cache.get(["AAPL"])


async def test_direct_preview_without_prices_is_a_clear_503(monkeypatch):
    from app.brokerages.robinhood.Adapter import RobinhoodDirectAdapter
    from app.helper.ErrorHandler import AppError
    import app.prices.Quotes as quotes

    monkeypatch.setattr(quotes, "quote_cache", QuoteCache(lambda: None, ttl=60, clock=Clock()))
    with pytest.raises(AppError) as err:
        await RobinhoodDirectAdapter().get_quotes(SimpleNamespace(), ["AAPL"])
    assert err.value.status_code == 503 and err.value.code == "PRICES_UNAVAILABLE"


def test_snapshot_price_prefers_the_latest_trade():
    assert snapshot_price({"latestTrade": {"p": 191.2}, "dailyBar": {"c": 190}, "prevDailyBar": {"c": 188}}) == 191.2
    assert snapshot_price({"latestTrade": {}, "dailyBar": {"c": 190}, "prevDailyBar": {"c": 188}}) == 190
    assert snapshot_price({"prevDailyBar": {"c": 188}}) == 188
    assert snapshot_price({"latestTrade": {"p": 0}}) is None


def test_alpaca_snapshots_request_and_parse():
    sent = []

    class Http:
        session = SimpleNamespace(headers={})

        def get(self, url, params=None, max_bytes=None):
            sent.append((url, params))
            body = b'{"AAPL": {"latestTrade": {"p": 191.25}}, "EVIL": {"latestTrade": {"p": 1}}, "MSFT": null}'
            return SimpleNamespace(status_code=200, content=body)

    provider = AlpacaDataProvider("k", "s", feed="iex", http=Http())
    assert provider.latest_prices(["AAPL", "MSFT"]) == {"AAPL": 191.25}   # unasked symbols ignored
    url, params = sent[0]
    assert url == "https://data.alpaca.markets/v2/stocks/snapshots"
    assert params == {"symbols": "AAPL,MSFT", "feed": "iex"}


def test_alpaca_error_raises():
    class Http:
        session = SimpleNamespace(headers={})

        def get(self, url, params=None, max_bytes=None):
            return SimpleNamespace(status_code=429, content=b"")

    with pytest.raises(SourceError):
        AlpacaDataProvider("k", "s", http=Http()).latest_prices(["AAPL"])
