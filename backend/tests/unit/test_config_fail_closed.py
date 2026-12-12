"""Settings that fail closed: no implicit environment, no wildcard proxy trust."""
import pytest
from pydantic import ValidationError

from app.helper.Config import Settings, settings, settings_problems


def _settings(**overrides) -> Settings:
    base = settings.model_dump()
    base.update(overrides)
    return Settings.model_construct(**base)


def test_env_is_required(monkeypatch):
    monkeypatch.delenv("ENV", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, JWT_SECRET="x" * 40)


@pytest.mark.parametrize("value", ["*", "10.0.0.1, *"])
def test_wildcard_proxy_refused_in_production(value):
    problems = settings_problems(_settings(
        ENV="production", DB_PASSWORD="Str0ng-Enough-Pass!", API_BASE_URL="https://api.example.com",
        TRUSTED_PROXY_IPS=value,
    ))
    assert any("TRUSTED_PROXY_IPS" in p for p in problems)


def test_exact_proxies_are_fine():
    problems = settings_problems(_settings(
        ENV="production", DB_PASSWORD="Str0ng-Enough-Pass!", API_BASE_URL="https://api.example.com",
        TRUSTED_PROXY_IPS="10.0.0.1,10.0.0.2",
    ))
    assert not any("TRUSTED_PROXY_IPS" in p for p in problems)
