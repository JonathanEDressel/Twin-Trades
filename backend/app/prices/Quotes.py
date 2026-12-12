"""Live prices for order previews, shared by every request in this process.

One provider instance and one lock: concurrent previews wait for a single fetch instead of each
calling the provider (Alpaca's free plan allows about 200 requests a minute for the whole app).
Prices are kept for QUOTE_TTL_SECONDS; a symbol the provider doesn't know is remembered as
unknown for the same time. A failed fetch is never cached and never served stale: the caller
gets QuotesUnavailable and the user is asked to try again, rather than orders quietly dropping out.
"""
import asyncio
import time
from decimal import Decimal
from typing import Optional

from app.helper.Config import settings
from app.helper.Logger import logger
from app.prices.Providers import PriceProvider, get_provider

QUOTE_TTL_SECONDS = 60
MAX_SYMBOLS = 500


class QuotesUnavailable(Exception):
    """No price provider is configured, or it didn't answer."""


class QuoteCache:
    def __init__(self, provider_factory=None, ttl: float = QUOTE_TTL_SECONDS, clock=time.monotonic):
        self._factory = provider_factory or (lambda: get_provider(settings))
        self._provider: Optional[PriceProvider] = None
        self._ttl = ttl
        self._clock = clock
        self._entries: dict[str, tuple[Optional[Decimal], float]] = {}   # symbol -> (price or None, fetched)
        self._lock: Optional[asyncio.Lock] = None

    def _fresh(self, symbol: str) -> bool:
        entry = self._entries.get(symbol)
        return entry is not None and self._clock() - entry[1] < self._ttl

    def _answer(self, symbols: list[str]) -> dict[str, Decimal]:
        out = {}
        for s in symbols:
            entry = self._entries.get(s)
            if entry and entry[0] is not None and self._clock() - entry[1] < self._ttl:
                out[s] = entry[0]
        return out

    async def get(self, tickers: list[str]) -> dict[str, Decimal]:
        """{SYMBOL: price} for the symbols the provider knows; QuotesUnavailable if it can't answer."""
        symbols = sorted({t.upper() for t in tickers if t})[:MAX_SYMBOLS]
        if not symbols:
            return {}
        if all(self._fresh(s) for s in symbols):
            return self._answer(symbols)
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            missing = [s for s in symbols if not self._fresh(s)]   # another request may have just fetched them
            if missing:
                if self._provider is None:
                    self._provider = self._factory()
                if self._provider is None:
                    raise QuotesUnavailable("no price provider is configured")
                try:
                    prices = await asyncio.to_thread(self._provider.latest_prices, missing)
                except Exception as e:  # noqa: BLE001 - any provider failure means "try again"
                    logger.warning("quotes_unavailable", provider=self._provider.name, error_type=type(e).__name__)
                    raise QuotesUnavailable("the price provider didn't answer") from None
                now = self._clock()
                for s in missing:
                    value = prices.get(s)
                    self._entries[s] = (Decimal(str(value)) if value else None, now)
                if len(self._entries) > 5000:   # drop expired entries now and then
                    self._entries = {k: v for k, v in self._entries.items() if now - v[1] < self._ttl}
            return self._answer(symbols)


quote_cache = QuoteCache()
