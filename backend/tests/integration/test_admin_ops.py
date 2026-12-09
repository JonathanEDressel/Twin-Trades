"""Admin operations views: batch monitor, system health, brokerage overview."""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.helper.Security import Security
from app.models.BrokerageModel import BrokerageConnection
from app.models.CongressModel import AppSetting
from app.models.OrderModel import BatchOrderStatus, TradeBatch, TradeBatchKind, TradeBatchOrder, TradeBatchStatus
from app.models.PortfolioModel import Portfolio
from app.models.TradeModel import Trade, TradeAction, TradeStatus
from app.models.UserModel import User, UserRole
from tests.helpers import auth_headers

SECRET_TOKEN = "sealed-token-must-never-appear"


async def _user(session, role=UserRole.user) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=f"{tag}@twintrades.dev", username=f"u{tag}", password_hash=Security.hash_password("Pw-12345678!"),
                role=role)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _connection(session, user, slug="fidelity", active=True, can_trade=True) -> BrokerageConnection:
    conn = BrokerageConnection(user_id=user.id, brokerage_slug=slug, account_id=uuid.uuid4().hex,
                               brokerage_name=slug.title(), account_name="Jane Q Public Individual",
                               account_number_masked="••••1234", access_token_enc=SECRET_TOKEN,
                               direct_login_enc=SECRET_TOKEN, can_trade=can_trade, is_active=active,
                               revoked_at=None if active else datetime.now(timezone.utc))
    session.add(conn)
    await session.commit()
    await session.refresh(conn)
    return conn


async def _batch(session, user, conn, status=TradeBatchStatus.completed, orders=(("AAPL", BatchOrderStatus.filled, None),)):
    portfolio = Portfolio(name=f"P{uuid.uuid4().hex[:6]}", description=None)
    session.add(portfolio)
    await session.flush()
    batch = TradeBatch(user_id=user.id, kind=TradeBatchKind.add_funds, status=status, portfolio_id=portfolio.id,
                       brokerage_connection_id=conn.id, amount=Decimal("250.00"),
                       token_hash=uuid.uuid4().hex + uuid.uuid4().hex, payload_hash="x" * 64,
                       expires_at=datetime.now(timezone.utc) + timedelta(minutes=2))
    session.add(batch)
    await session.flush()
    for seq, (ticker, order_status, reason) in enumerate(orders):
        trade = None
        if order_status in (BatchOrderStatus.filled, BatchOrderStatus.failed):
            trade = Trade(user_id=user.id, brokerage_connection_id=conn.id, ticker=ticker, action=TradeAction.buy,
                          quantity=Decimal("1"), status=TradeStatus.filled if order_status == BatchOrderStatus.filled
                          else TradeStatus.failed, error_message="TimeoutError" if reason else None,
                          client_order_id=str(uuid.uuid4()), batch_id=batch.id)
            session.add(trade)
            await session.flush()
        session.add(TradeBatchOrder(batch_id=batch.id, seq=seq, brokerage_connection_id=conn.id, ticker=ticker,
                                    action="buy", units=Decimal("1"), est_amount=Decimal("100.00"),
                                    status=order_status, client_order_id=str(uuid.uuid4()),
                                    trade_id=trade.id if trade else None, block_reason=reason))
    await session.commit()
    return batch


ENDPOINTS = ["/admin/trades/batches", "/admin/trades/summary", "/admin/system", "/admin/brokerages"]


async def test_admin_ops_endpoints_are_admin_only(client, session):
    user = await _user(session)
    headers = await auth_headers(session, user)
    for path in ENDPOINTS:
        assert (await client.get(path, headers=headers)).status_code == 403, path
        assert (await client.get(path)).status_code in (401, 403), path


