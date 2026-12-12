"""Per-portfolio dollar amounts (plan 3.2): the minimum to start, adding money through the
swipe-confirmed preview, and cash already set aside. Withdrawing part of a copy is never
offered; money comes out by deleting the portfolio from an account (and choosing to sell)."""
import uuid
from decimal import Decimal

from sqlalchemy import select

from app.helper import OrderPlanning
from app.models.OrderModel import (
    BatchOrderStatus, ContributionKind, MembershipPosition, PortfolioContribution, TradeBatch, TradeBatchKind,
    TradeBatchOrder, TradeBatchStatus,
)
from app.models.PortfolioModel import UserPortfolio
from app.models.UserModel import User, UserRole
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import (  # noqa: F401 - _fresh_broker is an autouse fixture
    BROKER, _confirm, _connection, _fresh_broker, _membership, _portfolio, _preview, _user,
)

P = Decimal


# ── Planning ────────────────────────────────────────────────────────────────

def test_adding_money_only_buys_and_fills_the_gaps():
    weights = {"AAPL": P("0.5"), "MSFT": P("0.5")}
    plan = OrderPlanning.plan_add(weights, {"AAPL": P("10")}, {"AAPL": P("100"), "MSFT": P("50")}, P("200"), True)
    assert [(o.ticker, o.action, o.est_amount) for o in plan.orders] == [("MSFT", "buy", P("200.00"))]


# ── Builders ────────────────────────────────────────────────────────────────

async def _joined(client, session, user, amount="1000"):
    """A user who joined a 60/40 AAPL/MSFT portfolio with `amount` through the real flow."""
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    conn = await _connection(session, user)
    headers = await auth_headers(session, user)
    data = (await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                           brokerage_connection_id=conn.id, amount=amount)).json()
    out = await _confirm(client, headers, data["batch_token"])
    assert out.status_code == 200, out.text
    membership = (await session.execute(select(UserPortfolio).where(
        UserPortfolio.user_id == user.id, UserPortfolio.portfolio_id == portfolio.id))).scalar_one()
    BROKER.calls.clear()
    return portfolio, conn, headers, membership


async def _admin_headers(session):
    tag = uuid.uuid4().hex[:8]
    admin = User(email=f"{tag}@twintrades.dev", username=f"a{tag}", password_hash="x", role=UserRole.admin)
    session.add(admin)
    await session.commit()
    return await auth_headers(session, admin)


# ── Starting amount ─────────────────────────────────────────────────────────

class TestMinimum:

    async def test_starting_below_the_minimum_is_refused(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        headers = await auth_headers(session, user)
        r = await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                           brokerage_connection_id=conn.id, amount="99.99")
        assert r.status_code == 400 and r.json()["code"] == "BELOW_MINIMUM"

    async def test_admins_set_the_minimum(self, client, session):
        admin_headers = await _admin_headers(session)
        try:
            assert (await client.get("/admin/settings", headers=admin_headers)).json()["min_investment"] == "100.00"
            for bad in ("5", "1000000", "abc"):
                r = await client.put("/admin/settings", headers=admin_headers, json={"min_investment": bad})
                assert r.status_code == 422
            r = await client.put("/admin/settings", headers=admin_headers, json={"min_investment": "50"})
            assert r.status_code == 200

            user = await _user(session)
            portfolio = await _portfolio(session, {"AAPL": 100})
            conn = await _connection(session, user)
            headers = await auth_headers(session, user)
            r = await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio.id,
                               brokerage_connection_id=conn.id, amount="60")
            assert r.status_code == 200 and r.json()["batch_token"]
            detail = (await client.get(f"/portfolios/{portfolio.id}", headers=headers)).json()
            assert detail["min_investment"] == "50.00"
        finally:
            await client.put("/admin/settings", headers=admin_headers, json={"min_investment": "100"})

    async def test_settings_need_an_admin(self, client, session):
        headers = await auth_headers(session, await _user(session))
        assert (await client.get("/admin/settings", headers=headers)).status_code == 403
        assert (await client.put("/admin/settings", headers=headers, json={"min_investment": "10"})).status_code == 403

    async def test_joining_records_the_start_amount(self, client, session):
        user = await _user(session)
        _, _, _, membership = await _joined(client, session, user, amount="1000")
        assert membership.allocated_amount == P("1000.00")
        contribution = (await session.execute(select(PortfolioContribution).where(
            PortfolioContribution.membership_id == membership.id))).scalar_one()
        assert contribution.kind == ContributionKind.start and contribution.amount == P("1000.00")


# ── Adding money ────────────────────────────────────────────────────────────

