"""Read-only vs trading connections (plan 4.1): SnapTrade's Fidelity and standard Robinhood
logins are read-only; Robinhood trading needs an Agentic Trading login. A read-only account
is refused at preview and again at placement, and can be upgraded through the portal."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import select

from app.brokerages.snaptrade.Client import SnapTradeClient
from app.models.BrokerageModel import BrokerageConnection
from app.models.OrderModel import BatchOrderStatus, TradeBatchOrder
from tests.helpers import auth_headers, give_snaptrade_secret
from tests.integration.test_trade_safety import (  # noqa: F401 - _fresh_broker is an autouse fixture
    BROKER, _confirm, _connection, _fresh_broker, _portfolio, _preview, _user,
)


async def test_a_read_only_account_cannot_preview_trades(client, session):
    user = await _user(session)
    portfolio, conn = await _portfolio(session, {"AAPL": 100}), await _connection(session, user)
    conn.can_trade = False
    await session.commit()
    headers = await auth_headers(session, user, step_up=True)
    data = (await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                           brokerage_connection_id=conn.id, amount="500")).json()
    assert data["batch_token"] is None
    assert any(c["code"] == "READ_ONLY_ACCOUNT" and not c["ok"] for c in data["checks"])


async def test_an_account_that_turns_read_only_is_refused_at_placement(client, session):
    user = await _user(session)
    portfolio, conn = await _portfolio(session, {"AAPL": 100}), await _connection(session, user)
    headers = await auth_headers(session, user, step_up=True)
    data = (await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                           brokerage_connection_id=conn.id, amount="500")).json()
    assert data["batch_token"]
    conn.can_trade = False           # e.g. the user downgraded the login at SnapTrade
    await session.commit()
    assert (await _confirm(client, headers, data["batch_token"])).status_code == 200
    assert BROKER.calls == []
    orders = (await session.execute(select(TradeBatchOrder).where(
        TradeBatchOrder.brokerage_connection_id == conn.id))).scalars().all()
    assert orders and all(o.status == BatchOrderStatus.blocked and o.block_reason == "read_only_account"
                          for o in orders)


async def test_unknown_capability_leaves_the_decision_to_the_broker(client, session):
    user = await _user(session)
    portfolio, conn = await _portfolio(session, {"AAPL": 100}), await _connection(session, user)
    assert conn.can_trade is None
    headers = await auth_headers(session, user, step_up=True)
    data = (await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                           brokerage_connection_id=conn.id, amount="500")).json()
    assert data["batch_token"] and not any(c["code"] == "READ_ONLY_ACCOUNT" for c in data["checks"])


async def test_sync_records_each_logins_trading_capability():
    client = SnapTradeClient()
    sdk = MagicMock()
    sdk.account_information.alist_user_accounts = AsyncMock(return_value=SimpleNamespace(body=[
        {"id": "acct-rh", "institution_name": "Robinhood", "name": "Ind", "brokerage_authorization": "auth-read",
         "number": "123456789"},
        {"id": "acct-agentic", "institution_name": "Robinhood", "name": "Agent", "brokerage_authorization": "auth-trade"},
        {"id": "acct-off", "institution_name": "Robinhood", "name": "Off", "brokerage_authorization": "auth-disabled"},
    ]))
    sdk.connections.alist_brokerage_authorizations = AsyncMock(return_value=SimpleNamespace(body=[
        {"id": "auth-read", "type": "read", "disabled": False},
        {"id": "auth-trade", "type": "trade", "disabled": False},
        {"id": "auth-disabled", "type": "trade", "disabled": True},
    ]))
    client._sdk = sdk
    accounts = {a["snaptrade_account_id"]: a for a in await client.list_accounts("u", "s")}
    assert accounts["acct-rh"]["can_trade"] is False
    assert accounts["acct-agentic"]["can_trade"] is True
    assert accounts["acct-off"]["can_trade"] is False
    assert accounts["acct-rh"]["account_number_masked"].endswith("6789")


async def test_a_failed_capability_lookup_is_unknown_not_allowed_or_refused():
    client = SnapTradeClient()
    sdk = MagicMock()
    sdk.account_information.alist_user_accounts = AsyncMock(return_value=SimpleNamespace(body=[
        {"id": "a", "institution_name": "Fidelity", "brokerage_authorization": "x"}]))
    sdk.connections.alist_brokerage_authorizations = AsyncMock(side_effect=RuntimeError("down"))
    client._sdk = sdk
    assert (await client.list_accounts("u", "s"))[0]["can_trade"] is None


async def test_portal_asks_for_trading_where_available():
    client = SnapTradeClient()
    sdk = MagicMock()
    sdk.authentication.alogin_snap_trade_user = AsyncMock(
        return_value=SimpleNamespace(body={"redirectURI": "https://app.snaptrade.com/x"}))
    client._sdk = sdk
    await client.login_portal_url("u", "s", "twintrades://snaptrade")
    kwargs = sdk.authentication.alogin_snap_trade_user.call_args.kwargs
    assert kwargs["connection_type"] == "trade-if-available" and kwargs["custom_redirect"] == "twintrades://snaptrade"
    assert "reconnect" not in kwargs


async def test_enable_trading_reconnects_that_login_with_step_up(client, session):
    user = await _user(session, snaptrade_user_id="snap-up")
    await give_snaptrade_secret(session, user)
    conn = BrokerageConnection(user_id=user.id, brokerage_slug="snaptrade", account_id="acct-1",
                               brokerage_authorization_id="auth-1", can_trade=False, is_active=True)
    session.add(conn)
    await session.commit()

    without = await client.post(f"/brokerages/snaptrade/connections/{conn.id}/enable-trading",
                                headers=await auth_headers(session, user))
    assert without.status_code == 403

    with patch("app.services.SnapTradeService.SnapTradeClient") as MockClient:
        MockClient.return_value.login_portal_url = AsyncMock(return_value="https://app.snaptrade.com/re")
        r = await client.post(f"/brokerages/snaptrade/connections/{conn.id}/enable-trading",
                              headers=await auth_headers(session, user, step_up=True))
    assert r.status_code == 200 and r.json()["portal_url"].startswith("https://")
    kwargs = MockClient.return_value.login_portal_url.call_args.kwargs
    assert kwargs == {"connection_type": "trade", "reconnect": "auth-1"}

    stranger = await _user(session)
    other = await client.post(f"/brokerages/snaptrade/connections/{conn.id}/enable-trading",
                              headers=await auth_headers(session, stranger, step_up=True))
    assert other.status_code == 404


async def test_sync_stores_the_capability(client, session):
    user = await _user(session, snaptrade_user_id="snap-sync-cap")
    await give_snaptrade_secret(session, user)
    with patch("app.services.SnapTradeService.SnapTradeClient") as MockClient:
        MockClient.return_value.list_accounts = AsyncMock(return_value=[
            {"snaptrade_account_id": "R1", "brokerage_name": "Robinhood", "account_name": "Ind",
             "account_number_masked": "1234", "brokerage_authorization_id": "a1", "can_trade": False}])
        r = await client.post("/brokerages/snaptrade/accounts/sync", headers=await auth_headers(session, user))
    assert [c["can_trade"] for c in r.json() if c["account_id"] == "R1"] == [False]