async def test_batch_monitor_lists_filters_and_drills_in(client, session):
    admin = await _user(session, UserRole.admin)
    owner = await _user(session)
    conn = await _connection(session, owner)
    ok = await _batch(session, owner, conn)
    bad = await _batch(session, owner, conn, status=TradeBatchStatus.partial, orders=(
        ("MSFT", BatchOrderStatus.filled, None),
        ("NVDA", BatchOrderStatus.blocked, "not_enough_cash"),
        ("TSLA", BatchOrderStatus.failed, "broker_error"),
    ))
    headers = await auth_headers(session, admin)

    body = (await client.get("/admin/trades/batches", params={"user_id": owner.id}, headers=headers)).json()
    assert body["total"] == 2 and [b["id"] for b in body["batches"]] == [bad.id, ok.id]
    row = body["batches"][0]
    assert row["user"] == {"id": owner.id, "username": owner.username}
    assert row["order_count"] == 3 and row["problem_count"] == 2 and row["brokerage_slug"] == "fidelity"
    assert "email" not in str(body) and owner.email not in str(body)

    only = (await client.get("/admin/trades/batches", params={"user_id": owner.id, "problems": "true"},
                             headers=headers)).json()
    assert [b["id"] for b in only["batches"]] == [bad.id]
    partial = (await client.get("/admin/trades/batches", params={"user_id": owner.id, "status": "partial"},
                                headers=headers)).json()
    assert [b["id"] for b in partial["batches"]] == [bad.id]
    assert (await client.get("/admin/trades/batches", params={"status": "bogus"}, headers=headers)).status_code == 400

    detail = (await client.get(f"/admin/trades/batches/{bad.id}", headers=headers)).json()
    assert [o["ticker"] for o in detail["orders"]] == ["MSFT", "NVDA", "TSLA"]
    assert detail["orders"][1]["block_reason"] == "not_enough_cash"
    assert detail["orders"][2]["trade_status"] == "failed" and detail["orders"][2]["trade_error"] == "TimeoutError"
    assert SECRET_TOKEN not in str(detail)
    assert (await client.get("/admin/trades/batches/999999", headers=headers)).status_code == 404


async def test_trade_summary_counts_problems_by_reason(client, session):
    admin = await _user(session, UserRole.admin)
    owner = await _user(session)
    conn = await _connection(session, owner)
    await _batch(session, owner, conn, status=TradeBatchStatus.partial, orders=(
        ("NVDA", BatchOrderStatus.blocked, "over_daily_limit"),
    ))
    body = (await client.get("/admin/trades/summary", params={"days": 7},
                             headers=await auth_headers(session, admin))).json()
    reasons = {r["key"]: r["count"] for r in body["problems_by_reason"]}
    assert reasons.get("over_daily_limit", 0) >= 1
    assert any(r["key"] == "partial" for r in body["batches_by_status"])


async def test_system_reports_jobs_switches_and_counts_without_secrets(client, session):
    from app.helper.Config import settings
    admin = await _user(session, UserRole.ultimate_admin)
    for key, value in (("congress_last_fetch_at", "2026-12-01T10:00:00+00:00"), ("congress_last_error", "SourceError")):
        row = await session.get(AppSetting, key)
        if row is None:
            session.add(AppSetting(key=key, value=value))
        else:
            row.value = value
    await session.commit()

    response = await client.get("/admin/system", headers=await auth_headers(session, admin))
    assert response.status_code == 200
    body = response.json()
    assert body["database_ok"] is True and body["env"] == settings.ENV
    jobs = {j["id"]: j for j in body["jobs"]}
    assert jobs["congress_fetch"]["last_run_at"].startswith("2026-12-01")
    assert jobs["congress_fetch"]["last_error"] == "SourceError"
    switches = {s["key"]: s["enabled"] for s in body["switches"]}
    assert switches["FIDELITY_DIRECT_ENABLED"] == bool(settings.FIDELITY_DIRECT_ENABLED)
    assert switches["ROBINHOOD_DIRECT_ENABLED"] == bool(getattr(settings, "ROBINHOOD_DIRECT_ENABLED", False))
    assert body["counts"]["users"] >= 1
    text = response.text
    for secret in (settings.JWT_SECRET, settings.BROKERAGE_ENCRYPTION_KEY, settings.DB_PASSWORD):
        if secret:
            assert secret not in text


