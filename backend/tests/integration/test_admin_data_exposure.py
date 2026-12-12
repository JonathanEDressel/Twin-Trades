"""What admin endpoints send, and what every admin write leaves in the change log."""
import json
import typing
import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy import select

from app.Server import create_app
from app.helper.Security import Security
from app.models.AdminModel import ChangeLog
from app.models.PortfolioModel import Portfolio
from app.models.SubscriptionBillingEventModel import BillingEventType, SubscriptionBillingEvent
from app.models.SubscriptionModel import SubscriptionStore
from app.models.UserModel import User, UserRole
from app.services.DataKeyService import PHONE_NUMBER, DataKeyService
from tests.helpers import auth_headers, with_step_up

PASSWORD = "Correct-Horse1!"

# Field names that must never appear in any admin response schema.
FORBIDDEN_FIELDS = {
    "password", "password_hash", "access_token", "refresh_token", "access_token_enc", "refresh_token_enc",
    "direct_login_enc", "token_hash", "otp_hash", "totp_secret", "totp_secret_enc", "totp_pending_enc",
    "step_up_token", "dek_wrapped", "api_key", "secret", "google_purchase_token", "apns_device_token",
    "apple_transaction_id", "google_order_id", "apple_original_transaction_id", "store_account_token",
}


async def _user(session, role=UserRole.user, email=None) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=email or f"{tag}@twintrades.dev", username=f"u{tag}",
                password_hash=Security.hash_password(PASSWORD), role=role)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


