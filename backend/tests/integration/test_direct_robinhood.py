"""Robinhood through the direct, user-present connector.

Linking is step by step (password, then a code or an approval in the Robinhood app); the
step state travels sealed through the phone. What's kept is the session tokens, sealed with
the phone's key and bound to the one account, never the password."""
import base64
import json
import os
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.brokerages import Factory
from app.brokerages.robinhood.Adapter import RobinhoodDirectAdapter
from app.direct import Session as DirectSessionModule
from app.helper.Config import settings
from app.models.BrokerageModel import BrokerageConnection
from app.models.TradeModel import Trade, TradeStatus
from app.services.DataKeyService import DIRECT_LOGIN, DataKeyService, parse_device_key
from app.services.DirectLoginService import account_ref
from tests.fake_direct import FakeRobinhoodConnector
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import (  # noqa: F401 - _fresh_broker is an autouse fixture
    _fresh_broker, _portfolio, _preview, _user,
)

if "robinhood" not in Factory._registry:
    Factory.BrokerageFactory.register(RobinhoodDirectAdapter())


def _key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


@pytest.fixture(autouse=True)
def _direct(monkeypatch):
    FakeRobinhoodConnector.reset()
    monkeypatch.setitem(DirectSessionModule.CONNECTORS, "robinhood",
                        ("tests.fake_direct", "FakeRobinhoodConnector", ("robinhood.com",)))
    monkeypatch.setenv("DIRECT_ISOLATE", "0")
    monkeypatch.setattr(settings, "ROBINHOOD_DIRECT_ENABLED", True)

    async def quotes(self, creds, tickers):
        return {t.upper(): Decimal("100") for t in tickers}
    monkeypatch.setattr(RobinhoodDirectAdapter, "get_quotes", quotes)
    yield


async def _link(client, session, user, key, username="ann", **extra):
    body = {"username": username, "password": "right-password", "consent": True,
            "consent_version": settings.DIRECT_CONSENT_VERSION, **extra}
    return await client.post("/brokerages/direct/robinhood/link", json=body,
                             headers={**await auth_headers(session, user, step_up=True), "X-Device-Key": key})


async def _stored(session, conn, key) -> dict:
    await session.refresh(conn)
    text = await DataKeyService(session).unseal_with_device(
        conn.user_id, DIRECT_LOGIN, conn.direct_login_enc, parse_device_key(key), f"robinhood:{conn.account_id}")
    return json.loads(text)


async def test_the_notice_and_the_switch(client, session, monkeypatch):
    user = await _user(session)
    notice = (await client.get("/brokerages/direct/robinhood/consent", headers=await auth_headers(session, user))).json()
    assert notice["enabled"] is True and "never stores your Robinhood password" in notice["text"]
    monkeypatch.setattr(settings, "ROBINHOOD_DIRECT_ENABLED", False)
    r = await _link(client, session, user, _key())
    assert r.status_code == 403 and r.json()["code"] == "DIRECT_DISABLED"


async def test_linking_keeps_tokens_not_the_password(client, session):
    user, key = await _user(session), _key()
    r = await _link(client, session, user, key)
    assert r.status_code == 200, r.text
    [row] = r.json()
    assert row["brokerage_slug"] == "robinhood" and row["account_number_masked"].endswith("3456")
    conn = await session.get(BrokerageConnection, row["id"])
    assert conn.account_id == account_ref(user.id, "robinhood", "5RH123456")
    stored = await _stored(session, conn, key)
    assert stored["session"]["access_token"] == "a1" and stored["account_number"] == "5RH123456"
    assert "password" not in stored and "right-password" not in json.dumps(stored)
    blob = base64.b64decode(conn.direct_login_enc[3:])         # nonce (12) + ciphertext + tag (16)
    assert (len(blob) - 28) % 512 == 0                          # padded: size says nothing of the content


async def test_a_text_code_is_a_second_step_carried_by_the_phone(client, session):
    user, key = await _user(session), _key()
    first = await _link(client, session, user, key, username="sms-ann")
    assert first.status_code == 409, first.text
    body = first.json()
    assert body["code"] == "DIRECT_CODE_REQUIRED" and body["step"] == "sms"
    assert body["pending"].startswith("v1:") and "C1" not in body["pending"]     # sealed, not readable

    wrong = await _link(client, session, user, key, username="sms-ann", pending=body["pending"], code="999999")
    assert wrong.status_code == 409 and wrong.json()["code"] == "DIRECT_CODE_REQUIRED"
    ok = await _link(client, session, user, key, username="sms-ann", pending=body["pending"], code="111111")
    assert ok.status_code == 200, ok.text


