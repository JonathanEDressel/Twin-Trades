"""Security behaviour of authentication and sessions (Phase 1.1)."""
import re
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import jwt
from sqlalchemy import select
import pytest

from app.controllers.AuthDbContext import AuthDbContext
from app.helper.Config import settings
from app.middleware.RateLimiters import limiter
from app.helper.Security import Security, JWT_AUDIENCE, JWT_ISSUER
from app.models.UserModel import LoginAudit, User, UserRole
from tests.helpers import auth_headers, start_session, with_step_up

PASSWORD = "Correct-Horse1!"
NEW_PASSWORD = "Battery-Staple2@"


async def _user(session, **kw) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(
        email=f"{tag}@twintrades.dev",
        username=f"u{tag}",
        password_hash=Security.hash_password(PASSWORD),
        **kw,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _login(client, user, password=PASSWORD):
    return await client.post("/auth/login", json={"email": user.email, "password": password})


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _code_from(mock: AsyncMock) -> str:
    html = mock.call_args.args[2]
    return re.search(r"<strong>(\d{6})</strong>", html).group(1)


class TestAccessTokens:

    async def test_login_token_works(self, client, session):
        user = await _user(session)
        resp = await _login(client, user)
        assert resp.status_code == 200
        me = await client.get("/users/me", headers=_bearer(resp.json()["access_token"]))
        assert me.status_code == 200

    async def test_deactivated_user_token_rejected(self, client, session):
        user = await _user(session)
        headers = await auth_headers(session, user)
        user.is_active = False
        await session.commit()
        assert (await client.get("/users/me", headers=headers)).status_code == 401

    async def test_token_version_bump_revokes_access_token(self, client, session):
        user = await _user(session)
        headers = await auth_headers(session, user)
        user.token_version = (user.token_version or 0) + 1
        await session.commit()
        assert (await client.get("/users/me", headers=headers)).status_code == 401

    async def test_logout_kills_access_token_immediately(self, client, session):
        user = await _user(session)
        tokens = (await _login(client, user)).json()
        headers = _bearer(tokens["access_token"])
        assert (await client.post("/auth/logout", json={}, headers=headers)).status_code == 200
        assert (await client.get("/users/me", headers=headers)).status_code == 401
        refreshed = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert refreshed.status_code == 401

    async def test_logout_only_ends_this_session(self, client, session):
        user = await _user(session)
        phone = (await _login(client, user)).json()
        laptop = (await _login(client, user)).json()
        await client.post("/auth/logout", json={}, headers=_bearer(phone["access_token"]))
        assert (await client.get("/users/me", headers=_bearer(laptop["access_token"]))).status_code == 200

    async def test_logout_all_ends_every_session(self, client, session):
        user = await _user(session)
        phone = (await _login(client, user)).json()
        laptop = (await _login(client, user)).json()
        await client.post("/auth/logout-all", headers=_bearer(phone["access_token"]))
        assert (await client.get("/users/me", headers=_bearer(laptop["access_token"]))).status_code == 401

    @pytest.mark.parametrize("change", ["alg_none", "wrong_aud", "wrong_iss", "wrong_secret"])
    async def test_forged_tokens_rejected(self, client, session, change):
        user = await _user(session)
        sid = await start_session(session, user)
        now = datetime.now(timezone.utc)
        claims = {
            "sub": str(user.id), "role": "user", "ver": 0, "sid": sid, "typ": "access",
            "iss": JWT_ISSUER, "aud": JWT_AUDIENCE, "iat": now, "exp": now + timedelta(minutes=5),
            "jti": uuid.uuid4().hex,
        }
        secret, alg = settings.JWT_SECRET, "HS256"
        if change == "alg_none":
            token = jwt.encode(claims, None, algorithm="none")
        else:
            if change == "wrong_aud":
                claims["aud"] = "someone-else"
            if change == "wrong_iss":
                claims["iss"] = "someone-else"
            if change == "wrong_secret":
                secret = "x" * 64
            token = jwt.encode(claims, secret, algorithm=alg)
        assert (await client.get("/users/me", headers=_bearer(token))).status_code == 401


class TestRefresh:

    async def test_refresh_keeps_forced_password_change_scope(self, client, session):
        user = await _user(session, must_change_password=True)
        tokens = (await _login(client, user)).json()
        refreshed = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert refreshed.status_code == 200
        me = await client.get("/users/me", headers=_bearer(refreshed.json()["access_token"]))
        assert me.status_code == 403

    async def test_refresh_rejected_for_deactivated_user(self, client, session):
        user = await _user(session)
        tokens = (await _login(client, user)).json()
        user.is_active = False
        await session.commit()
        resp = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert resp.status_code == 401

    async def test_reusing_rotated_token_revokes_whole_session(self, client, session):
        user = await _user(session)
        first = (await _login(client, user)).json()
        second = (await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})).json()

        # The old (already rotated) refresh token is presented again: theft signal.
        replay = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
        assert replay.status_code == 401

        # The legitimate newer tokens in that session are now dead too.
        assert (await client.post("/auth/refresh", json={"refresh_token": second["refresh_token"]})).status_code == 401
        assert (await client.get("/users/me", headers=_bearer(second["access_token"]))).status_code == 401