class TestAdd:

    async def test_adding_buys_toward_targets_and_records_it(self, client, session):
        user = await _user(session)
        portfolio, conn, headers, membership = await _joined(client, session, user)
        data = (await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, amount="500")).json()
        assert data["kind"] == "add_funds" and data["batch_token"], data
        assert {(o["ticker"], o["action"], o["est_amount"]) for o in data["orders"]} == {
            ("AAPL", "buy", "300.00"), ("MSFT", "buy", "200.00")}
        assert BROKER.calls == []

        out = await _confirm(client, headers, data["batch_token"])
        assert out.status_code == 200 and out.json()["status"] == "completed"
        await session.refresh(membership)
        assert membership.allocated_amount == P("1500.00")
        positions = {p.ticker: p.units for p in (await session.execute(
            select(MembershipPosition).where(MembershipPosition.membership_id == membership.id))).scalars()}
        assert positions == {"AAPL": P("9"), "MSFT": P("12")}
        kinds = [c.kind for c in (await session.execute(select(PortfolioContribution).where(
            PortfolioContribution.membership_id == membership.id).order_by(PortfolioContribution.id))).scalars()]
        assert kinds == [ContributionKind.start, ContributionKind.add]

    async def test_adding_needs_a_copy_and_a_sensible_amount(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        headers = await auth_headers(session, user)
        r = await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, amount="100")
        assert r.status_code == 404
        r = await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, amount="5")
        assert r.status_code == 400 and r.json()["code"] == "BELOW_MINIMUM"
        for bad in ({"amount": "-10"}, {"amount": "0"}, {}):
            r = await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, **bad)
            assert r.status_code == 422

    async def test_with_two_copies_the_account_must_be_chosen(self, client, session):
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        first, second = await _connection(session, user), await _connection(session, user)
        await _membership(session, user, portfolio, first, {"AAPL": 1})
        await _membership(session, user, portfolio, second, {"AAPL": 1})
        headers = await auth_headers(session, user)
        r = await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, amount="100")
        assert r.status_code == 400 and "Choose" in r.json()["error"]
        r = await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, amount="100",
                           brokerage_connection_id=second.id)
        assert r.status_code == 200 and r.json()["orders"][0]["ticker"] == "AAPL"

    async def test_cash_set_aside_for_waiting_orders_counts(self, client, session):
        user = await _user(session)
        portfolio, conn, headers, membership = await _joined(client, session, user)
        BROKER.buying_power = P("1000")
        waiting = TradeBatch(user_id=user.id, kind=TradeBatchKind.rebalance, status=TradeBatchStatus.partial,
                             portfolio_id=portfolio.id, token_hash=uuid.uuid4().hex, payload_hash="x",
                             expires_at=membership.joined_at)
        session.add(waiting)
        await session.flush()
        session.add(TradeBatchOrder(batch_id=waiting.id, seq=1, brokerage_connection_id=conn.id, ticker="NVDA",
                                    action="buy", notional=P("800"), est_amount=P("800"),
                                    status=BatchOrderStatus.deferred, client_order_id=str(uuid.uuid4())))
        await session.commit()
        data = (await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, amount="500")).json()
        assert data["batch_token"] is None
        cash = next(c for c in data["checks"] if c["code"] == "CASH")
        assert not cash["ok"] and "$200.00 available" in cash["text"]


# ── No withdrawing; deleting from one account ───────────────────────────────

class TestNoWithdraw:

    async def test_withdrawing_is_refused(self, client, session):
        user = await _user(session)
        portfolio, conn, headers, _ = await _joined(client, session, user)
        for body in ({"amount": "200"}, {}, {"amount": "200", "brokerage_connection_id": conn.id}):
            r = await _preview(client, headers, kind="withdraw", portfolio_id=portfolio.id, **body)
            assert r.status_code == 400 and r.json()["code"] == "WITHDRAW_NOT_ALLOWED"
        assert BROKER.calls == []

    async def test_a_withdraw_review_from_before_is_never_placed(self, client, session):
        user = await _user(session)
        portfolio, _, headers, membership = await _joined(client, session, user)
        data = (await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, amount="100")).json()
        batch = (await session.execute(select(TradeBatch).where(
            TradeBatch.user_id == user.id, TradeBatch.status == TradeBatchStatus.previewed))).scalar_one()
        batch.kind = TradeBatchKind.withdraw          # as if previewed before withdrawing was removed
        await session.commit()
        out = await _confirm(client, headers, data["batch_token"])
        assert out.status_code == 400 and out.json()["code"] == "WITHDRAW_NOT_ALLOWED"
        assert BROKER.calls == []

    async def test_a_closed_copy_cannot_be_changed_by_an_old_review(self, client, session):
        user = await _user(session)
        portfolio, _, headers, membership = await _joined(client, session, user)
        data = (await _preview(client, headers, kind="add_funds", portfolio_id=portfolio.id, amount="100")).json()
        membership.left_at = membership.joined_at
        await session.commit()
        out = await _confirm(client, headers, data["batch_token"])
        assert out.status_code == 409
        assert BROKER.calls == []


