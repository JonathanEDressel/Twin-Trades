"""Trade safety and the swipe-to-confirm gate (Phase 1.5 + 4.3)."""
import pathlib
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.brokerages import Factory
from app.brokerages.Base import BrokerageCreds, IBrokerageAdapter
from app.helper.Security import Security
from app.models.BrokerageModel import BrokerageConnection
from app.models.OrderModel import (
    BatchOrderStatus, BrokerageAuditLog, MembershipPosition, TradeBatch, TradeBatchKind, TradeBatchOrder,
    TradeBatchStatus, UserConfirmation,
)
from app.models.PortfolioModel import Portfolio, PortfolioHolding, UserPortfolio
from app.models.TradeModel import RebalanceEvent, RebalanceEventHolding, RebalanceEventStatus, Trade, TradeStatus
from app.models.UserModel import User
from app.services import AuditChain
from app.services.OrderGateway import OrderGateway, payload_hash
from tests.helpers import auth_headers

P = Decimal


class FakeBroker(IBrokerageAdapter):
    """A live (real-money style) broker we can steer from tests."""
    SLUG = "fakelive"
    IS_AVAILABLE = True
    IS_LIVE = True

    def __init__(self):
        self.reset()

    def reset(self):
        self.calls: list[dict] = []
        self.prices = {"AAPL": P("100"), "MSFT": P("50"), "NVDA": P("200")}
        self.positions: dict[str, Decimal] = {}
        self.buying_power: Decimal | None = P("100000")
        self.fill_status = "filled"
        self.orders: dict[str, dict] = {}

    def get_auth_url(self, state): return "https://example.invalid"
    async def exchange_code(self, code): return {}
    async def refresh_token(self, token): return {}
    async def revoke(self, creds): return None
    async def get_quote(self, ticker): return self.prices.get(ticker)

    async def get_quotes(self, creds, tickers):
        return {t: self.prices[t] for t in tickers if t in self.prices}

    async def get_positions(self, creds):
        return [{"ticker": t, "quantity": q, "market_value": q * self.prices.get(t, P(0)), "price": self.prices.get(t)}
                for t, q in self.positions.items()]

    async def get_buying_power(self, creds):
        return self.buying_power

    async def place_order(self, creds: BrokerageCreds, ticker, action, *, quantity=None, notional=None):
        self.calls.append({"ticker": ticker, "action": action, "quantity": quantity, "notional": notional})
        order_id = f"FAKE-{len(self.calls)}"
        price = self.prices[ticker]
        units = quantity if quantity is not None else (notional / price).quantize(P("0.000001"))
        self.orders[order_id] = {"status": self.fill_status, "filled_units": units, "filled_price": price}
        if action == "sell":
            self.positions[ticker] = self.positions.get(ticker, P(0)) - units
        return {"broker_order_id": order_id, "status": self.fill_status,
                "filled_price": price if self.fill_status == "filled" else None,
                "filled_units": units if self.fill_status == "filled" else None}

    async def get_order(self, creds, broker_order_id):
        return self.orders.get(broker_order_id)


BROKER = FakeBroker()
if "fakelive" not in Factory._registry:
    Factory.BrokerageFactory.register(BROKER)
else:
    BROKER = Factory._registry["fakelive"]


@pytest.fixture(autouse=True)
def _fresh_broker():
    BROKER.reset()
    yield


# ── Builders ─────────────────────────────────────────────────────────────────

async def _user(session, **kw) -> User:
    tag = uuid.uuid4().hex[:10]
    defaults = dict(live_trading_enabled=True, subscription_exempt=True)
    defaults.update(kw)
    user = User(email=f"{tag}@twintrades.dev", username=f"u{tag}", password_hash="x", **defaults)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _connection(session, user, account=None) -> BrokerageConnection:
    conn = BrokerageConnection(user_id=user.id, brokerage_slug="fakelive",
                               account_id=account or uuid.uuid4().hex[:8], is_active=True)
    session.add(conn)
    await session.commit()
    await session.refresh(conn)
    return conn


async def _portfolio(session, holdings: dict) -> Portfolio:
    p = Portfolio(name=f"P {uuid.uuid4().hex[:4]}", is_active=True)
    session.add(p)
    await session.flush()
    for t, pct in holdings.items():
        session.add(PortfolioHolding(portfolio_id=p.id, ticker=t, target_pct=P(str(pct))))
    await session.commit()
    await session.refresh(p)
    return p


