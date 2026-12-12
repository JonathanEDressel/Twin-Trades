"""Logging redaction, request IDs, error logging and config checks (Phase 1.4)."""
import pytest
from fastapi import APIRouter
from sqlalchemy import select

from app.helper.Config import Settings, settings, settings_problems, validate_settings
from app.helper.Logger import REDACTED, redact
from app.models.AdminModel import ErrorLog


class TestRedaction:

    def test_sensitive_keys_are_removed(self):
        out = redact(None, "info", {
            "event": "x",
            "password": "hunter2",
            "access_token": "abc",
            "broker_user_secret": "s",
            "Authorization": "Bearer abc",
            "email": "a@b.com",
            "account_number": "123456789",
            "otp": "123456",
            "connection_id": 7,
        })
        for key in ("password", "access_token", "broker_user_secret", "Authorization", "email", "account_number", "otp"):
            assert out[key] == REDACTED, key
        assert out["connection_id"] == 7

    def test_nested_values_are_redacted(self):
        out = redact(None, "info", {"event": "x", "body": {"refresh_token": "r", "page": 2}})
        assert out["body"] == {"refresh_token": REDACTED, "page": 2}

    def test_secrets_inside_messages_are_masked(self):
        jwt_like = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"
        out = redact(None, "info", {
            "event": f"login for jane@example.com with Bearer abc.def and {jwt_like}",
        })
        assert "jane@example.com" not in out["event"]
        assert "abc.def" not in out["event"]
        assert jwt_like not in out["event"]

    def test_sealed_ciphertext_is_masked(self):
        out = redact(None, "info", {"event": "value v1:QUJDREVGR0hJSktMTU5PUFFSU1RVVg=="})
        assert "v1:QUJD" not in out["event"]


class TestRequestId:

    async def test_response_carries_request_id(self, client):
        resp = await client.get("/health")
        assert len(resp.headers.get("x-request-id", "")) >= 8

    async def test_valid_incoming_id_is_kept(self, client):
        resp = await client.get("/health", headers={"X-Request-ID": "abc12345-trace"})
        assert resp.headers["x-request-id"] == "abc12345-trace"

    async def test_unsafe_incoming_id_is_replaced(self, client):
        resp = await client.get("/health", headers={"X-Request-ID": "bad id\nINJECTED log line"})
        assert "INJECTED" not in resp.headers["x-request-id"]


class TestUnexpectedErrors:

    async def test_500_is_generic_and_logged_without_message(self, session):
        from httpx import ASGITransport, AsyncClient
        from app.Server import create_app
        from app.helper.Database import get_session

        app = create_app()
        router = APIRouter()

        leaked = {"who": "jane@example.com", "what": "secret detail"}

        @router.get("/boom-test")
        async def boom():
            raise RuntimeError(f"{leaked['what']} for {leaked['who']}")

        app.include_router(router)

        async def _override():
            yield session

        app.dependency_overrides[get_session] = _override
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.get("/boom-test")

        assert resp.status_code == 500
        body = resp.json()
        assert body["error"] == "An unexpected error occurred"
        assert "secret detail" not in resp.text
        row = (await session.execute(
            select(ErrorLog).where(ErrorLog.path == "/boom-test").order_by(ErrorLog.id.desc())
        )).scalars().first()
        assert row is not None
        assert body["request_id"] in row.message
        assert "secret detail" not in (row.message + (row.traceback or ""))
        assert "jane@example.com" not in (row.traceback or "")
        assert "RuntimeError" in row.traceback


def _settings(**overrides) -> Settings:
    base = settings.model_dump()
    base.update(overrides)
    return Settings.model_construct(**base)


class TestConfigChecks:

    def test_current_dev_config_is_valid(self):
        assert settings_problems(settings) == []

    @pytest.mark.parametrize("overrides", [
        {"JWT_SECRET": "short"},
        {"JWT_SECRET": "changeme"},
        {"ENV": "prod"},
        {"ENV": "production", "DB_PASSWORD": "password"},
        {"ENV": "production", "DB_PASSWORD": "Str0ng-Enough-Pass!", "DB_ECHO": True, "API_BASE_URL": "https://api.x"},
        {"ENV": "production", "DB_PASSWORD": "Str0ng-Enough-Pass!", "API_BASE_URL": "http://api.x"},
    ])
    def test_unsafe_config_refuses_to_start(self, overrides):
        with pytest.raises(RuntimeError):
            validate_settings(_settings(**overrides))

    def test_strong_production_config_starts(self):
        validate_settings(_settings(
            ENV="production", DB_PASSWORD="Str0ng-Enough-Pass!", API_BASE_URL="https://api.example.com",
        ))

    def test_docs_hidden_outside_development(self, monkeypatch):
        from app.Server import create_app
        monkeypatch.setattr(settings, "ENV", "test")
        app = create_app()
        # Included routers have no .path of their own (FastAPI 0.12x+).
        paths = {getattr(r, "path", None) for r in app.routes}
        assert "/docs" not in paths and "/openapi.json" not in paths
        assert app.docs_url is None and app.openapi_url is None
