"""Shared helpers for the congressional disclosure scrapers.

Everything read from the disclosure sites is untrusted input: responses are size-capped,
amounts must be real STOCK Act ranges, dates must make sense, and names and tickers are
cleaned before anything is stored. A row that fails is dropped, not guessed at.
"""
import re
import time
from datetime import date, datetime, timedelta
from typing import Optional, Tuple

import requests

USER_AGENT = 'TwinTrades'
TIMEOUT = 20
REQUEST_GAP_SECONDS = 1.0
# Largest response read from a disclosure site, by kind. Anything bigger is refused unread.
MAX_HTML_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_ZIP_BYTES = 25 * 1024 * 1024


class SourceError(Exception):
    """A disclosure site couldn't be read (network error or its layout changed)."""


class PoliteSession:
    """requests.Session that waits between requests and retries transient failures."""

    def __init__(self, gap: float = REQUEST_GAP_SECONDS):
        self.session = requests.Session()
        self.session.headers['User-Agent'] = USER_AGENT
        self.gap = gap
        self._last = 0.0

    def request(self, method: str, url: str, max_bytes: int = MAX_HTML_BYTES, **kwargs) -> requests.Response:
        """The response, read in full but never more than `max_bytes` (SourceError if it's bigger)."""
        kwargs.setdefault('timeout', TIMEOUT)
        kwargs['stream'] = True
        last_error = None
        for attempt in range(3):
            wait = self._last + self.gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                response = self.session.request(method, url, **kwargs)
            except requests.RequestException as e:
                last_error = e
            else:
                if response.status_code < 500 and response.status_code != 429:
                    return read_limited(response, max_bytes, url)
                response.close()
                last_error = SourceError(f"{url} returned {response.status_code}")
            time.sleep(2 ** attempt * 2)
        raise SourceError(str(last_error))

    def get(self, url: str, **kwargs) -> requests.Response:
        return self.request('GET', url, **kwargs)

    def post(self, url: str, **kwargs) -> requests.Response:
        return self.request('POST', url, **kwargs)


def read_limited(response: requests.Response, max_bytes: int, url: str = '') -> requests.Response:
    """Read a streamed response's body, refusing (SourceError) anything over `max_bytes`."""
    declared = response.headers.get('Content-Length', '')
    if declared.isdigit() and int(declared) > max_bytes:
        response.close()
        raise SourceError(f"{url or 'Response'} is too large ({int(declared):,} bytes)")
    chunks, total = [], 0
    for chunk in response.iter_content(64 * 1024):
        total += len(chunk)
        if total > max_bytes:
            response.close()
            raise SourceError(f"{url or 'Response'} is larger than {max_bytes:,} bytes")
        chunks.append(chunk)
    response._content = b''.join(chunks)
    response._content_consumed = True
    return response


# The STOCK Act's reporting ranges (and the open-ended top ranges). A disclosed range that
# isn't one of these is a misread, so it's dropped rather than trusted.
STOCK_ACT_BANDS = {
    (1001, 15000), (15001, 50000), (50001, 100000), (100001, 250000), (250001, 500000),
    (500001, 1000000), (1000001, 5000000), (5000001, 25000000), (25000001, 50000000),
}
OPEN_ENDED_LOWS = {1000000, 1000001, 50000000, 50000001}
# A lone "$50,001" is the low end of a range whose high end was lost (cut off at a line or
# page break), not an exact amount, so it's treated as unknown rather than as $50,001.
BAND_LOWS = {low for low, _ in STOCK_ACT_BANDS}

# Disclosed amount ranges. Open-ended ranges ("Over $50,000,000") have no high.
_MONEY = r'\$\s?[\d,]+(?:\.\d+)?'
_RANGE_RE = re.compile(rf'({_MONEY})\s*-\s*({_MONEY})')
_OVER_RE = re.compile(rf'(?:over|more than)\s*({_MONEY})', re.I)
_SINGLE_RE = re.compile(rf'^\s*({_MONEY})\s*\+?\s*$')


def _money(text: str) -> float:
    digits = re.sub(r'[^\d.]', '', text)
    # "$1.001" is a thousands separator misread as a dot (cents never have three digits).
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+', digits):
        digits = digits.replace('.', '')
    return float(digits)