async def _membership(session, user, portfolio, conn, positions: dict | None = None) -> UserPortfolio:
    m = UserPortfolio(user_id=user.id, portfolio_id=portfolio.id, brokerage_connection_id=conn.id if conn else None)
    session.add(m)
    await session.flush()
    for t, units in (positions or {}).items():
        session.add(MembershipPosition(membership_id=m.id, ticker=t, units=P(str(units)), cost_basis=P(0)))
    await session.commit()
    await session.refresh(m)
    return m


async def _event(session, portfolio, holdings: dict) -> RebalanceEvent:
    e = RebalanceEvent(portfolio_id=portfolio.id, status=RebalanceEventStatus.pending_confirmation,
                       expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
    session.add(e)
    await session.flush()
    for t, pct in holdings.items():
        session.add(RebalanceEventHolding(event_id=e.id, ticker=t, target_pct=P(str(pct))))
    await session.commit()
    await session.refresh(e)
    return e


async def _preview(client, headers, **body):
    return await client.post("/trades/preview", json=body, headers=headers)


async def _confirm(client, headers, token, acknowledged=True):
    return await client.post("/trades/confirm", json={"batch_token": token, "acknowledged": acknowledged},
                             headers=headers)


async def _join_preview(client, session, user, amount="1000"):
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    conn = await _connection(session, user)
    headers = await auth_headers(session, user)
    resp = await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                          brokerage_connection_id=conn.id, amount=amount)
    return portfolio, conn, headers, resp


# ── Preview ──────────────────────────────────────────────────────────────────

class TestPreview:

    async def test_preview_places_nothing(self, client, session):
        user = await _user(session)
        portfolio, conn, _, resp = await _join_preview(client, session, user)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["batch_token"]
        assert {(o["ticker"], o["action"], o["est_amount"]) for o in data["orders"]} == {
            ("AAPL", "buy", "600.00"), ("MSFT", "buy", "400.00"),
        }
        assert "2 orders" in data["disclaimer"]
        assert BROKER.calls == []
        assert (await session.execute(select(UserPortfolio).where(UserPortfolio.user_id == user.id))).first() is None

    async def test_live_trading_off_blocks_preview(self, client, session):
        user = await _user(session, live_trading_enabled=False)
        _, _, _, resp = await _join_preview(client, session, user)
        data = resp.json()
        assert data["batch_token"] is None
        assert any(c["code"] == "LIVE_TRADING_OFF" and not c["ok"] for c in data["checks"])

    async def test_no_trading_limits(self, client, session):
        # Per-order and daily limits were removed: a large batch isn't blocked for size.
        user = await _user(session)
        _, _, _, resp = await _join_preview(client, session, user, amount="90000")
        data = resp.json()
        assert not any(c["code"] in ("PER_ORDER_LIMIT", "DAILY_LIMIT") for c in data["checks"])

    async def test_not_enough_cash_blocks_preview(self, client, session):
        user = await _user(session)
        BROKER.buying_power = P("10")
        _, _, _, resp = await _join_preview(client, session, user)
        data = resp.json()
        assert data["batch_token"] is None
        assert any(c["code"] == "CASH" and not c["ok"] for c in data["checks"])

    async def test_other_users_connection_is_not_found(self, client, session):
        owner, intruder = await _user(session), await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, owner)
        headers = await auth_headers(session, intruder)
        resp = await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                              brokerage_connection_id=conn.id, amount="500")
        assert resp.status_code == 404


# ── Confirmation gate ────────────────────────────────────────────────────────

