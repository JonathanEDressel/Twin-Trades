"""CORS: exact origins only (FRONTEND_URL, ADMIN_ORIGIN, localhost in development)."""
import pytest
from httpx import AsyncClient, ASGITransport

from app.helper.Config import Settings, settings, settings_problems, cors_origins

ADMIN = "https://admin.example.com"


def _settings(**overrides) -> Settings:
    base = settings.model_dump()
    base.update(overrides)
    return Settings.model_construct(**base)


class TestCorsOrigins:

    def test_production_allows_only_configured_origins(self):
        s = _settings(ENV="production", FRONTEND_URL="https://app.example.com", ADMIN_ORIGIN=ADMIN)
        assert cors_origins(s) == ["https://app.example.com", ADMIN]

    def test_production_without_origins_allows_none(self):
        assert cors_origins(_settings(ENV="production", FRONTEND_URL="", ADMIN_ORIGIN="")) == []

    def test_development_adds_localhost_including_vite(self):
        origins = cors_origins(_settings(ENV="development", FRONTEND_URL="", ADMIN_ORIGIN=""))
        assert "http://localhost:5173" in origins and "http://localhost:8081" in origins
        assert all(o.startswith("http://localhost:") for o in origins)

    @pytest.mark.parametrize("value", [
        "*", "https://*.example.com", "https://admin.example.com/", "https://admin.example.com/path",
        "admin.example.com", "https://admin.example.com,https://evil.com", "null",
    ])
    def test_wildcards_and_non_origins_refused(self, value):
        problems = settings_problems(_settings(ADMIN_ORIGIN=value))
        assert any("ADMIN_ORIGIN" in p for p in problems)

    def test_admin_origin_must_be_https_in_production(self):
        problems = settings_problems(_settings(
            ENV="production", DB_PASSWORD="Str0ng-Enough-Pass!", API_BASE_URL="https://api.example.com",
            ADMIN_ORIGIN="http://admin.example.com",
        ))
        assert any("ADMIN_ORIGIN must be https" in p for p in problems)


async def _preflight(monkeypatch, origin: str, method: str = "PATCH", headers: str = "authorization,x-step-up-token"):
    from app.Server import create_app
    # "test" adds no localhost origins, like production, without its startup checks.
    monkeypatch.setattr(settings, "ENV", "test")
    monkeypatch.setattr(settings, "FRONTEND_URL", "")
    monkeypatch.setattr(settings, "ADMIN_ORIGIN", ADMIN)
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        return await ac.options("/admin/users/1", headers={
            "Origin": origin, "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        })


class TestCorsPreflight:

    async def test_admin_origin_allowed(self, monkeypatch):
        r = await _preflight(monkeypatch, ADMIN)
        assert r.status_code == 200
        assert r.headers["access-control-allow-origin"] == ADMIN
        assert "access-control-allow-credentials" not in r.headers
        assert "*" not in r.headers["access-control-allow-methods"]

    async def test_other_origin_refused(self, monkeypatch):
        r = await _preflight(monkeypatch, "https://evil.example.com")
        assert r.status_code == 400
        assert "access-control-allow-origin" not in r.headers

    async def test_unlisted_header_refused(self, monkeypatch):
        r = await _preflight(monkeypatch, ADMIN, headers="x-something-else")
        assert r.status_code == 400