class TestLogin:

    async def test_unknown_email_gets_same_error(self, client, session):
        user = await _user(session)
        wrong_pw = await _login(client, user, password="Nope-nope1!")
        unknown = await client.post("/auth/login", json={"email": "nobody@twintrades.dev", "password": PASSWORD})
        assert wrong_pw.status_code == unknown.status_code == 401
        assert wrong_pw.json() == unknown.json()

    async def test_account_locks_after_repeated_failures(self, client, session):
        user = await _user(session)
        auth_db = AuthDbContext(session)
        for _ in range(10):
            await auth_db.insert_login_audit(user.id, "127.0.0.1", "test", False)
        await session.commit()
        # Even the correct password is refused from the address that failed.
        assert (await _login(client, user)).status_code == 401

    async def test_failures_from_other_ips_dont_lock_out_the_owner(self, client, session):
        """Someone who knows the email can't keep the owner out by failing from other addresses."""
        admin = await _user(session, role=UserRole.admin)
        auth_db = AuthDbContext(session)
        for i in range(60):
            await auth_db.insert_login_audit(admin.id, f"203.0.113.{i % 50}", "test", False, "bad_password")
        await session.commit()
        assert (await _login(client, admin)).status_code == 200

    async def test_many_failures_slow_every_attempt_down(self, client, session, monkeypatch):
        from app.services import AuthService as auth_module
        monkeypatch.setattr(auth_module, "THROTTLE_STEP_SECONDS", 0.25)
        monkeypatch.setattr(auth_module, "THROTTLE_MAX_SECONDS", 3.0)
        user = await _user(session)
        auth_db = AuthDbContext(session)
        for i in range(30):
            await auth_db.insert_login_audit(user.id, f"198.51.100.{i}", "test", False, "bad_password")
        await session.commit()
        with patch("app.services.AuthService.asyncio.sleep", new_callable=AsyncMock) as sleep:
            assert (await _login(client, user)).status_code == 200
        sleep.assert_awaited_once_with(3.0)        # 21 over the limit: capped


class TestPasswordReset:

    async def test_code_burned_after_five_wrong_guesses(self, client, session):
        user = await _user(session)
        with patch("app.services.AuthService.send_email", new_callable=AsyncMock) as mail:
            await client.post("/auth/forgot-password", json={"email": user.email})
            code = _code_from(mail)

        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            await client.post("/auth/reset-password", json={"email": user.email, "token": wrong, "new_password": NEW_PASSWORD})
        # Clear the per-IP limit so this checks the code itself, not the limiter.
        limiter.reset()
        resp = await client.post(
            "/auth/reset-password", json={"email": user.email, "token": code, "new_password": NEW_PASSWORD},
        )
        assert resp.status_code == 400
        assert (await _login(client, user, password=NEW_PASSWORD)).status_code == 401

    async def test_reset_revokes_existing_sessions(self, client, session):
        user = await _user(session)
        old = (await _login(client, user)).json()
        with patch("app.services.AuthService.send_email", new_callable=AsyncMock) as mail:
            await client.post("/auth/forgot-password", json={"email": user.email})
            code = _code_from(mail)
        resp = await client.post("/auth/reset-password", json={"email": user.email, "token": code, "new_password": NEW_PASSWORD})
        assert resp.status_code == 200
        assert (await client.get("/users/me", headers=_bearer(old["access_token"]))).status_code == 401
        assert (await _login(client, user, password=NEW_PASSWORD)).status_code == 200

    async def test_forgot_password_is_rate_limited(self, client, session):
        with patch("app.services.AuthService.send_email", new_callable=AsyncMock):
            codes = [
                (await client.post("/auth/forgot-password", json={"email": "nobody@twintrades.dev"})).status_code
                for _ in range(6)
            ]
        assert codes[:5] == [200] * 5
        assert codes[5] == 429

    async def test_weak_new_password_rejected(self, client, session):
        resp = await client.post(
            "/auth/reset-password", json={"email": "a@twintrades.dev", "token": "123456", "new_password": "password"},
        )
        assert resp.status_code == 422


