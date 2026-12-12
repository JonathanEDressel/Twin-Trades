"""Company logos: fetched by the server only, checked by their bytes, cached, served from our origin."""
import io
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests

from app.congress.Common import SourceError
from app.helper.Config import settings_problems, settings
from app.models.TickerLogoModel import TickerLogo
from app.prices import Logos
from app.prices.Logos import FmpDevLogoProvider, LogoProvider, get_logo_provider, sniff_image
from app.services import TickerLogoService as service_module
from app.services.TickerLogoService import TickerLogoService

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 200
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


class FakeProvider(LogoProvider):
    name = "fake"

    def __init__(self, answers=None, fail=False):
        self.answers = answers or {}
        self.fail = fail
        self.calls = []

    def fetch(self, symbol):
        self.calls.append(symbol)
        if self.fail:
            raise SourceError("down")
        data = self.answers.get(symbol)
        return ("ok", data, sniff_image(data)) if data else ("missing", None, None)


def _response(status: int, body: bytes) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r.raw = io.BytesIO(body)
    r.headers["Content-Length"] = str(len(body))
    return r


# ── bytes and provider ───────────────────────────────────────────────────────

def test_only_raster_images_pass():
    assert sniff_image(PNG) == "image/png"
    assert sniff_image(JPEG) == "image/jpeg"
    assert sniff_image(WEBP) == "image/webp"
    assert sniff_image(SVG) is None
    assert sniff_image(b"<html>not found</html>") is None


def test_refuses_hosts_outside_the_allowlist():
    class Elsewhere(LogoProvider):
        def url(self, symbol):
            return f"https://evil.example.com/{symbol}.png"

    with pytest.raises(SourceError):
        Elsewhere().fetch("AAPL")

    class PlainHttp(LogoProvider):
        def url(self, symbol):
            return f"http://financialmodelingprep.com/image-stock/{symbol}.png"

    with pytest.raises(SourceError):
        PlainHttp().fetch("AAPL")


def test_oversized_logo_is_refused(monkeypatch):
    monkeypatch.setattr(Logos.requests, "get", lambda *a, **k: _response(200, b"\x89PNG\r\n\x1a\n" + b"0" * 300_000))
    with pytest.raises(SourceError):
        FmpDevLogoProvider().fetch("AAPL")


def test_non_image_and_404_are_missing(monkeypatch):
    monkeypatch.setattr(Logos.requests, "get", lambda *a, **k: _response(200, SVG))
    assert FmpDevLogoProvider().fetch("AAPL") == ("missing", None, None)
    monkeypatch.setattr(Logos.requests, "get", lambda *a, **k: _response(404, b"Not found"))
    assert FmpDevLogoProvider().fetch("ZZZQX") == ("missing", None, None)


def test_png_is_kept(monkeypatch):
    monkeypatch.setattr(Logos.requests, "get", lambda *a, **k: _response(200, PNG))
    assert FmpDevLogoProvider().fetch("AAPL") == ("ok", PNG, "image/png")


def test_unlicensed_source_never_in_production():
    prod = SimpleNamespace(ENV="production", LOGO_PROVIDER="fmp")
    assert get_logo_provider(prod) is None
    assert get_logo_provider(SimpleNamespace(ENV="production", LOGO_PROVIDER="auto")) is None
    assert get_logo_provider(SimpleNamespace(ENV="test", LOGO_PROVIDER="auto")) is None
    assert get_logo_provider(SimpleNamespace(ENV="development", LOGO_PROVIDER="none")) is None
    assert isinstance(get_logo_provider(SimpleNamespace(ENV="development", LOGO_PROVIDER="auto")), FmpDevLogoProvider)
    checked = settings.model_copy(update={"ENV": "production", "LOGO_PROVIDER": "fmp"})
    assert any("LOGO_PROVIDER" in p for p in settings_problems(checked))


# ── service (cache) ──────────────────────────────────────────────────────────

async def test_fetched_once_then_served_from_the_cache(session):
    provider = FakeProvider({"LOGOA": PNG})
    svc = TickerLogoService(session, provider)
    assert await svc.logo("logoa") == (PNG, "image/png")
    assert await svc.logo("LOGOA") == (PNG, "image/png")
    assert provider.calls == ["LOGOA"]