def _models(annotation):
    """Every pydantic model reachable from a response annotation."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        for field in annotation.model_fields.values():
            yield from _models(field.annotation)
    for arg in typing.get_args(annotation):
        yield from _models(arg)


def test_no_admin_response_schema_has_a_sensitive_field():
    seen = {}
    for route in _admin_api_routes():
        for model in _models(route.response_model):
            for name in model.model_fields:
                seen.setdefault(model.__name__, set()).add(name)
                assert name not in FORBIDDEN_FIELDS, f"{route.path}: {model.__name__}.{name}"
    assert seen, "no admin response models found"


def _admin_api_routes():
    def walk(routes, prefix=""):
        for route in routes:
            if isinstance(route, APIRoute):
                if (prefix + route.path).startswith("/admin"):
                    yield route
            elif hasattr(route, "original_router"):
                ctx = getattr(route, "include_context", None)
                yield from walk(route.original_router.routes, prefix + (getattr(ctx, "prefix", "") or ""))
    return list(walk(create_app().routes))


class TestUserViews:

    async def test_list_masks_emails_and_search_still_works(self, client, session):
        admin = await _user(session, UserRole.admin)
        email = f"jane.{uuid.uuid4().hex[:8]}@example.com"
        target = await _user(session, email=email)
        resp = await client.get("/admin/users", params={"search": email}, headers=await auth_headers(session, admin))
        assert resp.status_code == 200
        row = next(u for u in resp.json()["users"] if u["id"] == target.id)
        assert row["email"] == "j***@e***.com"
        assert email not in resp.text

    async def test_detail_shows_full_email_and_phone(self, client, session):
        admin = await _user(session, UserRole.admin)
        target = await _user(session)
        target.phone_number = await DataKeyService(session).seal(target.id, PHONE_NUMBER, "+15551234567")
        await session.commit()
        resp = await client.get(f"/admin/users/{target.id}", headers=await auth_headers(session, admin))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["email"] == target.email and body["phone_number"] == "+15551234567"
        assert "password_hash" not in body

    async def test_detail_lists_followed_portfolios(self, client, session):
        from app.models.PortfolioModel import UserPortfolio
        admin = await _user(session, UserRole.admin)
        target = await _user(session)
        followed = Portfolio(name=f"F {uuid.uuid4().hex[:6]}", is_active=True)
        left = Portfolio(name=f"L {uuid.uuid4().hex[:6]}", is_active=True)
        session.add_all([followed, left])
        await session.flush()
        from datetime import datetime, timezone
        session.add_all([UserPortfolio(user_id=target.id, portfolio_id=followed.id),
                         UserPortfolio(user_id=target.id, portfolio_id=left.id, left_at=datetime.now(timezone.utc))])
        await session.commit()
        resp = await client.get(f"/admin/users/{target.id}", headers=await auth_headers(session, admin))
        assert [(p["portfolio_id"], p["copies"]) for p in resp.json()["portfolios"]] == [(followed.id, 1)]

    async def test_detail_is_admin_only(self, client, session):
        user = await _user(session)
        other = await _user(session)
        resp = await client.get(f"/admin/users/{other.id}", headers=await auth_headers(session, user))
        assert resp.status_code == 403

    async def test_billing_history_has_no_store_ids(self, client, session):
        admin = await _user(session, UserRole.admin)
        target = await _user(session)
        session.add(SubscriptionBillingEvent(
            user_id=target.id, event_type=list(BillingEventType)[0], amount=Decimal("8.99"), currency="USD",
            store=SubscriptionStore.google, google_order_id="GPA.1234-5678-9012-34567",
        ))
        await session.commit()
        resp = await client.get(f"/admin/users/{target.id}/billing-history", headers=await auth_headers(session, admin))
        assert resp.status_code == 200
        event = resp.json()["events"][0]
        assert event["store"] == "google"
        assert "GPA." not in resp.text and "google_order_id" not in event and "apple_transaction_id" not in event


class TestChangeLog:

    async def _entries(self, session, actor, action):
        return (await session.execute(select(ChangeLog).where(
            ChangeLog.actor_id == actor.id, ChangeLog.action == action))).scalars().all()

    @pytest.mark.parametrize("path,job,entity", [
        ("/admin/congress/fetch", "app.jobs.CongressFetch.fetch_congress", "congress"),
        ("/admin/sec13f/fetch", "app.jobs.Sec13fFetch.fetch_13f", "sec13f"),
    ])
    async def test_fetch_is_logged(self, client, session, path, job, entity):
        admin = await _user(session, UserRole.admin)
        with patch(job, new_callable=AsyncMock):
            resp = await client.post(path, headers=await auth_headers(session, admin))
        assert resp.status_code == 202
        entries = await self._entries(session, admin, "fetch")
        assert [e.entity_type for e in entries] == [entity]

    async def test_draft_discard_and_publish_are_logged(self, client, session):
        from tests.integration.test_congress_trackers import _member_with_trades, _trade
        admin = await _user(session, UserRole.admin)
        headers = await auth_headers(session, admin)
        drafts = []
        for _ in range(2):
            member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT")])
            r = await client.post("/admin/congress/trackers", headers=headers,
                                  json={"source_type": "member", "source_key": str(member_id)})
            assert r.status_code == 201, r.text
            drafts.append(r.json()["draft_id"])
        assert (await client.post(f"/admin/congress/drafts/{drafts[0]}/discard", headers=headers)).status_code == 200
        r = await client.post(f"/admin/congress/drafts/{drafts[1]}/publish", headers=with_step_up(headers, admin))
        assert r.status_code == 200, r.text
        assert [e.entity_id for e in await self._entries(session, admin, "discard")] == [drafts[0]]
        published = await self._entries(session, admin, "publish")
        assert [e.entity_id for e in published] == [drafts[1]]
        assert published[0].detail == f"portfolio_id={r.json()['portfolio_id']}"

    async def test_audit_write_failure_blocks_the_action(self, session):
        # Fails closed: the change-log error propagates before the service commits, so
        # the request's transaction is never committed. (Checked at the service: in
        # tests every session shares one SQLite connection, so the 500 handler's own
        # error-log commit would commit it; in production that handler uses a fresh
        # session and the request's session is closed without committing.)
        from app.services.AdminService import AdminService
        admin = await _user(session, UserRole.admin)
        portfolio = Portfolio(name=f"P {uuid.uuid4().hex[:6]}", is_active=False)
        session.add(portfolio)
        await session.commit()
        commit = AsyncMock(wraps=session.commit)
        boom = AsyncMock(side_effect=RuntimeError("db down"))
        with patch("app.controllers.AdminDbContext.AdminDbContext.insert_change_log", boom),                 patch.object(session, "commit", commit):
            with pytest.raises(RuntimeError):
                await AdminService(session).toggle_portfolio_active(admin.id, portfolio.id)
        commit.assert_not_called()
        await session.rollback()
        await session.refresh(portfolio)
        assert portfolio.is_active is False

    async def test_detail_never_holds_secrets(self, client, session):
        site_admin = await _user(session, UserRole.ultimate_admin)
        target = await _user(session)
        headers = await auth_headers(session, site_admin)
        new_password = "Brand-New-Pass1!"
        new_email = f"new-{uuid.uuid4().hex[:8]}@example.com"
        resp = await client.patch(f"/admin/users/{target.id}", json={"password": new_password, "email": new_email},
                                  headers=with_step_up(headers, site_admin))
        assert resp.status_code == 200
        text = json.dumps([e.detail for e in await self._entries(session, site_admin, "update")])
        assert new_password not in text and new_email not in text
