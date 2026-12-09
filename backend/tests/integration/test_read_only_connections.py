"""Read-only connections: an account marked can_trade=False is refused at preview and
again at placement; an unknown capability (null) leaves the decision to the broker."""
from sqlalchemy import select

from app.models.OrderModel import BatchOrderStatus, TradeBatchOrder
from tests.helpers import auth_headers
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
    conn.can_trade = False           # e.g. the brokerage made the account read-only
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
