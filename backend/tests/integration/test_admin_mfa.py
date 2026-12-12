"""Two-factor authentication (authenticator app) for admin roles.

Admin tools answer only to a session that proved a code; signing in with a
password alone stays an ordinary session (the mobile app is unchanged).
"""
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.helper import Totp
from app.helper.Security import Security
from app.models.UserModel import LoginAudit, MfaRecoveryCode, RefreshToken, User, UserRole
from tests.helpers import auth_headers

PASSWORD = "Correct-Horse1!"
ADMIN_PAGE = "/admin/system"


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


async def _login(client, user) -> dict:
    resp = await client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _enroll(client, user) -> tuple[str, dict]:
    """Sign in and set up an authenticator. Returns the secret and the verified tokens."""
    tokens = await _login(client, user)
    setup = await client.post("/auth/mfa/totp/setup", headers=_bearer(tokens))
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    assert setup.json()["otpauth_uri"].startswith("otpauth://totp/")
    done = await client.post("/auth/mfa/totp/confirm", json={"code": Totp.code_for(secret)}, headers=_bearer(tokens))
    assert done.status_code == 200, done.text
    return secret, done.json()


class TestGate:

    async def test_admin_without_2fa_must_enroll(self, client, session):
        admin = await _user(session)
        resp = await client.get(ADMIN_PAGE, headers=await auth_headers(session, admin, mfa=False))
        assert resp.status_code == 403
        assert resp.json()["code"] == "MFA_ENROLL_REQUIRED"

    async def test_enrolled_admin_with_password_only_session_must_verify(self, client, session):
        admin = await _user(session)
        await _enroll(client, admin)
        tokens = await _login(client, admin)
        resp = await client.get(ADMIN_PAGE, headers=_bearer(tokens))
        assert resp.status_code == 403
        assert resp.json()["code"] == "MFA_REQUIRED"

    async def test_plain_user_gets_role_error_not_2fa_hint(self, client, session):
        user = await _user(session, UserRole.user)
        resp = await client.get(ADMIN_PAGE, headers=await auth_headers(session, user))
        assert resp.status_code == 403
        assert resp.json().get("code") is None

    async def test_verification_expires_after_12_hours(self, client, session):
        admin = await _user(session)
        _, tokens = await _enroll(client, admin)
        assert (await client.get(ADMIN_PAGE, headers=_bearer(tokens))).status_code == 200
        await session.execute(update(RefreshToken).where(RefreshToken.user_id == admin.id).values(
            mfa_verified_at=datetime.now(timezone.utc) - timedelta(hours=13)))
        await session.commit()
        resp = await client.get(ADMIN_PAGE, headers=_bearer(tokens))
        assert resp.status_code == 403 and resp.json()["code"] == "MFA_REQUIRED"


class TestEnrollment:

    async def test_enroll_gives_recovery_codes_and_a_new_verified_session(self, client, session):
        admin = await _user(session)
        first = await _login(client, admin)
        setup = await client.post("/auth/mfa/totp/setup", headers=_bearer(first))
        secret = setup.json()["secret"]
        done = await client.post("/auth/mfa/totp/confirm", json={"code": Totp.code_for(secret)},
                                 headers=_bearer(first))
        body = done.json()
        assert len(body["recovery_codes"]) == 10 and len(set(body["recovery_codes"])) == 10
        # The password-only session is gone; the new one reaches admin tools.
        assert (await client.get("/users/me", headers=_bearer(first))).status_code == 401
        assert (await client.get(ADMIN_PAGE, headers=_bearer(body))).status_code == 200

    async def test_secret_is_sealed_and_codes_hashed(self, session, client):
        admin = await _user(session)
        secret, tokens = await _enroll(client, admin)
        await session.refresh(admin)
        assert admin.totp_secret_enc and secret not in admin.totp_secret_enc
        assert admin.totp_pending_enc is None and admin.totp_enabled_at is not None
        stored = (await session.execute(select(MfaRecoveryCode.code_hash).where(
            MfaRecoveryCode.user_id == admin.id))).scalars().all()
        assert len(stored) == 10 and all(len(h) == 64 for h in stored)
        assert not set(stored) & set(tokens["recovery_codes"])

    async def test_wrong_first_code_does_not_enable(self, client, session):
        admin = await _user(session)
        tokens = await _login(client, admin)
        await client.post("/auth/mfa/totp/setup", headers=_bearer(tokens))
        resp = await client.post("/auth/mfa/totp/confirm", json={"code": "000000"}, headers=_bearer(tokens))
        assert resp.status_code == 400
        await session.refresh(admin)
        assert admin.totp_enabled_at is None

    async def test_cannot_set_up_twice(self, client, session):
        admin = await _user(session)
        _, tokens = await _enroll(client, admin)
        resp = await client.post("/auth/mfa/totp/setup", headers=_bearer(tokens))
        assert resp.status_code == 409

    async def test_plain_users_dont_use_2fa(self, client, session):
        user = await _user(session, UserRole.user)
        headers = await auth_headers(session, user)
        assert (await client.post("/auth/mfa/totp/setup", headers=headers)).status_code == 403
        status = (await client.get("/auth/mfa/status", headers=headers)).json()
        assert status["required"] is False and status["enrolled"] is False

    async def test_status_reports_progress(self, client, session):
        admin = await _user(session)
        tokens = await _login(client, admin)
        before = (await client.get("/auth/mfa/status", headers=_bearer(tokens))).json()
        assert before == {"required": True, "enrolled": False, "verified": False, "recovery_codes_left": 0}
        _, verified = await _enroll(client, admin)
        after = (await client.get("/auth/mfa/status", headers=_bearer(verified))).json()
        assert after == {"required": True, "enrolled": True, "verified": True, "recovery_codes_left": 10}