async def test_the_step_state_cant_be_moved_or_forged(client, session):
    owner, other, key = await _user(session), await _user(session), _key()
    pending = (await _link(client, session, owner, key, username="sms-ann")).json()["pending"]
    stolen = await _link(client, session, other, key, username="sms-ann", pending=pending, code="111111")
    assert stolen.status_code == 400 and stolen.json()["code"] == "DIRECT_PENDING_INVALID"
    other_name = await _link(client, session, owner, key, username="sms-bob", pending=pending, code="111111")
    assert other_name.json()["code"] == "DIRECT_PENDING_INVALID"
    forged = await _link(client, session, owner, key, username="sms-ann", pending="v1:AAAA", code="111111")
    assert forged.json()["code"] == "DIRECT_PENDING_INVALID"


async def test_approving_in_the_robinhood_app(client, session):
    user, key = await _user(session), _key()
    first = await _link(client, session, user, key, username="prompt-ann")
    assert first.status_code == 409 and first.json()["code"] == "DIRECT_APPROVAL_REQUIRED"
    pending = first.json()["pending"]
    not_yet = await _link(client, session, user, key, username="prompt-ann", pending=pending)
    assert not_yet.json()["code"] == "DIRECT_APPROVAL_REQUIRED"
    FakeRobinhoodConnector.approved = True
    done = await _link(client, session, user, key, username="prompt-ann", pending=pending)
    assert done.status_code == 200, done.text


async def _linked(client, session):
    user, key = await _user(session), _key()
    r = await _link(client, session, user, key)
    return user, key, await session.get(BrokerageConnection, r.json()[0]["id"])


async def _confirm_buy(client, session, user, conn, key, amount="1000"):
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    headers = await auth_headers(session, user, step_up=True)
    data = (await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                           brokerage_connection_id=conn.id, amount=amount)).json()
    assert data["needs_device_key"] is True and data["batch_token"], data
    return await client.post("/trades/confirm", json={"batch_token": data["batch_token"], "acknowledged": True},
                             headers={**headers, "X-Device-Key": key})


async def test_buys_are_dollar_amounts_in_the_linked_account(client, session):
    user, key, conn = await _linked(client, session)
    r = await _confirm_buy(client, session, user, conn, key)
    assert r.status_code == 200, r.text
    placed = FakeRobinhoodConnector.placed
    assert {p["ticker"] for p in placed} == {"AAPL", "MSFT"}
    assert all(p["notional"] and p["units"] is None and p["account"] == "5RH123456" for p in placed)
    assert sum(Decimal(p["notional"]) for p in placed) == Decimal("1000.00")
    trades = (await session.execute(select(Trade).where(Trade.brokerage_connection_id == conn.id))).scalars().all()
    assert trades and all(t.status == TradeStatus.filled for t in trades)


async def test_refreshed_tokens_are_sealed_again(client, session):
    user, key, conn = await _linked(client, session)
    stored = await _stored(session, conn, key)
    stored["session"]["access_token"] = "expired"
    conn.direct_login_enc = await DataKeyService(session).seal_with_device(
        user.id, DIRECT_LOGIN, json.dumps(stored), parse_device_key(key), f"robinhood:{conn.account_id}")
    await session.commit()

    assert (await _confirm_buy(client, session, user, conn, key)).status_code == 200
    assert FakeRobinhoodConnector.refreshed == 1
    assert all(p["token"] == "fresh" for p in FakeRobinhoodConnector.placed)
    assert (await _stored(session, conn, key))["session"]["refresh_token"] == "r2"


async def test_an_ended_sign_in_asks_to_link_again(client, session):
    user, key, conn = await _linked(client, session)
    stored = await _stored(session, conn, key)
    stored["session"]["refresh_token"] = "dead"
    conn.direct_login_enc = await DataKeyService(session).seal_with_device(
        user.id, DIRECT_LOGIN, json.dumps(stored), parse_device_key(key), f"robinhood:{conn.account_id}")
    await session.commit()
    r = await _confirm_buy(client, session, user, conn, key)
    assert r.status_code == 409 and r.json()["code"] == "DIRECT_RELINK_REQUIRED"
    assert FakeRobinhoodConnector.placed == []


async def test_a_sealed_login_only_opens_for_its_own_account(client, session):
    user, key, conn = await _linked(client, session)
    other = BrokerageConnection(user_id=user.id, brokerage_slug="robinhood", account_id="another-ref",
                                is_active=True, can_trade=True, direct_login_enc=conn.direct_login_enc)
    session.add(other)
    await session.commit()
    r = await _confirm_buy(client, session, user, other, key)
    assert r.status_code == 400 and r.json()["code"] == "DEVICE_KEY_INVALID"
    assert FakeRobinhoodConnector.placed == []