def parse_amount(text: str) -> Tuple[Optional[float], Optional[float]]:
    """'$1,001 - $15,000' -> (1001, 15000); 'Over $50,000,000' -> (50000000, None);
    '$710.52' -> (710.52, 710.52). Unknown, or a range that isn't a STOCK Act range -> (None, None)."""
    text = ' '.join((text or '').split())
    try:
        m = _RANGE_RE.search(text)
        if m:
            low, high = _money(m.group(1)), _money(m.group(2))
            return (low, high) if (int(low), int(high)) in STOCK_ACT_BANDS and low == int(low) and high == int(high) else (None, None)
        m = _OVER_RE.search(text)
        if m:
            low = _money(m.group(1))
            return (low, None) if int(low) in OPEN_ENDED_LOWS else (None, None)
        m = _SINGLE_RE.match(text)
        if m:
            value = _money(m.group(1))
            if value <= 0 or (value in BAND_LOWS and '+' not in text):
                return None, None
            return (value, None) if '+' in text else (value, value)
    except ValueError:
        pass
    return None, None


def parse_date(text: str) -> Optional[str]:
    """MM/DD/YYYY -> YYYY-MM-DD, or None."""
    text = (text or '').strip()
    for fmt in ('%m/%d/%Y', '%Y-%m-%d'):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


_TICKER_RE = re.compile(r'^[A-Z][A-Z0-9]{0,5}(?:[.\-/][A-Z0-9]{1,2})?$')


def clean_ticker(raw: Optional[str]) -> Optional[str]:
    """Normalize a disclosed ticker (BRK/B, BRK-B -> BRK.B). None if it isn't a usable ticker."""
    if not raw:
        return None
    ticker = raw.strip().upper().replace('/', '.').replace('-', '.')
    if ticker in ('', '--', 'N.A', 'NA', 'NONE'):
        return None
    return ticker if _TICKER_RE.match(ticker) else None


# Names on filings: letters (any script), spaces and the punctuation names use. Nothing else.
_NAME_DROP_RE = re.compile(r"[^\w .,'\-]|[\d_]", re.UNICODE)
MAX_NAME = 80
MAX_ASSET_NAME = 200
MAX_DESCRIPTION = 300
# The STOCK Act took effect in 2012; earlier dates on a periodic transaction report are misreads.
EARLIEST_TRADE = date(2012, 1, 1)


def clean_name(text: Optional[str]) -> str:
    """A filer's name, safe to store and show: allowed characters only, collapsed, capped."""
    return ' '.join(_NAME_DROP_RE.sub(' ', text or '').split())[:MAX_NAME]


def clean_text(text: Optional[str], limit: int) -> str:
    """Free text from a filing (an asset name): printable characters only, collapsed, capped."""
    return ' '.join(''.join(ch if ch.isprintable() else ' ' for ch in (text or '')).split())[:limit]


def sanitize_trade(row: dict, today_: Optional[date] = None) -> Optional[dict]:
    """A parsed trade row checked before it's stored, or None if it can't be trusted.

    Drops rows with no usable trade date, a trade date before 2012 or in the future, or a
    trade date after the date it was disclosed. Cleans the asset name and ticker."""
    latest = ((today_ or date.today()) + timedelta(days=1)).isoformat()
    tx = row.get('tx_date')
    if not tx or not (EARLIEST_TRADE.isoformat() <= tx <= latest):
        return None
    disclosed = row.get('disclosed_date')
    if disclosed and not (EARLIEST_TRADE.isoformat() <= disclosed <= latest):
        disclosed = None
    if disclosed and tx > disclosed:
        return None
    low, high = row.get('amount_low'), row.get('amount_high')
    if low is not None and high is not None and low > high:
        low = high = None
    return {**row, 'tx_date': tx, 'disclosed_date': disclosed, 'amount_low': low, 'amount_high': high,
            'ticker': clean_ticker(row.get('ticker')), 'asset_name': clean_text(row.get('asset_name'), MAX_ASSET_NAME),
            'asset_type': clean_text(row.get('asset_type'), 12) or None,
            'description': clean_text(row.get('description'), MAX_DESCRIPTION) or None}


def sanitize_holding(row: dict) -> Optional[dict]:
    """A parsed annual-report holding checked before it's stored, or None if it can't be trusted."""
    low, high = row.get('value_low'), row.get('value_high')
    if low is not None and high is not None and low > high:
        low = high = None
    asset_type = clean_text(row.get('asset_type'), 12) or None
    name = clean_text(row.get('asset_name'), MAX_ASSET_NAME)
    if not name and not row.get('ticker'):
        return None
    return {'owner': row.get('owner') if row.get('owner') in ('SP', 'JT', 'DC') else 'self',
            'ticker': clean_ticker(row.get('ticker')), 'asset_name': name, 'asset_type': asset_type,
            'value_low': low, 'value_high': high,
            'description': clean_text(row.get('description'), MAX_DESCRIPTION) or None}


def today() -> date:
    return date.today()
