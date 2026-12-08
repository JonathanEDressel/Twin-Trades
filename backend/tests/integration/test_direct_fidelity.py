"""Fidelity through a direct, user-present connector (plan 4.2).

The login is sealed with a key that needs the phone's device key, so the server alone can
never use it; a session exists only while the user confirms; nothing about it is stored."""
import base64
import json
import os
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.brokerages.fidelity.Adapter import FidelityDirectAdapter
from app.direct import Session as DirectSessionModule
from app.direct.Session import DirectError, DirectSession
from app.helper import Crypto
from app.helper.Config import settings
from app.helper.Logger import redact as redact_event
from app.models.BrokerageModel import BrokerageConnection, DirectConsent
from app.models.OrderModel import BatchOrderStatus, MembershipPosition, TradeBatch, TradeBatchOrder, TradeBatchStatus
from app.models.PortfolioModel import UserPortfolio
from app.models.TradeModel import Trade, TradeStatus
from app.services.DataKeyService import DIRECT_LOGIN, DataKeyService, parse_device_key
from app.services.OrderGateway import OrderGateway
from tests.fake_direct import FakeDirectConnector
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import (  # noqa: F401 - _fresh_broker is an autouse fixture
    _confirm, _fresh_broker, _portfolio, _preview, _user,
)


from app.brokerages import Factory  # noqa: E402

if "fidelity" not in Factory._registry:      # the app registers adapters in its lifespan
    Factory.BrokerageFactory.register(FidelityDirectAdapter())


def _key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


@pytest.fixture(autouse=True)
def _direct(monkeypatch):
    FakeDirectConnector.reset()
    monkeypatch.setitem(DirectSessionModule.CONNECTORS, "fidelity",
                        ("tests.fake_direct", "FakeDirectConnector", ("fidelity.com",)))
    monkeypatch.setenv("DIRECT_ISOLATE", "0")
    monkeypatch.setattr(settings, "FIDELITY_DIRECT_ENABLED", True)

    async def quotes(self, creds, tickers):
        return {t.upper(): Decimal("100") for t in tickers}
    monkeypatch.setattr(FidelityDirectAdapter, "get_quotes", quotes)
    yield


async def _link(client, session, user, key, username="ann", **extra):
    consent = (await client.get("/brokerages/direct/fidelity/consent", headers=await auth_headers(session, user))).json()
    body = {"username": username, "password": "right-password", "consent": True,
            "consent_version": consent["version"], **extra}
    return await client.post("/brokerages/direct/fidelity/link", json=body,
                             headers={**await auth_headers(session, user, step_up=True), "X-Device-Key": key})


async def _linked(client, session, **kw):
    user, key = await _user(session, **kw), _key()
    r = await _link(client, session, user, key)
    assert r.status_code == 200, r.text
    conn = await session.get(BrokerageConnection, r.json()[0]["id"])
    return user, key, conn


# ── Keys ────────────────────────────────────────────────────────────────────

async def test_a_device_bound_secret_needs_both_halves(session):
    user = await _user(session)
    keys, device = DataKeyService(session), parse_device_key(_key())
    sealed = await keys.seal_with_device(user.id, DIRECT_LOGIN, "secret login", device)
    assert await keys.unseal_with_device(user.id, DIRECT_LOGIN, sealed, device) == "secret login"
    with pytest.raises(Crypto.CryptoError):
        await keys.unseal_with_device(user.id, DIRECT_LOGIN, sealed, parse_device_key(_key()))   # another phone
    with pytest.raises(Crypto.CryptoError):
        await keys.unseal(user.id, DIRECT_LOGIN, sealed)                                       # server alone
    other = await _user(session)
    with pytest.raises(Crypto.CryptoError):
        await keys.unseal_with_device(other.id, DIRECT_LOGIN, sealed, device)                 # moved to another user


@pytest.mark.parametrize("bad", [None, "", "short", "!" * 43, base64.urlsafe_b64encode(b"x" * 31).decode().rstrip("=")])
def test_device_keys_are_strictly_checked(bad):
    with pytest.raises(Crypto.CryptoError):
        parse_device_key(bad)


def test_logs_never_carry_the_device_key_or_login():
    event = redact_event(None, "info", {"event": "x", "device_key": "abc", "username": "ann", "totp_secret": "Z"})
    assert event["device_key"] == event["username"] == event["totp_secret"] == "[REDACTED]"


# ── Linking ─────────────────────────────────────────────────────────────────