class TestChangePassword:

    async def test_change_password_revokes_other_sessions(self, client, session):
        user = await _user(session)
        other = (await _login(client, user)).json()
        current = (await _login(client, user)).json()
        resp = await client.post(
            "/auth/change-password",
            json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
            headers=_bearer(current["access_token"]),
        )
        assert resp.status_code == 200
        assert (await client.get("/users/me", headers=_bearer(other["access_token"]))).status_code == 401
        assert (await client.get("/users/me", headers=_bearer(resp.json()["access_token"]))).status_code == 200


class TestStepUp:
    """No action asks for the password again. The phone app's sensitive actions need
    only the session; sensitive admin actions need a fresh authenticator code
    (X-Step-Up-Token, see test_admin_step_up.py)."""

    async def test_step_up_does_not_take_a_password(self, client, session):
        admin = await _user(session, role=UserRole.admin)
        headers = await auth_headers(session, admin)
        resp = await client.post("/auth/step-up", json={"password": PASSWORD}, headers=headers)
        assert resp.status_code == 422

    async def test_plain_users_have_no_step_up(self, client, session):
        user = await _user(session)
        headers = await auth_headers(session, user)
        resp = await client.post("/auth/step-up", json={"code": "123456"}, headers=headers)
        assert resp.status_code == 403

    async def test_delete_account_needs_the_password(self, client, session):
        """A stolen access token alone can't close the account."""
        user = await _user(session)
        headers = await auth_headers(session, user)
        assert (await client.delete("/users/me", headers=headers)).status_code == 422
        wrong = await client.request("DELETE", "/users/me", json={"current_password": "Wrong-pass1!"}, headers=headers)
        assert wrong.status_code == 400
        await session.refresh(user)
        assert user.deleted_at is None and user.is_active
        reasons = (await session.execute(select(LoginAudit.reason).where(LoginAudit.user_id == user.id))).scalars().all()
        assert reasons == ["bad_password_delete"]          # counts toward the lockout
        ok = await client.request("DELETE", "/users/me", json={"current_password": PASSWORD}, headers=headers)
        assert ok.status_code == 200
        await session.refresh(user)
        assert user.deleted_at is not None

    async def test_admin_delete_needs_a_step_up(self, client, session):
        admin = await _user(session, role=UserRole.ultimate_admin)
        target = await _user(session)
        headers = await auth_headers(session, admin)
        resp = await client.delete(f"/admin/users/{target.id}", headers=headers)
        assert resp.status_code == 403 and resp.json()["code"] == "STEP_UP_REQUIRED"
        resp = await client.delete(f"/admin/users/{target.id}", headers=with_step_up(headers, admin))
        assert resp.status_code == 200, resp.text


class TestOAuthState:

    async def _issue(self, session, user, slug="alpaca") -> str:
        state = Security.new_opaque_token()
        await AuthDbContext(session).insert_oauth_state(
            user.id, slug, Security.hash_opaque_token(state), datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        await session.commit()
        return state

    async def test_state_is_single_use(self, session):
        user = await _user(session)
        state = await self._issue(session, user)
        db = AuthDbContext(session)
        assert await db.consume_oauth_state(user.id, "alpaca", Security.hash_opaque_token(state)) is True
        assert await db.consume_oauth_state(user.id, "alpaca", Security.hash_opaque_token(state)) is False

    async def test_state_bound_to_user_and_brokerage(self, session):
        user = await _user(session)
        other = await _user(session)
        state = await self._issue(session, user)
        db = AuthDbContext(session)
        assert await db.consume_oauth_state(other.id, "alpaca", Security.hash_opaque_token(state)) is False
        assert await db.consume_oauth_state(user.id, "schwab", Security.hash_opaque_token(state)) is False

    async def test_state_is_not_a_login_token(self, client, session):
        user = await _user(session)
        state = await self._issue(session, user)
        assert (await client.get("/users/me", headers=_bearer(state))).status_code == 401


async def test_signing_in_upgrades_a_legacy_bcrypt_hash(client, session):
    import bcrypt
    user = await _user(session)
    user.password_hash = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()
    await session.commit()

    assert (await _login(client, user, "Wrong-Horse1!")).status_code == 401
    await session.refresh(user)
    assert user.password_hash.startswith("$2")          # a failed attempt changes nothing

    assert (await _login(client, user)).status_code == 200
    await session.refresh(user)
    assert user.password_hash.startswith(("$argon2id$", "p1$$argon2id$"))
    assert (await _login(client, user)).status_code == 200