class TestConfirm:

    async def test_needs_no_password(self, client, session):
        # Approving the previewed batch is the control; no password is asked for.
        user = await _user(session)
        _, _, _, resp = await _join_preview(client, session, user)
        plain = await auth_headers(session, user)
        out = await _confirm(client, plain, resp.json()["batch_token"])
        assert out.status_code == 200, out.text
        conf = (await session.execute(
            select(UserConfirmation).where(UserConfirmation.user_id == user.id)
        )).scalars().one()
        assert conf.step_up_jti    # the access token's id is recorded instead

    async def test_needs_acknowledgement(self, client, session):
        user = await _user(session)
        _, _, headers, resp = await _join_preview(client, session, user)
        out = await _confirm(client, headers, resp.json()["batch_token"], acknowledged=False)
        assert out.status_code == 400
        assert BROKER.calls == []

    async def test_places_exactly_the_previewed_orders(self, client, session):
        user = await _user(session)
        portfolio, conn, headers, resp = await _join_preview(client, session, user)
        out = await _confirm(client, headers, resp.json()["batch_token"])
        assert out.status_code == 200, out.text
        assert out.json()["status"] == "completed"
        assert sorted((c["ticker"], c["notional"]) for c in BROKER.calls) == [("AAPL", P("600.00")), ("MSFT", P("400.00"))]

        membership = (await session.execute(
            select(UserPortfolio).where(UserPortfolio.user_id == user.id, UserPortfolio.portfolio_id == portfolio.id)
        )).scalar_one()
        positions = {p.ticker: p.units for p in (await session.execute(
            select(MembershipPosition).where(MembershipPosition.membership_id == membership.id)
        )).scalars()}
        assert positions == {"AAPL": P("6"), "MSFT": P("8")}

        confirmation = (await session.execute(
            select(UserConfirmation).where(UserConfirmation.user_id == user.id)
        )).scalar_one()
        assert confirmation.step_up_jti and confirmation.disclaimer_version
        trades = (await session.execute(select(Trade).where(Trade.user_id == user.id))).scalars().all()
        assert {t.status for t in trades} == {TradeStatus.filled}
        assert all(t.client_order_id for t in trades)

        logs = (await session.execute(
            select(BrokerageAuditLog).where(BrokerageAuditLog.user_id == user.id)
        )).scalars().all()
        assert [l.event for l in logs] == ["placed", "placed"]
        assert all(l.confirmed_at is not None for l in logs)
        assert await AuditChain.verify_chain(session) is None

    async def test_token_is_single_use(self, client, session):
        user = await _user(session)
        _, _, headers, resp = await _join_preview(client, session, user)
        token = resp.json()["batch_token"]
        assert (await _confirm(client, headers, token)).status_code == 200
        again = await _confirm(client, headers, token)
        assert again.status_code == 409
        assert len(BROKER.calls) == 2

    async def test_expired_token_refused(self, client, session):
        user = await _user(session)
        _, _, headers, resp = await _join_preview(client, session, user)
        await session.execute(update(TradeBatch).where(TradeBatch.user_id == user.id)
                              .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await session.commit()
        out = await _confirm(client, headers, resp.json()["batch_token"])
        assert out.status_code == 409
        assert BROKER.calls == []

    async def test_other_users_token_not_found(self, client, session):
        user, other = await _user(session), await _user(session)
        _, _, _, resp = await _join_preview(client, session, user)
        other_headers = await auth_headers(session, other)
        out = await _confirm(client, other_headers, resp.json()["batch_token"])
        assert out.status_code == 404
        assert BROKER.calls == []

    async def test_changed_orders_refused(self, client, session):
        user = await _user(session)
        _, _, headers, resp = await _join_preview(client, session, user)
        batch = (await session.execute(select(TradeBatch).where(TradeBatch.user_id == user.id))).scalar_one()
        await session.execute(update(TradeBatchOrder).where(TradeBatchOrder.batch_id == batch.id)
                              .values(notional=P("9999.00"), est_amount=P("9999.00")))
        await session.commit()
        out = await _confirm(client, headers, resp.json()["batch_token"])
        assert out.status_code == 409
        assert BROKER.calls == []

    async def test_gateway_refuses_unconfirmed_batch(self, session):
        user = await _user(session)
        conn = await _connection(session, user)
        batch = TradeBatch(user_id=user.id, kind=TradeBatchKind.initial_buy, status=TradeBatchStatus.confirmed,
                           token_hash=uuid.uuid4().hex, payload_hash="", expires_at=datetime.now(timezone.utc))
        session.add(batch)
        await session.flush()
        order = TradeBatchOrder(batch_id=batch.id, seq=1, brokerage_connection_id=conn.id, ticker="AAPL",
                                action="buy", notional=P("10"), est_amount=P("10"), est_price=P("100"),
                                client_order_id=str(uuid.uuid4()))
        session.add(order)
        await session.flush()
        batch.payload_hash = payload_hash([order])
        await session.commit()
        result = await OrderGateway(session).execute(batch.id)
        assert result.status == TradeBatchStatus.failed
        assert BROKER.calls == []

    async def test_live_switch_rechecked_at_placement(self, client, session):
        user = await _user(session)
        _, _, headers, resp = await _join_preview(client, session, user)
        user.live_trading_enabled = False
        await session.commit()
        out = await _confirm(client, headers, resp.json()["batch_token"])
        assert out.status_code == 200
        assert out.json()["status"] == "failed"
        assert all(o["status"] == "blocked" for o in out.json()["orders"])
        assert BROKER.calls == []

    async def test_pending_broker_status_is_not_recorded_as_filled(self, client, session):
        user = await _user(session)
        BROKER.fill_status = "pending"
        _, _, headers, resp = await _join_preview(client, session, user)
        out = await _confirm(client, headers, resp.json()["batch_token"])
        assert out.status_code == 200
        trades = (await session.execute(select(Trade).where(Trade.user_id == user.id))).scalars().all()
        assert {t.status for t in trades} == {TradeStatus.submitted}
        assert (await session.execute(select(MembershipPosition).join(
            UserPortfolio, UserPortfolio.id == MembershipPosition.membership_id
        ).where(UserPortfolio.user_id == user.id))).first() is None

        # The broker fills them later; reconciling records the fill once.
        from app.jobs.ReconcileOrders import run_reconciliation
        for o in BROKER.orders.values():
            o["status"] = "filled"
        await run_reconciliation(session)
        await run_reconciliation(session)
        units = (await session.execute(select(MembershipPosition.units).join(
            UserPortfolio, UserPortfolio.id == MembershipPosition.membership_id
        ).where(UserPortfolio.user_id == user.id, MembershipPosition.ticker == "AAPL"))).scalar_one()
        assert units == P("6")


# ── Rebalances and per-copy sizing ───────────────────────────────────────────

class TestRebalance:

    async def test_rebalance_sells_first_and_only_this_copy(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        # Two copies in one account: only the first is being rebalanced.
        mine = await _membership(session, user, portfolio, conn, {"AAPL": 10})
        other_portfolio = await _portfolio(session, {"AAPL": 100})
        await _membership(session, user, other_portfolio, conn, {"AAPL": 10})
        BROKER.positions = {"AAPL": P("20")}
        event = await _event(session, portfolio, {"MSFT": 100})
        headers = await auth_headers(session, user)

        resp = await _preview(client, headers, kind="rebalance", rebalance_event_id=event.id)
        data = resp.json()
        assert [(o["action"], o["ticker"]) for o in data["orders"]] == [("sell", "AAPL"), ("buy", "MSFT")]
        assert P(data["orders"][0]["units"]) == P("10")   # this copy's 10, not the account's 20

        out = await _confirm(client, headers, data["batch_token"])
        assert out.status_code == 200, out.text
        assert [c["action"] for c in BROKER.calls] == ["sell", "buy"]
        units = {p.ticker: p.units for p in (await session.execute(
            select(MembershipPosition).where(MembershipPosition.membership_id == mine.id)
        )).scalars()}
        assert units["AAPL"] == P("0") and units["MSFT"] == P("20")

        # The decision is recorded once; a second review is refused.
        again = await _preview(client, headers, kind="rebalance", rebalance_event_id=event.id)
        assert again.status_code == 409
        # The shared event is untouched by one user's trades.
        await session.refresh(event)
        assert event.status == RebalanceEventStatus.pending_confirmation

    async def test_rebalance_already_aligned_is_done(self, client, session):
        # The copy already matches the new targets: nothing to approve, and the update
        # must not linger as "waiting for you" until it expires.
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        await _membership(session, user, portfolio, conn, {"AAPL": 10})
        BROKER.positions = {"AAPL": P("10")}
        event = await _event(session, portfolio, {"AAPL": 100})
        headers = await auth_headers(session, user)
        data = (await _preview(client, headers, kind="rebalance", rebalance_event_id=event.id)).json()
        assert data["orders"] == [] and data["batch_token"] is None
        assert any(c["code"] == "ALREADY_ALIGNED" and c["ok"] for c in data["checks"])
        assert not any(c["code"] == "NOTHING_TO_TRADE" for c in data["checks"])
        pending = (await client.get("/rebalances/pending", headers=headers)).json()
        assert all(e["id"] != event.id for e in pending)
        assert BROKER.calls == []

    async def test_no_short_selling(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        await _membership(session, user, portfolio, conn, {"AAPL": 10})
        BROKER.positions = {"AAPL": P("3")}   # the user sold some outside the app
        event = await _event(session, portfolio, {"MSFT": 100})
        headers = await auth_headers(session, user)
        data = (await _preview(client, headers, kind="rebalance", rebalance_event_id=event.id)).json()
        assert data["batch_token"] is None
        assert any(c["code"] == "SHARES_HELD" and not c["ok"] for c in data["checks"])

    async def test_membership_without_connection_is_skipped_not_redirected(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        await _connection(session, user)   # exists, but the copy isn't on it
        await _membership(session, user, portfolio, None, {"AAPL": 10})
        event = await _event(session, portfolio, {"MSFT": 100})
        headers = await auth_headers(session, user)
        data = (await _preview(client, headers, kind="rebalance", rebalance_event_id=event.id)).json()
        assert data["orders"] == []
        assert any(c["code"] == "MEMBERSHIP_SKIPPED" for c in data["checks"])

    async def test_buys_wait_for_sale_proceeds(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        await _membership(session, user, portfolio, conn, {"AAPL": 10})
        BROKER.positions = {"AAPL": P("10")}
        BROKER.buying_power = P("0")
        event = await _event(session, portfolio, {"MSFT": 100})
        headers = await auth_headers(session, user)
        data = (await _preview(client, headers, kind="rebalance", rebalance_event_id=event.id)).json()
        assert data["batch_token"], data["checks"]
        out = (await _confirm(client, headers, data["batch_token"])).json()
        assert out["status"] == "partial"
        assert [o["status"] for o in out["orders"]] == ["filled", "deferred"]

        BROKER.buying_power = P("5000")   # proceeds settled
        from app.jobs.ReconcileOrders import run_reconciliation
        await run_reconciliation(session)
        assert [c["action"] for c in BROKER.calls] == ["sell", "buy"]
        batch = (await session.execute(select(TradeBatch).where(TradeBatch.user_id == user.id))).scalar_one()
        assert batch.status == TradeBatchStatus.completed

    async def test_full_sell_only_sells_this_copy_and_leaves(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        mine = await _membership(session, user, portfolio, conn, {"AAPL": 4})
        BROKER.positions = {"AAPL": P("50")}
        headers = await auth_headers(session, user)
        data = (await _preview(client, headers, kind="full_sell", portfolio_id=portfolio.id)).json()
        out = await _confirm(client, headers, data["batch_token"])
        assert out.status_code == 200
        assert BROKER.calls == [{"ticker": "AAPL", "action": "sell", "quantity": P("4"), "notional": None}]
        await session.refresh(mine)
        assert mine.left_at is not None


# ── Old paths, settings, disconnect, audit ───────────────────────────────────

class TestOldPathsAndSettings:

    async def test_old_rebalance_confirm_is_gone(self, client, session):
        user = await _user(session)
        headers = await auth_headers(session, user)
        resp = await client.post("/rebalances/1/confirm", headers=headers)
        assert resp.status_code == 410

    async def test_join_with_amount_needs_preview(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        headers = await auth_headers(session, user)
        resp = await client.post("/portfolios/join", json={
            "portfolio_id": portfolio.id, "brokerage_connection_id": conn.id, "investment_amount": "500",
        }, headers=headers)
        assert resp.status_code == 400 and resp.json()["code"] == "PREVIEW_REQUIRED"
        assert BROKER.calls == []

    async def test_users_cant_switch_live_trading_themselves(self, client, session):
        user = await _user(session)
        headers = await auth_headers(session, user)
        resp = await client.put("/users/me/trading", json={"live_trading_enabled": False}, headers=headers)
        assert resp.status_code == 403
        same = await client.put("/users/me/trading", json={"live_trading_enabled": True}, headers=headers)
        assert same.status_code == 200 and same.json()["live_trading_enabled"] is True

    async def test_live_trading_is_on_by_default_and_only_site_admins_change_it(self, client, session):
        from app.models.UserModel import User, UserRole
        user = User(email=f"{uuid.uuid4().hex[:8]}@twintrades.dev", username=f"d{uuid.uuid4().hex[:8]}",
                    password_hash="x")
        session.add(user)
        await session.commit()
        assert user.live_trading_enabled is True
        admin = await auth_headers(session, await _user(session, role=UserRole.admin), step_up=True)
        resp = await client.patch(f"/admin/users/{user.id}", json={"live_trading_enabled": False}, headers=admin)
        assert resp.status_code == 403
        site = await auth_headers(session, await _user(session, role=UserRole.ultimate_admin), step_up=True)
        resp = await client.patch(f"/admin/users/{user.id}", json={"live_trading_enabled": False}, headers=site)
        assert resp.status_code == 200
        body = (await client.get("/users/me/trading", headers=await auth_headers(session, user))).json()
        assert body["live_trading_enabled"] is False

    async def test_limits_are_not_settings(self, client, session):
        user = await _user(session)
        headers = await auth_headers(session, user)
        resp = await client.put("/users/me/trading", json={"per_order_limit": "30000"}, headers=headers)
        assert resp.status_code == 422
        body = (await client.get("/users/me/trading", headers=headers)).json()
        assert "per_order_limit" not in body and "daily_limit" not in body

    async def test_place_order_only_called_by_gateway(self):
        app_dir = pathlib.Path(__file__).resolve().parents[2] / "app"
        offenders = []
        for path in app_dir.rglob("*.py"):
            rel = path.relative_to(app_dir).as_posix()
            # Adapters (brokerages/, and the direct adapters' shared base) are what the gateway calls.
            if rel in ("services/OrderGateway.py", "direct/Adapter.py") or rel.startswith("brokerages/"):
                continue
            text = path.read_text(encoding="utf-8")
            # Adapter orders, and a direct session's "place" call (app/direct/Session.py).
            if re.search(r"\.place_order\(", text) or re.search(r"""\.call\(\s*["']place["']""", text):
                offenders.append(rel)
        assert offenders == []

    async def test_audit_chain_detects_tampering(self, client, session):
        user = await _user(session)
        _, _, headers, resp = await _join_preview(client, session, user)
        await _confirm(client, headers, resp.json()["batch_token"])
        row = (await session.execute(
            select(BrokerageAuditLog).where(BrokerageAuditLog.user_id == user.id).order_by(BrokerageAuditLog.id)
        )).scalars().first()
        row.amount = "1000000"
        await session.commit()
        assert await AuditChain.verify_chain(session) == row.id
        row.amount = "600"
        await session.commit()


class TestDisconnect:

    async def test_disconnect_revokes(self, client, session):
        user = await _user(session)
        conn = await _connection(session, user)
        headers = await auth_headers(session, user)
        resp = await client.delete(f"/brokerages/connections/{conn.id}", headers=headers)
        assert resp.status_code in (200, 204), resp.text
        await session.refresh(conn)
        assert conn.revoked_at is not None and not conn.is_active

    async def test_other_users_connection_is_not_found(self, client, session):
        owner, intruder = await _user(session), await _user(session)
        conn = await _connection(session, owner)
        headers = await auth_headers(session, intruder)
        resp = await client.delete(f"/brokerages/connections/{conn.id}", headers=headers)
        assert resp.status_code == 404


# ── What members have put in, on the portfolio page ─────────────────────────

class TestCommunityInvested:

    async def _copy(self, session, portfolio, amount, left=False):
        user = await _user(session)
        m = UserPortfolio(user_id=user.id, portfolio_id=portfolio.id, allocated_amount=P(amount),
                          left_at=datetime.now(timezone.utc) if left else None)
        session.add(m)
        await session.commit()
        return user

    async def test_hidden_at_or_below_50k(self, client, session):
        portfolio = await _portfolio(session, {"AAPL": 100})
        viewer = await self._copy(session, portfolio, "30000")
        await self._copy(session, portfolio, "20000")
        await self._copy(session, portfolio, "90000", left=True)   # left: doesn't count
        body = (await client.get(f"/portfolios/{portfolio.id}", headers=await auth_headers(session, viewer))).json()
        assert body["community_invested"] is None

    async def test_rounded_to_nearest_thousand_above_50k(self, client, session):
        portfolio = await _portfolio(session, {"AAPL": 100})
        viewer = await self._copy(session, portfolio, "40000.00")
        await self._copy(session, portfolio, "13499.99")
        body = (await client.get(f"/portfolios/{portfolio.id}", headers=await auth_headers(session, viewer))).json()
        assert P(body["community_invested"]) == P("53000")
        await self._copy(session, portfolio, "500.01")   # 54,000.00 exactly
        body = (await client.get(f"/portfolios/{portfolio.id}", headers=await auth_headers(session, viewer))).json()
        assert P(body["community_invested"]) == P("54000")
        await self._copy(session, portfolio, "500")      # 54,500.00 rounds half up
        body = (await client.get(f"/portfolios/{portfolio.id}", headers=await auth_headers(session, viewer))).json()
        assert P(body["community_invested"]) == P("55000")