async def test_linking_records_consent_and_keeps_only_a_sealed_login(client, session):
    user, key = await _user(session), _key()
    r = await _link(client, session, user, key)
    assert r.status_code == 200, r.text
    [row] = r.json()
    assert row["brokerage_slug"] == "fidelity" and row["can_trade"] is True
    assert row["account_number_masked"].endswith("5432") and "98765432" not in json.dumps(row)
    conn = await session.get(BrokerageConnection, row["id"])
    assert "right-password" not in conn.direct_login_enc and "98765432" not in (conn.account_id or "")
    consent = (await session.execute(select(DirectConsent).where(DirectConsent.user_id == user.id))).scalar_one()
    assert consent.version == settings.DIRECT_CONSENT_VERSION
    assert FakeDirectConnector.open_sessions == 0            # signed out again


async def test_linking_needs_consent_step_up_and_the_device_key(client, session):
    user = await _user(session)
    no_consent = await _link(client, session, user, _key(), consent=False)
    assert no_consent.json()["code"] == "CONSENT_REQUIRED"
    old_text = await _link(client, session, user, _key(), consent_version="1999-01-01")
    assert old_text.json()["code"] == "CONSENT_REQUIRED"
    no_key = await _link(client, session, user, "")
    assert no_key.json()["code"] == "DEVICE_KEY_REQUIRED"
    body = {"username": "ann", "password": "right-password", "consent": True,
            "consent_version": settings.DIRECT_CONSENT_VERSION}
    without_step_up = await client.post("/brokerages/direct/fidelity/link", json=body,
                                        headers={**await auth_headers(session, user), "X-Device-Key": _key()})
    assert without_step_up.status_code == 403


async def test_wrong_password_and_missing_code_are_clear(client, session):
    user = await _user(session)
    wrong = await _link(client, session, user, _key(), password="nope")
    assert wrong.status_code == 400 and wrong.json()["code"] == "DIRECT_SIGN_IN_FAILED"
    needs = await _link(client, session, user, _key(), username="code-ann")
    assert needs.status_code == 409 and needs.json()["code"] == "DIRECT_CODE_REQUIRED"
    ok = await _link(client, session, user, _key(), username="code-ann", code="123456")
    assert ok.status_code == 200


async def test_the_kill_switch_stops_linking(client, session, monkeypatch):
    monkeypatch.setattr(settings, "FIDELITY_DIRECT_ENABLED", False)
    r = await _link(client, session, await _user(session), _key())
    assert r.status_code == 403 and r.json()["code"] == "DIRECT_DISABLED"
    assert "fidelity" not in (await client.get("/brokerages/available",
                                               headers=await auth_headers(session, await _user(session)))).json()


# ── Trading ─────────────────────────────────────────────────────────────────

async def _start_preview(client, session, user, conn, amount="1000"):
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    headers = await auth_headers(session, user, step_up=True)
    r = await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                       brokerage_connection_id=conn.id, amount=amount)
    return portfolio, headers, r.json()


async def test_a_preview_says_it_needs_the_phone_and_uses_whole_shares(client, session):
    user, _, conn = await _linked(client, session)
    _, _, data = await _start_preview(client, session, user, conn)
    assert data["batch_token"] and data["needs_device_key"] is True
    assert any(c["code"] == "CHECKED_AT_APPROVAL" for c in data["checks"])
    assert all(o["notional"] is None and Decimal(o["units"]) == Decimal(o["units"]).to_integral_value()
               for o in data["orders"])
    assert FakeDirectConnector.signins == ["ann"]               # only the link signed in


async def test_confirming_without_or_with_the_wrong_key_claims_nothing(client, session):
    user, key, conn = await _linked(client, session)
    _, headers, data = await _start_preview(client, session, user, conn)
    token = data["batch_token"]
    body = {"batch_token": token, "acknowledged": True}

    missing = await client.post("/trades/confirm", json=body, headers=headers)
    assert missing.status_code == 400 and missing.json()["code"] == "DEVICE_KEY_REQUIRED"
    wrong = await client.post("/trades/confirm", json=body, headers={**headers, "X-Device-Key": _key()})
    assert wrong.status_code == 400 and wrong.json()["code"] == "DEVICE_KEY_INVALID"
    batch = (await session.execute(select(TradeBatch).where(TradeBatch.user_id == user.id))).scalar_one()
    await session.refresh(batch)
    assert batch.status == TradeBatchStatus.previewed and FakeDirectConnector.placed == []

    ok = await client.post("/trades/confirm", json=body, headers={**headers, "X-Device-Key": key})
    assert ok.status_code == 200, ok.text
    assert {p["ticker"] for p in FakeDirectConnector.placed} == {"AAPL", "MSFT"}
    assert all(p["account"] == "X98765432" for p in FakeDirectConnector.placed)
    assert FakeDirectConnector.open_sessions == 0               # signed out after the batch


