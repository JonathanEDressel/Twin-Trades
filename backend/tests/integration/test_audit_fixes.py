"""Regression tests for the bugs fixed in the December audit."""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.helper.Security import Security
from app.models.AdminModel import ChangeLog, ErrorLog
from app.models.OrderModel import TradeBatch, TradeBatchKind, TradeBatchStatus
from app.models.PortfolioModel import Portfolio, PortfolioHolding, UserPortfolio
from app.models.TradeModel import RebalanceEvent, RebalanceEventStatus, UserRebalanceDecision
from app.models.UserModel import User, UserRole
from tests.helpers import auth_headers, with_step_up


async def _user(session, role=UserRole.user, **extra) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=f"{tag}@twintrades.dev", username=f"u{tag}",
                password_hash=Security.hash_password("Pw-12345678!"), role=role, **extra)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _portfolio(session, active=True) -> Portfolio:
    portfolio = Portfolio(name=f"P{uuid.uuid4().hex[:6]}", description="d", is_active=active)
    session.add(portfolio)
    await session.flush()
    session.add(PortfolioHolding(portfolio_id=portfolio.id, ticker="AAPL", target_pct=Decimal("100")))
    await session.commit()
    await session.refresh(portfolio)
    return portfolio


async def _follow(session, user, portfolio, amount=None, left=False) -> UserPortfolio:
    membership = UserPortfolio(user_id=user.id, portfolio_id=portfolio.id, allocated_amount=amount,
                               left_at=datetime.now(timezone.utc) if left else None)
    session.add(membership)
    await session.commit()
    return membership


# ── Admin portfolios ────────────────────────────────────────────────────────

async def test_portfolio_with_followers_cannot_be_deleted(client, session):
    admin = await _user(session, UserRole.admin)
    follower = await _user(session)
    portfolio = await _portfolio(session)
    await _follow(session, follower, portfolio, left=True)   # even a past follower has records

    r = await client.delete(f"/admin/portfolios/{portfolio.id}", headers=await auth_headers(session, admin, step_up=True))
    assert r.status_code == 409
    assert "private" in r.json()["error"]
    assert await session.get(Portfolio, portfolio.id) is not None


async def test_portfolio_without_followers_can_be_deleted(client, session):
    admin = await _user(session, UserRole.admin)
    portfolio = await _portfolio(session)
    r = await client.delete(f"/admin/portfolios/{portfolio.id}", headers=await auth_headers(session, admin, step_up=True))
    assert r.status_code == 200, r.text


async def test_holdings_payload_is_validated(client, session):
    admin = await _user(session, UserRole.admin)
    portfolio = await _portfolio(session)
    headers = await auth_headers(session, admin)
    url = f"/admin/portfolios/{portfolio.id}/holdings"

    bad = [
        {"holdings": [{"ticker": "AAPL"}]},                                             # no pct
        {"holdings": [{"ticker": "A" * 11, "target_pct": "100"}]},                      # too long
        {"holdings": [{"ticker": "AA PL", "target_pct": "100"}]},                       # not a ticker
        {"holdings": [{"ticker": "AAPL", "target_pct": "-5"}]},                         # negative
        {"holdings": [{"ticker": "AAPL", "target_pct": "50"}, {"ticker": "aapl", "target_pct": "50"}]},  # duplicate
        {"holdings": []},
    ]
    for body in bad:
        r = await client.put(url, json=body, headers=with_step_up(headers, admin))
        assert r.status_code == 422, (body, r.status_code, r.text)

    r = await client.put(url, json={"holdings": [{"ticker": "AAPL", "target_pct": "60"},
                                                 {"ticker": "BRK.B", "target_pct": "40"}]},
                         headers=with_step_up(headers, admin))
    assert r.status_code == 200, r.text


async def test_admin_can_clear_description_and_image(client, session):
    admin = await _user(session, UserRole.admin)
    portfolio = await _portfolio(session)
    portfolio.icon_url = "https://example.com/a.png"
    await session.commit()
    r = await client.patch(f"/admin/portfolios/{portfolio.id}", json={"description": "", "icon_url": ""},
                           headers=await auth_headers(session, admin))
    assert r.status_code == 200, r.text
    await session.refresh(portfolio)
    assert portfolio.description is None and portfolio.icon_url is None


async def test_admin_invested_is_money_directed_into_open_copies(client, session):
    admin = await _user(session, UserRole.admin)
    follower = await _user(session)
    portfolio = await _portfolio(session)
    await _follow(session, follower, portfolio, amount=Decimal("250.00"))
    other = await _portfolio(session)
    await _follow(session, follower, other, amount=Decimal("999.00"), left=True)   # left: not counted

    r = await client.get(f"/admin/users?search={follower.username}", headers=await auth_headers(session, admin))
    assert r.status_code == 200, r.text
    row = next(u for u in r.json()["users"] if u["id"] == follower.id)
    assert Decimal(str(row["invested_amount"])) == Decimal("250.00")


# ── Admin changelog and error logs ──────────────────────────────────────────