async def _two_copies(client, session, user):
    """The same 60/40 portfolio copied in two accounts (a Roth IRA and a taxable account)."""
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    roth = await _connection(session, user, account="roth")
    taxable = await _connection(session, user, account="taxable")
    headers = await auth_headers(session, user)
    ids = (portfolio.id, roth.id, taxable.id)
    for conn_id in ids[1:]:
        data = (await _preview(client, headers, kind="initial_buy", portfolio_id=ids[0],
                               brokerage_connection_id=conn_id, amount="1000")).json()
        assert (await _confirm(client, headers, data["batch_token"])).status_code == 200
    BROKER.calls.clear()
    return ids, headers


async def _open_by_account(session, user_id, portfolio_id):
    session.expire_all()
    rows = (await session.execute(select(UserPortfolio).where(
        UserPortfolio.user_id == user_id, UserPortfolio.portfolio_id == portfolio_id,
        UserPortfolio.left_at.is_(None)))).scalars().all()
    return {r.brokerage_connection_id: r.id for r in rows}


class TestDeleteOneCopy:

    async def test_deleting_without_selling_closes_only_that_account(self, client, session):
        user = await _user(session)
        uid = user.id
        (pid, roth, taxable), headers = await _two_copies(client, session, user)
        copies = await _open_by_account(session, uid, pid)

        r = await client.delete(f"/portfolios/{pid}/leave", params={"membership_id": copies[roth]}, headers=headers)
        assert r.status_code == 200
        assert set(await _open_by_account(session, uid, pid)) == {taxable}
        assert BROKER.calls == []                                   # nothing sold

        # Someone else's (or an already closed) copy is not found.
        again = await client.delete(f"/portfolios/{pid}/leave", params={"membership_id": copies[roth]},
                                    headers=headers)
        assert again.status_code == 404

    async def test_selling_one_account_sells_and_closes_only_that_copy(self, client, session):
        user = await _user(session)
        uid = user.id
        (pid, roth, taxable), headers = await _two_copies(client, session, user)
        BROKER.positions = {"AAPL": P("100"), "MSFT": P("100")}

        both = (await _preview(client, headers, kind="full_sell", portfolio_id=pid)).json()
        one = (await _preview(client, headers, kind="full_sell", portfolio_id=pid,
                              brokerage_connection_id=roth)).json()
        assert len(both["orders"]) == 2 * len(one["orders"]) > 0
        assert all(o["action"] == "sell" for o in one["orders"])

        out = await _confirm(client, headers, one["batch_token"])
        assert out.status_code == 200, out.text
        assert set(await _open_by_account(session, uid, pid)) == {taxable}


# ── What the user sees ──────────────────────────────────────────────────────

async def test_portfolio_detail_lists_my_copies(client, session):
    user = await _user(session)
    portfolio, conn, headers, membership = await _joined(client, session, user)
    detail = (await client.get(f"/portfolios/{portfolio.id}", headers=headers)).json()
    assert len(detail["my_copies"]) == 1
    copy = detail["my_copies"][0]
    assert copy["membership_id"] == membership.id and copy["allocated_amount"] == "1000.00"
    assert copy["positions"] == 2 and P(copy["cost_basis"]) == P("1000.00")
    other = await auth_headers(session, await _user(session))
    assert (await client.get(f"/portfolios/{portfolio.id}", headers=other)).json()["my_copies"] == []


# ── Loopholes closed by the security audit ──────────────────────────────────

class TestStartOnlyThroughAPreview:

    async def test_join_with_an_account_needs_a_preview(self, client, session):
        """An empty copy on an account would skip the minimum to start (adds need only $10)."""
        from tests.integration.test_trade_safety import _connection, _portfolio
        user = await _user(session)
        portfolio = await _portfolio(session, {"AAPL": 100})
        conn = await _connection(session, user)
        headers = await auth_headers(session, user)
        resp = await client.post("/portfolios/join", headers=headers,
                                 json={"portfolio_id": portfolio.id, "brokerage_connection_id": conn.id})
        assert resp.status_code == 400 and resp.json()["code"] == "PREVIEW_REQUIRED"
        rows = (await session.execute(select(UserPortfolio).where(UserPortfolio.user_id == user.id))).all()
        assert rows == []

    async def test_a_start_confirmed_after_the_portfolio_went_private_is_refused(self, client, session):
        from tests.integration.test_trade_safety import BROKER, _confirm, _join_preview
        user = await _user(session)
        portfolio, _, headers, resp = await _join_preview(client, session, user)
        token = resp.json()["batch_token"]
        assert token
        portfolio.is_active = False
        await session.commit()
        out = await _confirm(client, headers, token)
        assert out.status_code == 409 and out.json()["code"] == "PORTFOLIO_UNAVAILABLE"
        assert BROKER.calls == []