async def test_fills_are_read_while_the_user_is_there(client, session):
    user, key, conn = await _linked(client, session)
    _, headers, data = await _start_preview(client, session, user, conn)
    await client.post("/trades/confirm", json={"batch_token": data["batch_token"], "acknowledged": True},
                      headers={**headers, "X-Device-Key": key})
    trades = (await session.execute(select(Trade).where(Trade.brokerage_connection_id == conn.id))).scalars().all()
    assert trades and all(t.status == TradeStatus.filled for t in trades)
    membership = (await session.execute(select(UserPortfolio).where(UserPortfolio.user_id == user.id))).scalar_one()
    book = {p.ticker: p.units for p in (await session.execute(select(MembershipPosition).where(
        MembershipPosition.membership_id == membership.id))).scalars()}
    assert set(book) == {"AAPL", "MSFT"} and all(u > 0 for u in book.values())


async def test_a_code_is_asked_for_before_anything_is_claimed(client, session):
    user, key = await _user(session), _key()
    r = await _link(client, session, user, key, username="code-bob", code="123456")
    conn = await session.get(BrokerageConnection, r.json()[0]["id"])
    _, headers, data = await _start_preview(client, session, user, conn)
    body = {"batch_token": data["batch_token"], "acknowledged": True}
    first = await client.post("/trades/confirm", json=body, headers={**headers, "X-Device-Key": key})
    assert first.status_code == 409 and first.json()["code"] == "DIRECT_CODE_REQUIRED"
    second = await client.post("/trades/confirm", json={**body, "direct_code": "654321"},
                               headers={**headers, "X-Device-Key": key})
    assert second.status_code == 200 and len(FakeDirectConnector.placed) == 2


async def test_without_a_session_nothing_is_placed_and_no_status_is_asked(session):
    user = await _user(session)
    conn = BrokerageConnection(user_id=user.id, brokerage_slug="fidelity", account_id=uuid.uuid4().hex,
                               can_trade=True, is_active=True)
    session.add(conn)
    await session.commit()
    gateway = OrderGateway(session)          # e.g. the deferred-retry job: no phone, no session
    assert await gateway._account({}, TradeBatch(user_id=user.id), TradeBatchOrder(brokerage_connection_id=conn.id)) is None
    assert gateway._unavailable[conn.id] == "user_present_required"
    with pytest.raises(DirectError):
        await FidelityDirectAdapter().place_order(type("C", (), {"direct": None})(), "AAPL", "buy", quantity=Decimal(1))


async def test_the_kill_switch_stops_orders_already_reviewed(client, session, monkeypatch):
    user, key, conn = await _linked(client, session)
    _, headers, data = await _start_preview(client, session, user, conn)
    monkeypatch.setattr(settings, "FIDELITY_DIRECT_ENABLED", False)
    r = await client.post("/trades/confirm", json={"batch_token": data["batch_token"], "acknowledged": True},
                          headers={**headers, "X-Device-Key": key})
    assert r.status_code == 403 and r.json()["code"] == "DIRECT_DISABLED" and FakeDirectConnector.placed == []


async def test_disconnecting_deletes_the_sealed_login(client, session):
    user, _, conn = await _linked(client, session)
    r = await client.delete(f"/brokerages/connections/{conn.id}", headers=await auth_headers(session, user, step_up=True))
    assert r.status_code == 200
    await session.refresh(conn)
    assert conn.direct_login_enc is None and conn.revoked_at is not None


# ── Isolation ───────────────────────────────────────────────────────────────

async def test_the_session_runs_in_a_child_that_can_only_reach_the_broker(monkeypatch):
    monkeypatch.setenv("DIRECT_ISOLATE", "1")
    session = await DirectSession.open("fidelity", {"username": "net-probe", "password": "right-password"})
    try:
        [account] = await session.call("accounts")
        assert account["name"] == "blocked"                    # example.com refused inside the child
        with pytest.raises(ValueError):
            await session.call("export_cookies")
    finally:
        await session.close()
    assert session._process is None


async def test_a_failed_sign_in_in_the_child_is_reported_by_kind(monkeypatch):
    monkeypatch.setenv("DIRECT_ISOLATE", "1")
    with pytest.raises(DirectError) as e:
        await DirectSession.open("fidelity", {"username": "ann", "password": "wrong"})
    assert e.value.kind == "sign_in_failed"
