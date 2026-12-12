"""Sensitive admin actions need a fresh authenticator code (X-Step-Up-Token).

A step-up token is issued by POST /auth/step-up for a verified admin session,
lasts 5 minutes, is bound to that session, and is spent on first use.
"""
import time
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.helper import Totp
from app.helper.Security import TOKEN_TYPE_STEP_UP, Security
from app.models.UserModel import LoginAudit, User, UserRole
from tests.helpers import auth_headers, with_step_up

PASSWORD = "Correct-Horse1!"

# Every route that needs a step-up token (method, path with {id} placeholders).
STEP_UP_ROUTES = [
    ("PATCH", "/admin/users/{id}"),
    ("DELETE", "/admin/users/{id}"),
    ("GET", "/admin/users/{id}/export"),
    ("POST", "/admin/users/{id}/erase"),
    ("POST", "/admin/users/{id}/subscription/cancel"),
    ("DELETE", "/admin/portfolios/{id}"),
    ("PUT", "/admin/portfolios/{id}/holdings"),
    ("DELETE", "/admin/portfolios/{id}/users/{id}"),
    ("POST", "/admin/congress/drafts/{id}/publish"),
]


async def _user(session, role=UserRole.admin) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=f"{tag}@twintrades.dev", username=f"u{tag}",
                password_hash=Security.hash_password(PASSWORD), role=role)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


