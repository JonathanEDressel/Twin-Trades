"""Company logos by ticker, fetched by the server (synchronous; call from a worker thread).

The app only ever loads logos from our own API (/tickers/{symbol}/logo), so the provider
sees our server, never a user, and only the ticker symbol is sent. Financial Modeling
Prep's public image endpoint is keyless and not licensed for commercial use: it is a
development source only and is never chosen in production. Until a licensed source is
configured, production serves no logos and the app shows a letter monogram.
"""
import re
from typing import Optional, Tuple
from urllib.parse import urlparse

import requests

from app.congress.Common import USER_AGENT, SourceError, read_limited
from app.prices.LogoTone import for_tile

MAX_LOGO_BYTES = 200_000
TIMEOUT = 6
ALLOWED_HOSTS = {"financialmodelingprep.com"}
# Upper-case tickers as stored on holdings and orders: AAPL, BRK.B, BF-B.
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")


def sniff_image(data: bytes) -> Optional[str]:
    """The image type from its first bytes (PNG, JPEG or WebP), or None. Never SVG: an SVG
    served from the API's origin could carry script."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class LogoProvider:
    name = "none"
    licensed = False

    def url(self, symbol: str) -> str:
        raise NotImplementedError

    def fetch(self, symbol: str) -> Tuple[str, Optional[bytes], Optional[str]]:
        """('ok', bytes, content type) or ('missing', None, None). Network trouble raises SourceError."""
        url = self.url(symbol)
        parts = urlparse(url)
        if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
            raise SourceError("Refusing a logo request outside the configured provider")
        try:
            response = requests.get(url, timeout=TIMEOUT, stream=True, allow_redirects=False,
                                    headers={"User-Agent": USER_AGENT})
        except requests.RequestException as e:
            raise SourceError(type(e).__name__)
        if response.status_code in (400, 403, 404):
            response.close()
            return "missing", None, None
        if response.status_code != 200:
            response.close()
            raise SourceError(f"Logo provider returned {response.status_code}")
        data = read_limited(response, MAX_LOGO_BYTES, url).content
        content_type = sniff_image(data)
        if content_type is None or len(data) < 64:
            return "missing", None, None
        if content_type == "image/png":
            data = for_tile(data)
        return "ok", data, content_type


class FmpDevLogoProvider(LogoProvider):
    """Development only (not licensed for commercial use)."""
    name = "fmp"
    licensed = False
    URL = "https://financialmodelingprep.com/image-stock/{symbol}.png"

    def url(self, symbol: str) -> str:
        return self.URL.format(symbol=symbol)


def get_logo_provider(settings) -> Optional[LogoProvider]:
    """LOGO_PROVIDER: auto (fmp in development only) | fmp (never in production) | none."""
    choice = (settings.LOGO_PROVIDER or "auto").lower()
    if choice == "fmp" and settings.ENV != "production":
        return FmpDevLogoProvider()
    if choice == "auto" and settings.ENV == "development":
        return FmpDevLogoProvider()
    return None