async def test_changelog_and_logs_are_paginated_objects(client, session):
    admin = await _user(session, UserRole.admin)
    session.add(ChangeLog(actor_id=admin.id, entity_type="user", entity_id=admin.id, action="update", detail="role"))
    session.add(ErrorLog(path="/x", method="GET", status_code=500, message="ValueError (request r1)", traceback="tb"))
    await session.commit()
    headers = await auth_headers(session, admin)

    r = await client.get("/admin/changelog?page=1&page_size=5", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"entries", "total", "page", "page_size"} and body["page_size"] == 5
    assert body["entries"]

    r = await client.get("/admin/logs?page=1&page_size=5", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["page_size"] == 5 and body["logs"]
    assert {"path", "method", "status_code", "message", "traceback", "created_at"} <= set(body["logs"][0])


# ── Visibility ──────────────────────────────────────────────────────────────

async def test_private_portfolio_hidden_unless_followed(client, session):
    stranger = await _user(session)
    follower = await _user(session)
    portfolio = await _portfolio(session, active=False)
    await _follow(session, follower, portfolio)

    r = await client.get(f"/portfolios/{portfolio.id}", headers=await auth_headers(session, stranger))
    assert r.status_code == 404
    r = await client.get(f"/portfolios/{portfolio.id}", headers=await auth_headers(session, follower))
    assert r.status_code == 200, r.text


# ── Leaving cancels open reviews ────────────────────────────────────────────

async def test_leaving_cancels_previewed_batches(client, session):
    user = await _user(session)
    portfolio = await _portfolio(session)
    await _follow(session, user, portfolio)
    batch = TradeBatch(user_id=user.id, kind=TradeBatchKind.add_funds, status=TradeBatchStatus.previewed,
                       portfolio_id=portfolio.id, amount=Decimal("50"),
                       token_hash=uuid.uuid4().hex + uuid.uuid4().hex, payload_hash="x" * 64,
                       expires_at=datetime.now(timezone.utc) + timedelta(minutes=2))
    session.add(batch)
    await session.commit()

    r = await client.delete(f"/portfolios/{portfolio.id}/leave", headers=await auth_headers(session, user))
    assert r.status_code == 200, r.text
    await session.refresh(batch)
    assert batch.status == TradeBatchStatus.cancelled


# ── Rebalances ──────────────────────────────────────────────────────────────

async def test_new_rebalance_expires_the_earlier_pending_one(session):
    from app.services.RebalanceService import RebalanceService
    admin = await _user(session, UserRole.admin)
    portfolio = await _portfolio(session)
    await _follow(session, await _user(session), portfolio)   # only followed portfolios get events
    first_id = (await RebalanceService(session).trigger_rebalance(portfolio.id, admin.id)).id
    second_id = (await RebalanceService(session).trigger_rebalance(portfolio.id, admin.id)).id
    rows = {e.id: e.status for e in (await session.execute(
        select(RebalanceEvent).where(RebalanceEvent.portfolio_id == portfolio.id)
        .execution_options(populate_existing=True))).scalars()}
    assert rows[first_id] == RebalanceEventStatus.expired
    assert rows[second_id] == RebalanceEventStatus.pending_confirmation


async def test_confirmed_rebalance_cannot_be_rejected(client, session):
    user = await _user(session)
    portfolio = await _portfolio(session)
    await _follow(session, user, portfolio)
    event = RebalanceEvent(portfolio_id=portfolio.id, status=RebalanceEventStatus.pending_confirmation,
                           expires_at=datetime.now(timezone.utc) + timedelta(hours=72))
    session.add(event)
    await session.flush()
    session.add(UserRebalanceDecision(user_id=user.id, event_id=event.id, decision="confirmed"))
    await session.commit()
    r = await client.post(f"/rebalances/{event.id}/reject", headers=await auth_headers(session, user))
    assert r.status_code == 409, r.text


# ── Input limits ────────────────────────────────────────────────────────────

async def test_profile_fields_are_limited(client, session):
    user = await _user(session)
    headers = await auth_headers(session, user)
    for body in ({"display_name": "x" * 101}, {"avatar_url": "http://insecure.example/a.png"},
                 {"apns_device_token": "a" * 256}, {"apns_device_token": "bad token!"}):
        r = await client.patch("/users/me", json=body, headers=headers)
        assert r.status_code == 422, (body, r.text)
    r = await client.patch("/users/me", json={"display_name": "Jane"}, headers=headers)
    assert r.status_code == 200, r.text


async def test_duplicate_record_is_a_conflict_not_a_server_error(client, session):
    # A deleted account keeps its email, so registering it again hits the unique index.
    gone = await _user(session, deleted_at=datetime.now(timezone.utc), is_active=False)
    email = gone.email
    r = await client.post("/auth/register", json={"email": email, "username": f"n{uuid.uuid4().hex[:8]}",
                                                  "password": "Fresh-Passw0rd!x"})
    assert r.status_code == 409, r.text
    assert email not in r.text
