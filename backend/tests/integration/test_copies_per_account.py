"""A user can copy one portfolio in several brokerage accounts, but only once per account."""
from sqlalchemy import select

from app.models.OrderModel import TradeBatchOrder
from app.models.PortfolioModel import UserPortfolio
from tests.helpers import auth_headers
from tests.integration.test_trade_safety import _confirm, _connection, _portfolio, _preview, _user


async def _start(client, headers, portfolio_id, connection_id):
    return await _preview(client, headers, kind="initial_buy", portfolio_id=portfolio_id,
                          brokerage_connection_id=connection_id, amount="1000")


async def _open_copies(session, user_id, portfolio_id):
    session.expire_all()
    return list((await session.execute(select(UserPortfolio).where(
        UserPortfolio.user_id == user_id, UserPortfolio.portfolio_id == portfolio_id,
        UserPortfolio.left_at.is_(None)))).scalars().all())


async def test_one_copy_in_each_account(client, session):
    user = await _user(session)
    uid = user.id
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    roth = await _connection(session, user, account="roth-ira")
    taxable = await _connection(session, user, account="taxable")
    headers = await auth_headers(session, user)
    pid, roth_id, taxable_id = portfolio.id, roth.id, taxable.id

    for conn_id in (roth_id, taxable_id):
        preview = await _start(client, headers, pid, conn_id)
        assert preview.status_code == 200 and preview.json()["batch_token"], preview.text
        assert (await _confirm(client, headers, preview.json()["batch_token"])).status_code == 200

    copies = await _open_copies(session, uid, pid)
    assert sorted(c.brokerage_connection_id for c in copies) == sorted([roth_id, taxable_id])

    # A second copy in the Roth IRA is refused before anything is planned.
    again = await _start(client, headers, pid, roth_id)
    assert again.status_code == 409

    # Still one portfolio on the user's list, however many accounts copy it.
    mine = await client.get("/portfolios/mine", headers=headers)
    assert [p["id"] for p in mine.json()].count(pid) == 1
    detail = await client.get(f"/portfolios/{pid}", headers=headers)
    assert len(detail.json()["my_copies"]) == 2


async def test_two_reviews_for_one_account_make_one_copy(client, session):
    user = await _user(session)
    uid = user.id
    portfolio = await _portfolio(session, {"AAPL": 60, "MSFT": 40})
    roth = await _connection(session, user, account="roth-ira")
    headers = await auth_headers(session, user)
    pid, roth_id = portfolio.id, roth.id

    first = await _start(client, headers, pid, roth_id)
    second = await _start(client, headers, pid, roth_id)    # both reviewed before either confirmed
    assert first.json()["batch_token"] and second.json()["batch_token"]

    assert (await _confirm(client, headers, first.json()["batch_token"])).status_code == 200
    refused = await _confirm(client, headers, second.json()["batch_token"])
    assert refused.status_code == 409

    assert len(await _open_copies(session, uid, pid)) == 1
    placed = (await session.execute(select(TradeBatchOrder).where(
        TradeBatchOrder.batch_id == second.json()["batch_id"],
        TradeBatchOrder.status.notin_(["planned"])))).scalars().all()
    assert placed == []       # nothing from the refused review was sent
