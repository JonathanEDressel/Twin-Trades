"""Privacy requests (admin export and erasure) and the app-store reviewer account."""
import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.helper.Security import Security
from app.models.BrokerageModel import BrokerageConnection
from app.models.UserModel import LoginAudit, RefreshToken, User, UserRole
from app.services.DataKeyService import PHONE_NUMBER, DataKeyService
from scripts import seed_review_account as review
from tests.helpers import auth_headers, with_step_up
from tests.integration.test_trade_safety import _connection, _user


async def _site_admin(session):
    return await _user(session, role=UserRole.ultimate_admin)


async def _fresh(session, model, id_):
    return (await session.execute(select(model).where(model.id == id_)
                                  .execution_options(populate_existing=True))).scalar_one()


async def _person(session):
    user = await _user(session, display_name="Pat Doe")
    user.phone_number = await DataKeyService(session).seal(user.id, PHONE_NUMBER, "+15551234567")
    conn = await _connection(session, user)
    conn.direct_login_enc, conn.access_token_enc, conn.nickname = "v1:secret", "v1:tok", "Roth IRA"
    session.add(LoginAudit(user_id=user.id, ip_address="203.0.113.9", user_agent="Phone", success=True))
    await session.commit()
    return user, conn


async def test_export_gives_the_users_data_without_secrets(client, session):
    user, conn = await _person(session)
    admin = await _site_admin(session)
    resp = await client.get(f"/admin/users/{user.id}/export", headers=await auth_headers(session, admin, step_up=True))
    assert resp.status_code == 200
    data = resp.json()
    assert data["profile"]["email"] == user.email and data["profile"]["phone_number"] == "+15551234567"
    assert data["brokerage_accounts"][0]["nickname"] == "Roth IRA"
    assert data["sign_ins"][0]["ip_address"] == "203.0.113.9"
    text = json.dumps(data)
    for secret in ("password_hash", "dek_wrapped", "direct_login_enc", "access_token_enc", "v1:secret"):
        assert secret not in text


async def test_only_a_site_admin_can_export_or_erase(client, session):
    user, _ = await _person(session)
    admin = await _user(session, role=UserRole.admin)
    headers = await auth_headers(session, admin)
    assert (await client.get(f"/admin/users/{user.id}/export", headers=headers)).status_code == 403
    assert (await client.post(f"/admin/users/{user.id}/erase", headers=headers)).status_code == 403


async def test_erase_needs_a_deleted_account(client, session):
    user, _ = await _person(session)
    admin = await _site_admin(session)
    resp = await client.post(f"/admin/users/{user.id}/erase", headers=await auth_headers(session, admin, step_up=True))
    assert resp.status_code == 400
    assert (await _fresh(session, User, user.id)).email == user.email


async def test_erase_removes_identity_and_secrets_and_keeps_records(client, session):
    user, conn = await _person(session)
    email = user.email
    admin = await _site_admin(session)
    headers = await auth_headers(session, admin)
    session.add(RefreshToken(user_id=user.id, token_hash="h" * 64, family_id="f",
                             expires_at=datetime.now(timezone.utc)))
    user.deleted_at, user.is_active = datetime.now(timezone.utc), False
    await session.commit()

    assert (await client.post(f"/admin/users/{user.id}/erase", headers=with_step_up(headers, admin))).status_code == 200
    gone = await _fresh(session, User, user.id)
    assert gone.email == f"erased-{user.id}@erased.invalid" and gone.username == f"erased#{user.id}"
    assert gone.display_name is None and gone.phone_number is None and gone.dek_wrapped is None
    assert not Security.verify_password("x", gone.password_hash)
    c = await _fresh(session, BrokerageConnection, conn.id)
    assert c.direct_login_enc is None and c.access_token_enc is None and c.nickname is None
    assert c.revoked_at is not None
    audit = (await session.execute(select(LoginAudit).where(LoginAudit.user_id == user.id))).scalar_one()
    assert audit.ip_address is None and audit.user_agent is None
    assert (await session.execute(select(RefreshToken).where(RefreshToken.user_id == user.id))).first() is None
    # The old email can sign up again; erasing twice changes nothing.
    assert (await session.execute(select(User).where(User.email == email))).first() is None
    assert (await client.post(f"/admin/users/{user.id}/erase", headers=with_step_up(headers, admin))).status_code == 200


# ── Reviewer account ────────────────────────────────────────────────────────

async def test_review_account_can_sign_in_and_trade_simulated_only(client, session):
    user, password = await review.create(session, "Reviewer@Example.com", "appreview")
    assert user.email == "reviewer@example.com"
    assert user.sim_trading_enabled and user.subscription_exempt and not user.live_trading_enabled
    assert user.role == UserRole.user and not user.must_change_password
    resp = await client.post("/auth/login", json={"email": "reviewer@example.com", "password": password})
    assert resp.status_code == 200, resp.text
    with pytest.raises(ValueError):
        await review.create(session, "reviewer@example.com", "other")


async def test_review_account_reset_and_remove_refuse_other_accounts(session):
    someone = await _user(session, subscription_exempt=False)
    with pytest.raises(ValueError):
        await review.reset_password(session, someone.email)
    with pytest.raises(ValueError):
        await review.remove(session, someone.email)

    user, old = await review.create(session, "rev2@example.com", "appreview2")
    _, new = await review.reset_password(session, "rev2@example.com")
    fresh = await _fresh(session, User, user.id)
    assert new != old and Security.verify_password(new, fresh.password_hash)
    await review.remove(session, "rev2@example.com")
    assert (await _fresh(session, User, user.id)).deleted_at is not None


async def test_deleted_accounts_are_listed_only_for_site_admins_on_request(client, session):
    gone = await _user(session, deleted_at=datetime.now(timezone.utc), is_active=False)
    site = await auth_headers(session, await _site_admin(session))
    listed = (await client.get("/admin/users?deleted=true&page_size=100", headers=site)).json()["users"]
    assert gone.id in [u["id"] for u in listed] and all(u["deleted_at"] for u in listed)
    normal = (await client.get("/admin/users?page_size=100", headers=site)).json()["users"]
    assert gone.id not in [u["id"] for u in normal]
    admin = await auth_headers(session, await _user(session, role=UserRole.admin))
    assert (await client.get("/admin/users?deleted=true", headers=admin)).status_code == 403
