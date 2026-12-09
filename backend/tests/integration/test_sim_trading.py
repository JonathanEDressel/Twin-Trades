"""The simulated (test) brokerage is off for every user until an admin turns it on for them."""
import uuid

from sqlalchemy import select, update

from app.brokerages import Factory
from app.brokerages.simulated.Adapter import SimulatedAdapter
from app.models.BrokerageModel import BrokerageConnection
from app.models.OrderModel import BatchOrderStatus, TradeBatchOrder
from app.models.UserModel import User, UserRole
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import _confirm, _portfolio, _preview, _user

if "simulated" not in Factory._registry:
    Factory.BrokerageFactory.register(SimulatedAdapter())


async def _sim_connection(session, user) -> BrokerageConnection:
    conn = BrokerageConnection(user_id=user.id, brokerage_slug="simulated",
                               account_id=f"SIM-{uuid.uuid4().hex[:8]}", is_active=True)
    session.add(conn)
    await session.commit()
    await session.refresh(conn)
    return conn


async def _sim_preview(client, session, user):
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    conn = await _sim_connection(session, user)
    headers = await auth_headers(session, user, step_up=True)
    resp = await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                          brokerage_connection_id=conn.id, amount="1000")
    assert resp.status_code == 200, resp.text
    return headers, resp.json()


async def test_off_by_default(session):
    user = User(email=f"{uuid.uuid4().hex[:8]}@twintrades.dev", username=f"u{uuid.uuid4().hex[:8]}",
                password_hash="x")
    session.add(user)
    await session.commit()
    await session.refresh(user)
    assert user.sim_trading_enabled is False


async def test_hidden_without_the_flag_even_for_admins(client, session):
    admin = await _user(session, role=UserRole.ultimate_admin)
    resp = await client.get("/brokerages/available", headers=await auth_headers(session, admin))
    assert "simulated" not in resp.json()

    initiate = await client.post("/brokerages/oauth/initiate", json={"brokerage_slug": "simulated"},
                                 headers=await auth_headers(session, admin, step_up=True))
    assert initiate.status_code == 400


async def test_offered_to_a_regular_user_with_the_flag(client, session):
    user = await _user(session, sim_trading_enabled=True)
    resp = await client.get("/brokerages/available", headers=await auth_headers(session, user))
    assert "simulated" in resp.json()


async def test_preview_blocked_without_the_flag(client, session):
    user = await _user(session)
    _, data = await _sim_preview(client, session, user)
    assert data["batch_token"] is None
    assert any(c["code"] == "SIM_TRADING_OFF" and not c["ok"] for c in data["checks"])


async def test_flag_on_trades_without_live_trading(client, session):
    user = await _user(session, sim_trading_enabled=True, live_trading_enabled=False)
    headers, data = await _sim_preview(client, session, user)
    assert data["batch_token"], data["checks"]
    out = await _confirm(client, headers, data["batch_token"])
    assert out.status_code == 200, out.text
    assert out.json()["status"] == "completed"


async def test_gateway_refuses_when_turned_off_after_preview(client, session):
    user = await _user(session, sim_trading_enabled=True)
    headers, data = await _sim_preview(client, session, user)
    await session.execute(update(User).where(User.id == user.id).values(sim_trading_enabled=False))
    await session.commit()
    out = await _confirm(client, headers, data["batch_token"])
    assert out.status_code == 200, out.text
    orders = (await session.execute(select(TradeBatchOrder))).scalars().all()
    mine = [o for o in orders if o.block_reason == "sim_trading_off"]
    assert mine and all(o.status == BatchOrderStatus.blocked for o in mine)


async def test_admin_turns_it_on_per_user(client, session):
    admin = await _user(session, role=UserRole.ultimate_admin)
    user = await _user(session)
    headers = await auth_headers(session, admin, step_up=True)
    resp = await client.patch(f"/admin/users/{user.id}", json={"sim_trading_enabled": True}, headers=headers)
    assert resp.status_code == 200, resp.text
    listing = await client.get("/admin/users", params={"search": user.username}, headers=headers)
    row = next(u for u in listing.json()["users"] if u["id"] == user.id)
    assert row["sim_trading_enabled"] is True

    settings = await client.get("/users/me/trading", headers=await auth_headers(session, user))
    assert settings.json()["sim_trading_enabled"] is True


async def test_user_cannot_turn_it_on_themselves(client, session):
    user = await _user(session)
    resp = await client.put("/users/me/trading", json={"sim_trading_enabled": True},
                            headers=await auth_headers(session, user, step_up=True))
    assert resp.status_code == 422