async def test_missing_is_cached_then_checked_again_later(session):
    provider = FakeProvider({})
    svc = TickerLogoService(session, provider)
    assert await svc.logo("NOLOGO") is None
    assert await svc.logo("NOLOGO") is None
    assert provider.calls == ["NOLOGO"]

    row = await session.get(TickerLogo, "NOLOGO")
    row.fetched_at = datetime.now(timezone.utc) - timedelta(days=31)
    await session.commit()
    provider.answers["NOLOGO"] = JPEG
    assert await svc.logo("NOLOGO") == (JPEG, "image/jpeg")
    assert provider.calls == ["NOLOGO", "NOLOGO"]


async def test_a_failed_fetch_is_not_cached(session):
    provider = FakeProvider(fail=True)
    svc = TickerLogoService(session, provider)
    assert await svc.logo("FLAKY") is None
    assert await session.get(TickerLogo, "FLAKY") is None


async def test_bad_symbols_never_reach_the_provider(session):
    provider = FakeProvider({})
    svc = TickerLogoService(session, provider)
    for bad in ["", "../etc", "A" * 11, "<svg>", "AA PL"]:
        assert await svc.logo(bad) is None
    assert provider.calls == []


# ── endpoint ─────────────────────────────────────────────────────────────────

async def test_endpoint_serves_the_image_with_safe_headers(client, session, monkeypatch):
    provider = FakeProvider({"BRK.B": PNG})
    monkeypatch.setattr(service_module, "get_logo_provider", lambda _s: provider)
    resp = await client.get("/tickers/BRK.B/logo")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert "max-age" in resp.headers["cache-control"]
    assert resp.content == PNG


async def test_endpoint_404_without_a_logo(client, session, monkeypatch):
    monkeypatch.setattr(service_module, "get_logo_provider", lambda _s: FakeProvider({}))
    assert (await client.get("/tickers/ZZZQX/logo")).status_code == 404
    assert (await client.get("/tickers/%3Csvg%3E/logo")).status_code == 404


# ── tiles (pure-Python PNG) ──────────────────────────────────────────────────

from app.prices.LogoTone import DARK_TILE, decode_rgba, encode_rgb, for_tile  # noqa: E402


def _rgba_png(width, height, pixel_at) -> bytes:
    """A real RGBA PNG (filter 0) built with zlib, for the tile tests."""
    import struct
    import zlib

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"".join(bytes(pixel_at(x, y)) for x in range(width)) for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _centre_square(colour):
    return lambda x, y: (*colour, 255) if 8 <= x < 24 and 8 <= y < 24 else (0, 0, 0, 0)


def test_white_cutout_goes_on_a_dark_tile():
    out = for_tile(_rgba_png(32, 32, _centre_square((255, 255, 255))))
    w, h, px = decode_rgba(out)
    assert w == h > 32                                   # padded
    assert tuple(px[0:3]) == DARK_TILE                   # corner is the dark tile
    mid = (h // 2 * w + w // 2) * 4
    assert tuple(px[mid:mid + 3]) == (255, 255, 255)     # logo kept


def test_dark_cutout_goes_on_a_white_tile():
    out = for_tile(_rgba_png(32, 32, _centre_square((20, 40, 200))))
    _w, _h, px = decode_rgba(out)
    assert tuple(px[0:3]) == (255, 255, 255)


def test_logo_with_its_own_background_is_unchanged():
    opaque = _rgba_png(16, 16, lambda x, y: (46, 49, 146, 255))
    assert for_tile(opaque) == opaque


def test_undecodable_or_huge_pngs_are_left_alone():
    import struct
    import zlib
    huge_header = (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
                   + struct.pack(">IIBBBBB", 50000, 50000, 8, 6, 0, 0, 0) + b"\x00\x00\x00\x00")
    assert for_tile(huge_header) == huge_header
    assert for_tile(PNG) == PNG                           # no IHDR: unchanged
    bomb = _rgba_png(4, 4, lambda x, y: (0, 0, 0, 0)).replace(b"IEND", b"IEND")
    assert decode_rgba(bomb) is not None
    truncated = bomb[:40]
    assert for_tile(truncated) == truncated


def test_encoder_round_trips():
    w, h, px = decode_rgba(encode_rgb(3, 2, bytes(range(18))))
    assert (w, h) == (3, 2)
    assert bytes(px[0:4]) == bytes((0, 1, 2, 255))