async def test_brokerages_overview_is_aggregate_and_masked(client, session):
    admin = await _user(session, UserRole.admin)
    owner = await _user(session)
    slug = f"t{uuid.uuid4().hex[:6]}"
    await _connection(session, owner, slug=slug)
    await _connection(session, owner, slug=slug, active=False)
    response = await client.get("/admin/brokerages", headers=await auth_headers(session, admin))
    assert response.status_code == 200
    body = response.json()
    stats = {r["brokerage_slug"]: r for r in body["by_brokerage"]}
    assert stats[slug]["active"] == 1 and stats[slug]["disconnected"] == 1 and stats[slug]["users"] == 1
    mine = [r for r in body["recent"] if r["brokerage_slug"] == slug]
    assert mine and all(r["account_number_masked"] == "••••1234" for r in mine)
    assert SECRET_TOKEN not in response.text
    assert "Jane Q Public" not in response.text       # account nicknames can hold names
    assert owner.email not in response.text


class TestRebalancesAndSubscriptions:

    async def test_rebalance_answers_are_counted(self, client, session):
        from app.models.PortfolioModel import PortfolioHolding, UserPortfolio
        from app.models.TradeModel import RebalanceEvent, RebalanceEventHolding, RebalanceEventStatus, UserRebalanceDecision
        admin = await _user(session, UserRole.admin)
        portfolio = Portfolio(name=f"R{uuid.uuid4().hex[:6]}", is_active=True)
        session.add(portfolio)
        await session.flush()
        session.add(PortfolioHolding(portfolio_id=portfolio.id, ticker="AAPL", target_pct=Decimal("100")))
        earlier = datetime.now(timezone.utc) - timedelta(days=1)
        users = [await _user(session) for _ in range(3)]
        for u in users:
            session.add(UserPortfolio(user_id=u.id, portfolio_id=portfolio.id, joined_at=earlier))
        event = RebalanceEvent(portfolio_id=portfolio.id, triggered_by_id=admin.id,
                               status=RebalanceEventStatus.pending_confirmation,
                               expires_at=datetime.now(timezone.utc) + timedelta(hours=72))
        session.add(event)
        await session.flush()
        session.add(RebalanceEventHolding(event_id=event.id, ticker="AAPL", target_pct=Decimal("100"),
                                          previous_target_pct=Decimal("60")))
        session.add(UserRebalanceDecision(user_id=users[0].id, event_id=event.id, decision="confirmed"))
        session.add(UserRebalanceDecision(user_id=users[1].id, event_id=event.id, decision="ignored"))
        await session.commit()

        headers = await auth_headers(session, admin)
        body = (await client.get("/admin/rebalances?open=true", headers=headers)).json()
        row = next(e for e in body["events"] if e["id"] == event.id)
        assert (row["followers"], row["approved"], row["skipped"], row["waiting"]) == (3, 1, 1, 1)
        assert row["triggered_by"] == admin.username and row["changes"][0]["ticker"] == "AAPL"
        closed = (await client.get("/admin/rebalances?open=false", headers=headers)).json()
        assert all(e["id"] != event.id for e in closed["events"])

    async def test_subscriptions_overview_has_no_transaction_ids(self, client, session):
        from app.models.SubscriptionModel import Subscription, SubscriptionPlan, SubscriptionStatus
        admin = await _user(session, UserRole.admin)
        buyer = await _user(session)
        session.add(Subscription(user_id=buyer.id, plan=SubscriptionPlan.monthly, status=SubscriptionStatus.active,
                                 apple_transaction_id="TXN-SECRET-1", apple_original_transaction_id="ORIG-SECRET-1",
                                 amount_paid=Decimal("8.99"), product_id="com.twintrades.app.monthly",
                                 expires_at=datetime.now(timezone.utc) + timedelta(days=3)))
        await session.commit()
        resp = await client.get("/admin/subscriptions", headers=await auth_headers(session, admin))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["by_plan"].get("monthly", 0) >= 1 and body["renewing_soon"] >= 1
        assert any(s["user"]["id"] == buyer.id for s in body["subscriptions"])
        assert "SECRET" not in resp.text
        regular = await _user(session)
        assert (await client.get("/admin/subscriptions", headers=await auth_headers(session, regular))).status_code == 403
