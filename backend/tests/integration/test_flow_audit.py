"""Buying, selling and rebalancing edge cases found in the December 2026 flow audit."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select, update

from app.jobs.ReconcileOrders import run_reconciliation
from app.models.OrderModel import BatchOrderStatus, MembershipPosition, TradeBatch, TradeBatchOrder, TradeBatchStatus
from app.models.PortfolioModel import UserPortfolio
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import (
    BROKER, _confirm, _connection, _event, _fresh_broker, _membership, _portfolio, _preview, _user,  # noqa: F401
)

P = Decimal


async def _units(session, membership_id: int) -> dict:
    rows = (await session.execute(
        select(MembershipPosition).where(MembershipPosition.membership_id == membership_id)
        .execution_options(populate_existing=True)
    )).scalars()
    return {r.ticker: P(r.units) for r in rows}


async def _membership_row(session, membership_id: int) -> UserPortfolio:
    return (await session.execute(
        select(UserPortfolio).where(UserPortfolio.id == membership_id).execution_options(populate_existing=True)
    )).scalar_one()


class TestRebalanceAligned:

    async def test_missing_price_never_closes_the_update(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        await _membership(session, user, portfolio, conn, {"AAPL": 10})
        del BROKER.prices["AAPL"]            # price outage
        event = await _event(session, portfolio, {"AAPL": 100})
        headers = await auth_headers(session, user)
        data = (await _preview(client, headers, kind="rebalance", rebalance_event_id=event.id)).json()
        assert not any(c["code"] == "ALREADY_ALIGNED" for c in data["checks"])
        # Not recorded: once prices are back the user can still review it.
        BROKER.prices["AAPL"] = P("100")
        again = await _preview(client, headers, kind="rebalance", rebalance_event_id=event.id)
        assert again.status_code == 200


class TestPendingSells:

    async def test_shares_being_sold_are_not_sold_again(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        m = await _membership(session, user, portfolio, conn, {"AAPL": 10})
        BROKER.positions = {"AAPL": P("10")}
        BROKER.fill_status = "submitted"     # accepted, not filled yet
        headers = await auth_headers(session, user, step_up=True)

        data = (await _preview(client, headers, kind="full_sell", portfolio_id=portfolio.id)).json()
        out = await _confirm(client, headers, data["batch_token"])
        assert out.status_code == 200, out.text
        # Accepted isn't sold: the copy stays open until the sale fills.
        assert (await _membership_row(session, m.id)).left_at is None

        again = (await _preview(client, headers, kind="full_sell", portfolio_id=portfolio.id)).json()
        assert again["batch_token"] is None and again["orders"] == []

        for order in BROKER.orders.values():
            order["status"] = "filled"
        await run_reconciliation(session)
        assert (await _membership_row(session, m.id)).left_at is not None
        assert (await _units(session, m.id))["AAPL"] == P("0")

    async def test_cancelled_order_keeps_its_partial_fill(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        m = await _membership(session, user, portfolio, conn, {"AAPL": 10})
        BROKER.positions = {"AAPL": P("10")}
        BROKER.fill_status = "submitted"
        headers = await auth_headers(session, user, step_up=True)
        data = (await _preview(client, headers, kind="full_sell", portfolio_id=portfolio.id)).json()
        assert (await _confirm(client, headers, data["batch_token"])).status_code == 200

        for order in BROKER.orders.values():
            order.update(status="cancelled", filled_units=P("4"), filled_price=P("100"))
        await run_reconciliation(session)
        assert (await _units(session, m.id))["AAPL"] == P("6")
        assert (await _membership_row(session, m.id)).left_at is None   # 6 shares still in the copy


class TestFailedStart:

    async def test_start_that_buys_nothing_closes_the_copy(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
        conn = await _connection(session, user)
        headers = await auth_headers(session, user, step_up=True)
        body = dict(kind="initial_buy", portfolio_id=portfolio.id, brokerage_connection_id=conn.id, amount="1000")
        data = (await _preview(client, headers, **body)).json()
        BROKER.buying_power = P("0")        # the cash went elsewhere before approval
        out = (await _confirm(client, headers, data["batch_token"])).json()
        assert out["status"] == "failed"
        copy = (await session.execute(
            select(UserPortfolio).where(UserPortfolio.user_id == user.id).execution_options(populate_existing=True)
        )).scalar_one()
        assert copy.left_at is not None and P(copy.allocated_amount) == 0

        # Starting again in the same account isn't refused as a duplicate.
        BROKER.buying_power = P("100000")
        retry = await _preview(client, headers, **body)
        assert retry.status_code == 200 and retry.json()["batch_token"]


class TestRecovery:

    async def test_abandoned_batch_gets_a_final_status(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        headers = await auth_headers(session, user)
        await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                       brokerage_connection_id=conn.id, amount="500")
        batch_id = (await session.execute(select(TradeBatch.id).where(TradeBatch.user_id == user.id))).scalar_one()
        # As if the server stopped between confirming and placing.
        await session.execute(
            update(TradeBatch).where(TradeBatch.id == batch_id).values(
                status=TradeBatchStatus.confirmed, confirmed_at=datetime.now(timezone.utc) - timedelta(hours=1))
        )
        await session.commit()
        counts = await run_reconciliation(session)
        assert counts["abandoned"] >= 1
        batch = (await session.execute(
            select(TradeBatch).where(TradeBatch.id == batch_id).execution_options(populate_existing=True)
        )).scalar_one()
        assert batch.status == TradeBatchStatus.failed
        statuses = (await session.execute(
            select(TradeBatchOrder.status).where(TradeBatchOrder.batch_id == batch.id)
        )).scalars().all()
        assert statuses and all(s == BatchOrderStatus.failed for s in statuses)
        assert BROKER.calls == []

    async def test_deleting_the_account_ends_its_copies(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        m = await _membership(session, user, portfolio, conn, {"AAPL": 1})
        headers = await auth_headers(session, user, step_up=True)
        resp = await client.delete("/users/me", headers=headers)
        assert resp.status_code in (200, 204), resp.text
        assert (await _membership_row(session, m.id)).left_at is not None
