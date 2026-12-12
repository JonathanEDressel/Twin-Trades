"""Daily adjusted closes from a market-data provider (synchronous; call from a worker thread).

Production must use a commercially licensed feed (`alpaca`: Alpaca Market Data under the
account's data agreement). Yahoo's public chart endpoint is unofficial and not licensed for
commercial use: it is a development fallback only, and is never chosen in production.
Only ticker symbols are ever sent.
"""
import json
from datetime import date, datetime, timezone
from typing import Dict, Optional
from urllib.parse import urlparse

from app.congress.Common import PoliteSession, SourceError

MAX_RESPONSE_BYTES = 8 * 1024 * 1024
ALLOWED_HOSTS = {"data.alpaca.markets", "query1.finance.yahoo.com"}

Closes = Dict[str, Dict[str, float]]
Prices = Dict[str, float]


def _check(url: str) -> None:
    parts = urlparse(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise SourceError("Refusing a price request outside the configured provider")


class PriceProvider:
    name = "none"
    licensed = False
    batch = 1

    def daily_closes(self, symbols: list[str], start: date, end: date) -> Closes:
        """{symbol: {YYYY-MM-DD: adjusted close}} for the symbols the provider knows."""
        raise NotImplementedError

    def latest_prices(self, symbols: list[str]) -> Prices:
        """{symbol: the latest price} for order estimates. Symbols the provider doesn't know are left out;
        a failed request raises SourceError (never a silent empty answer)."""
        raise NotImplementedError


class AlpacaDataProvider(PriceProvider):
    """Alpaca Market Data v2 daily bars, split- and dividend-adjusted (`adjustment=all`)."""
    name = "alpaca"
    licensed = True
    batch = 50
    URL = "https://data.alpaca.markets/v2/stocks/bars"
    SNAPSHOTS_URL = "https://data.alpaca.markets/v2/stocks/snapshots"
    SNAPSHOT_BATCH = 100

    def __init__(self, key_id: str, secret: str, feed: str = "iex", http: Optional[PoliteSession] = None):
        if not key_id or not secret:
            raise SourceError("Alpaca market data keys are not configured")
        self.http = http or PoliteSession(gap=0.35)    # well under 200 requests a minute
        self.http.session.headers.update({"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret})
        self.feed = feed if feed in ("iex", "sip") else "iex"

    def daily_closes(self, symbols: list[str], start: date, end: date) -> Closes:
        _check(self.URL)
        out: Closes = {}
        params = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start.isoformat(),
                  "end": end.isoformat(), "adjustment": "all", "feed": self.feed, "limit": 10000}
        for _ in range(50):     # pages
            response = self.http.get(self.URL, params=params, max_bytes=MAX_RESPONSE_BYTES)
            if response.status_code != 200:
                raise SourceError(f"Alpaca market data returned {response.status_code}")
            try:
                data = json.loads(response.content)
            except ValueError:
                raise SourceError("Alpaca market data wasn't valid JSON")
            bars_by_symbol = (data or {}).get("bars") or {}
            if not isinstance(bars_by_symbol, dict):
                raise SourceError("Alpaca market data returned an unexpected response")
            for symbol, bars in bars_by_symbol.items():
                if symbol not in symbols:
                    continue
                series = out.setdefault(symbol, {})
                for bar in bars or []:
                    close, stamp = bar.get("c"), str(bar.get("t") or "")[:10]
                    if isinstance(close, (int, float)) and close > 0 and len(stamp) == 10:
                        series[stamp] = round(float(close), 4)
            token = (data or {}).get("next_page_token")
            if not token:
                break
            params = {**params, "page_token": token}
        return out


    def latest_prices(self, symbols: list[str]) -> Prices:
        """Live prices from snapshots: the latest trade, else today's bar, else yesterday's close."""
        _check(self.SNAPSHOTS_URL)
        out: Prices = {}
        wanted = set(symbols)
        for i in range(0, len(symbols), self.SNAPSHOT_BATCH):
            chunk = symbols[i:i + self.SNAPSHOT_BATCH]
            response = self.http.get(self.SNAPSHOTS_URL, params={"symbols": ",".join(chunk), "feed": self.feed},
                                     max_bytes=MAX_RESPONSE_BYTES)
            if response.status_code != 200:
                raise SourceError(f"Alpaca market data returned {response.status_code}")
            try:
                data = json.loads(response.content)
            except ValueError:
                raise SourceError("Alpaca market data wasn't valid JSON")
            if not isinstance(data, dict):
                raise SourceError("Alpaca market data returned an unexpected response")
            for symbol, snap in data.items():
                if symbol in wanted and isinstance(snap, dict):
                    price = snapshot_price(snap)
                    if price is not None:
                        out[symbol] = price
        return out


def snapshot_price(snap: dict) -> Optional[float]:
    """The freshest positive price in an Alpaca snapshot."""
    for key, field in (("latestTrade", "p"), ("dailyBar", "c"), ("prevDailyBar", "c")):
        value = (snap.get(key) or {}).get(field)
        if isinstance(value, (int, float)) and value > 0:
            return round(float(value), 4)
    return None


def yahoo_symbol(ticker: str) -> str:
    """Disclosure tickers use BRK.B; Yahoo uses BRK-B."""
    return ticker.replace(".", "-").replace("/", "-")


def parse_chart(data: dict) -> Dict[str, float]:
    """{YYYY-MM-DD: adjusted close} from a Yahoo chart response. Days without a close are skipped."""
    result = ((data or {}).get("chart") or {}).get("result") or []
    if not result:
        return {}
    r = result[0]
    stamps = r.get("timestamp") or []
    offset = int((r.get("meta") or {}).get("gmtoffset") or 0)
    indicators = r.get("indicators") or {}
    adj = ((indicators.get("adjclose") or [{}])[0] or {}).get("adjclose")
    raw = ((indicators.get("quote") or [{}])[0] or {}).get("close")
    closes = adj if adj else raw
    out = {}
    for i, ts in enumerate(stamps):
        value = closes[i] if closes and i < len(closes) else None
        if value is None or value <= 0:
            continue
        day = datetime.fromtimestamp(ts + offset, tz=timezone.utc).date().isoformat()
        out[day] = round(float(value), 4)
    return out


class YahooDevProvider(PriceProvider):
    """Development only (not licensed for commercial use)."""
    name = "yahoo"
    licensed = False
    URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

    def __init__(self, http: Optional[PoliteSession] = None):
        self.http = http or PoliteSession(gap=0.5)

    def latest_prices(self, symbols: list[str]) -> Prices:
        return _yahoo_latest(self, symbols)

    def daily_closes(self, symbols: list[str], start: date, end: date) -> Closes:
        out: Closes = {}
        span = "2y" if (end - start).days > 365 else "1y"
        for symbol in symbols:
            url = self.URL.format(symbol=yahoo_symbol(symbol))
            _check(url)
            response = self.http.get(url, params={"range": span, "interval": "1d", "events": "div,split"},
                                     max_bytes=MAX_RESPONSE_BYTES)
            if response.status_code in (400, 404):
                continue
            if response.status_code != 200:
                raise SourceError(f"Prices returned {response.status_code}")
            try:
                closes = parse_chart(json.loads(response.content))
            except ValueError:
                raise SourceError("Prices weren't valid JSON")
            closes = {d: v for d, v in closes.items() if start.isoformat() <= d <= end.isoformat()}
            if closes:
                out[symbol] = closes
        return out


def _yahoo_latest(provider: "YahooDevProvider", symbols: list[str]) -> Prices:
    out: Prices = {}
    for symbol in symbols:
        url = provider.URL.format(symbol=yahoo_symbol(symbol))
        _check(url)
        response = provider.http.get(url, params={"range": "5d", "interval": "1d"}, max_bytes=MAX_RESPONSE_BYTES)
        if response.status_code in (400, 404):
            continue
        if response.status_code != 200:
            raise SourceError(f"Prices returned {response.status_code}")
        try:
            data = json.loads(response.content)
        except ValueError:
            raise SourceError("Prices weren't valid JSON")
        result = ((data or {}).get("chart") or {}).get("result") or []
        meta = ((result[0] or {}).get("meta") or {}) if result else {}
        price = meta.get("regularMarketPrice")
        if not (isinstance(price, (int, float)) and price > 0):
            closes = parse_chart(data)
            price = closes[max(closes)] if closes else None
        if price:
            out[symbol] = round(float(price), 4)
    return out


def get_provider(settings) -> Optional[PriceProvider]:
    """The configured provider, or None. Yahoo is never chosen in production."""
    choice = (settings.PRICE_PROVIDER or "auto").lower()
    if choice in ("alpaca", "auto") and settings.ALPACA_DATA_KEY_ID and settings.ALPACA_DATA_SECRET_KEY:
        return AlpacaDataProvider(settings.ALPACA_DATA_KEY_ID, settings.ALPACA_DATA_SECRET_KEY,
                                  settings.ALPACA_DATA_FEED)
    if choice in ("yahoo", "auto") and settings.ENV != "production":
        return YahooDevProvider()
    return None