class TestVerify:

    async def test_code_verifies_a_new_sign_in(self, client, session):
        admin = await _user(session)
        secret, _ = await _enroll(client, admin)
        tokens = await _login(client, admin)
        later = time.time() + Totp.STEP_SECONDS   # the enrollment code's step is used up
        resp = await client.post("/auth/mfa/verify", json={"code": Totp.code_for(secret, later)},
                                 headers=_bearer(tokens))
        assert resp.status_code == 200, resp.text
        assert (await client.get(ADMIN_PAGE, headers=_bearer(resp.json()))).status_code == 200
        # The pre-2FA session was replaced, not upgraded.
        assert (await client.get("/users/me", headers=_bearer(tokens))).status_code == 401

    async def test_a_code_works_only_once(self, client, session):
        admin = await _user(session)
        tokens = await _login(client, admin)
        secret = (await client.post("/auth/mfa/totp/setup", headers=_bearer(tokens))).json()["secret"]
        code = Totp.code_for(secret)
        done = await client.post("/auth/mfa/totp/confirm", json={"code": code}, headers=_bearer(tokens))
        assert done.status_code == 200
        # The same code again, on a new sign-in: refused even though it's still in its window.
        again = await _login(client, admin)
        resp = await client.post("/auth/mfa/verify", json={"code": code}, headers=_bearer(again))
        assert resp.status_code == 400

    async def test_recovery_code_works_once(self, client, session):
        admin = await _user(session)
        _, enrolled = await _enroll(client, admin)
        recovery = enrolled["recovery_codes"][0]
        first = await _login(client, admin)
        ok = await client.post("/auth/mfa/verify", json={"recovery_code": recovery.lower()}, headers=_bearer(first))
        assert ok.status_code == 200
        second = await _login(client, admin)
        again = await client.post("/auth/mfa/verify", json={"recovery_code": recovery}, headers=_bearer(second))
        assert again.status_code == 400
        status = (await client.get("/auth/mfa/status", headers=_bearer(ok.json()))).json()
        assert status["recovery_codes_left"] == 9

    async def test_refresh_keeps_verification(self, client, session):
        admin = await _user(session)
        _, tokens = await _enroll(client, admin)
        refreshed = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert refreshed.status_code == 200
        assert (await client.get(ADMIN_PAGE, headers=_bearer(refreshed.json()))).status_code == 200

    async def test_wrong_codes_count_and_lock_the_admin_out(self, client, session):
        admin = await _user(session)
        await _enroll(client, admin)
        tokens = await _login(client, admin)
        for _ in range(5):
            resp = await client.post("/auth/mfa/verify", json={"code": "000000"}, headers=_bearer(tokens))
            assert resp.status_code == 400
        reasons = (await session.execute(select(LoginAudit.reason).where(
            LoginAudit.user_id == admin.id, LoginAudit.success.is_(False)))).scalars().all()
        assert reasons.count("bad_totp") == 5
        # Five failures lock an admin account: even the right password is refused.
        resp = await client.post("/auth/login", json={"email": admin.email, "password": PASSWORD})
        assert resp.status_code == 401


class TestLockoutThresholds:

    async def _fail(self, session, user, n):
        for _ in range(n):
            session.add(LoginAudit(user_id=user.id, ip_address="203.0.113.9", user_agent="t",
                                   success=False, reason="bad_password"))
        await session.commit()

    async def test_admin_locks_after_five(self, client, session):
        admin = await _user(session)
        await self._fail(session, admin, 5)
        resp = await client.post("/auth/login", json={"email": admin.email, "password": PASSWORD})
        assert resp.status_code == 401

    async def test_user_still_allowed_ten(self, client, session):
        user = await _user(session, UserRole.user)
        await self._fail(session, user, 5)
        resp = await client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
        assert resp.status_code == 200


class TestReset:

    async def test_site_admin_resets_an_admins_2fa(self, client, session):
        site_admin = await _user(session, UserRole.ultimate_admin)
        admin = await _user(session)
        _, admin_tokens = await _enroll(client, admin)
        resp = await client.patch(f"/admin/users/{admin.id}", json={"reset_mfa": True},
                                  headers=await auth_headers(session, site_admin, step_up=True))
        assert resp.status_code == 200, resp.text
        await session.refresh(admin)
        assert admin.totp_enabled_at is None and admin.totp_secret_enc is None
        left = (await session.execute(select(MfaRecoveryCode).where(MfaRecoveryCode.user_id == admin.id))).all()
        assert left == []
        # Their sessions ended.
        assert (await client.get("/users/me", headers=_bearer(admin_tokens))).status_code == 401

    async def test_admin_cannot_reset_2fa(self, client, session):
        actor = await _user(session)
        target = await _user(session)
        resp = await client.patch(f"/admin/users/{target.id}", json={"reset_mfa": True},
                                  headers=await auth_headers(session, actor, step_up=True))
        assert resp.status_code == 403

    async def test_nobody_resets_their_own_2fa(self, client, session):
        site_admin = await _user(session, UserRole.ultimate_admin)
        resp = await client.patch(f"/admin/users/{site_admin.id}", json={"reset_mfa": True},
                                  headers=await auth_headers(session, site_admin, step_up=True))
        assert resp.status_code == 403

    async def test_export_leaves_out_2fa_secrets(self, client, session):
        site_admin = await _user(session, UserRole.ultimate_admin)
        admin = await _user(session)
        await _enroll(client, admin)
        resp = await client.get(f"/admin/users/{admin.id}/export",
                                headers=await auth_headers(session, site_admin, step_up=True))
        assert resp.status_code == 200
        profile = resp.json()["profile"]
        assert not {"totp_secret_enc", "totp_pending_enc", "totp_last_step"} & profile.keys()