def _bearer(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def _enrolled(client, user) -> tuple[str, dict]:
    """A real enrollment over the API: the secret and a verified session's tokens."""
    login = (await client.post("/auth/login", json={"email": user.email, "password": PASSWORD})).json()
    secret = (await client.post("/auth/mfa/totp/setup", headers=_bearer(login))).json()["secret"]
    done = await client.post("/auth/mfa/totp/confirm", json={"code": Totp.code_for(secret)}, headers=_bearer(login))
    assert done.status_code == 200, done.text
    return secret, done.json()


def _next_code(secret: str, steps: int = 1) -> str:
    return Totp.code_for(secret, time.time() + steps * Totp.STEP_SECONDS)


@pytest.mark.parametrize("method,path", STEP_UP_ROUTES)
async def test_sensitive_routes_need_step_up(client, session, method, path):
    site_admin = await _user(session, UserRole.ultimate_admin)
    headers = await auth_headers(session, site_admin)       # verified 2FA session, no step-up
    kwargs = {"json": {}} if method in ("POST", "PUT", "PATCH") else {}
    resp = await client.request(method, path.replace("{id}", "1"), headers=headers, **kwargs)
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "STEP_UP_REQUIRED"


async def test_everyday_admin_actions_dont_need_step_up(client, session):
    admin = await _user(session)
    headers = await auth_headers(session, admin)
    created = await client.post("/admin/portfolios", json={"name": f"P {uuid.uuid4().hex[:6]}"}, headers=headers)
    assert created.status_code == 200, created.text
    toggled = await client.patch(f"/admin/portfolios/{created.json()['id']}/toggle", headers=headers)
    assert toggled.status_code == 200


class TestFlow:

    async def test_code_gives_a_single_use_token(self, client, session):
        admin = await _user(session)
        target = await _user(session, UserRole.user)
        secret, tokens = await _enrolled(client, admin)
        resp = await client.post("/auth/step-up", json={"code": _next_code(secret)}, headers=_bearer(tokens))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["expires_in"] == 300
        headers = {**_bearer(tokens), "X-Step-Up-Token": body["step_up_token"]}

        first = await client.patch(f"/admin/users/{target.id}", json={"display_name": "One"}, headers=headers)
        assert first.status_code == 200, first.text
        again = await client.patch(f"/admin/users/{target.id}", json={"display_name": "Two"}, headers=headers)
        assert again.status_code == 403 and again.json()["code"] == "STEP_UP_REQUIRED"

    async def test_token_is_spent_even_when_the_action_fails(self, client, session):
        admin = await _user(session)
        headers = with_step_up(await auth_headers(session, admin), admin)
        missing = await client.patch("/admin/users/999999999", json={"display_name": "x"}, headers=headers)
        assert missing.status_code == 404
        retry = await client.patch("/admin/users/999999999", json={"display_name": "x"}, headers=headers)
        assert retry.status_code == 403

    async def test_needs_a_verified_session(self, client, session):
        admin = await _user(session)
        secret, _ = await _enrolled(client, admin)
        password_only = (await client.post("/auth/login", json={"email": admin.email, "password": PASSWORD})).json()
        resp = await client.post("/auth/step-up", json={"code": _next_code(secret)}, headers=_bearer(password_only))
        assert resp.status_code == 403 and resp.json()["code"] == "MFA_REQUIRED"

    async def test_retyped_code_is_refused_without_counting_as_a_failure(self, client, session):
        admin = await _user(session)
        secret, tokens = await _enrolled(client, admin)
        code = _next_code(secret)
        assert (await client.post("/auth/step-up", json={"code": code}, headers=_bearer(tokens))).status_code == 200
        again = await client.post("/auth/step-up", json={"code": code}, headers=_bearer(tokens))
        assert again.status_code == 400 and again.json()["code"] == "CODE_ALREADY_USED"
        failures = (await session.execute(select(LoginAudit).where(
            LoginAudit.user_id == admin.id, LoginAudit.success.is_(False)))).all()
        assert failures == []

    async def test_wrong_code_counts_as_a_failure(self, client, session):
        admin = await _user(session)
        _, tokens = await _enrolled(client, admin)
        resp = await client.post("/auth/step-up", json={"code": "000000"}, headers=_bearer(tokens))
        assert resp.status_code == 400
        reasons = (await session.execute(select(LoginAudit.reason).where(
            LoginAudit.user_id == admin.id, LoginAudit.success.is_(False)))).scalars().all()
        assert reasons == ["bad_totp"]


class TestBinding:

    async def test_token_from_another_session_is_refused(self, client, session):
        admin = await _user(session)
        target = await _user(session, UserRole.user)
        other_session = with_step_up(await auth_headers(session, admin), admin)
        this_session = await auth_headers(session, admin)
        headers = {**this_session, "X-Step-Up-Token": other_session["X-Step-Up-Token"]}
        resp = await client.patch(f"/admin/users/{target.id}", json={"display_name": "x"}, headers=headers)
        assert resp.status_code == 403

    async def test_token_for_another_admin_is_refused(self, client, session):
        admin = await _user(session)
        other = await _user(session)
        target = await _user(session, UserRole.user)
        mine = await auth_headers(session, admin)
        theirs = with_step_up(await auth_headers(session, other), other)
        headers = {**mine, "X-Step-Up-Token": theirs["X-Step-Up-Token"]}
        resp = await client.patch(f"/admin/users/{target.id}", json={"display_name": "x"}, headers=headers)
        assert resp.status_code == 403

    async def test_expired_token_is_refused(self, client, session):
        admin = await _user(session)
        target = await _user(session, UserRole.user)
        headers = await auth_headers(session, admin)
        sid = Security.verify_jwt(headers["Authorization"][7:], "access")["sid"]
        expired = Security.sign_jwt({"sub": str(admin.id), "ver": admin.token_version or 0, "sid": sid},
                                    TOKEN_TYPE_STEP_UP, timedelta(seconds=-1))
        resp = await client.patch(f"/admin/users/{target.id}", json={"display_name": "x"},
                                  headers={**headers, "X-Step-Up-Token": expired})
        assert resp.status_code == 403

    async def test_access_token_is_not_a_step_up_token(self, client, session):
        admin = await _user(session)
        target = await _user(session, UserRole.user)
        headers = await auth_headers(session, admin)
        resp = await client.patch(f"/admin/users/{target.id}", json={"display_name": "x"},
                                  headers={**headers, "X-Step-Up-Token": headers["Authorization"][7:]})
        assert resp.status_code == 403
