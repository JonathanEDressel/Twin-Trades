"""Shared helpers for creating real sessions in tests.

Access tokens are only accepted while they match a live session row and the
user's token_version, so tests must go through these rather than signing JWTs.

Admin roles need two-factor authentication before any /admin route answers. By
default these helpers give an admin an enrolled authenticator and a verified
session, so tests about other rules aren't about 2FA. Pass mfa=False to get a
password-only session (tests/integration/test_admin_mfa.py does).

Sensitive admin routes also need a single-use X-Step-Up-Token: pass step_up=True,
or add a fresh one to existing headers with with_step_up(headers, user).
"""
import uuid
from datetime import datetime, timedelta, timezone

from app.helper.Security import Security
from app.models.UserModel import RefreshToken

_ADMIN_ROLES = {"admin", "ultimate_admin"}


async def start_session(session, user, mfa: bool | None = None) -> str:
    """Create a live refresh-token family for the user; returns its session id."""
    now = datetime.now(timezone.utc)
    if mfa is None:
        mfa = user.role.value in _ADMIN_ROLES
    if mfa and user.totp_enabled_at is None:
        user.totp_enabled_at = now   # enrolled (no secret: only MfaService tests need one)
    family_id = uuid.uuid4().hex
    session.add(RefreshToken(
        user_id=user.id,
        token_hash=Security.hash_refresh_token(Security.new_opaque_token()),
        expires_at=now + timedelta(days=1),
        family_id=family_id,
        mfa_verified_at=now if mfa else None,
    ))
    await session.flush()
    return family_id


async def make_token(session, user, mfa: bool | None = None) -> str:
    return Security.create_access_token(user, await start_session(session, user, mfa))


async def auth_headers(session, user, mfa: bool | None = None, step_up: bool = False) -> dict:
    sid = await start_session(session, user, mfa)
    headers = {"Authorization": f"Bearer {Security.create_access_token(user, sid)}"}
    return with_step_up(headers, user) if step_up else headers


def with_step_up(headers: dict, user) -> dict:
    """The same headers plus a fresh step-up token for their session (as if the admin
    had just entered an authenticator code). Each token works for one request."""
    from app.helper.Security import TOKEN_TYPE_ACCESS
    sid = Security.verify_jwt(headers["Authorization"][7:], TOKEN_TYPE_ACCESS)["sid"]
    return {**headers, "X-Step-Up-Token": Security.create_step_up_token(user, sid)}


DELETE_PASSWORD = "Delete-Me1!"


async def delete_me(client, session, user, headers, password: str | None = DELETE_PASSWORD):
    """DELETE /users/me the way the app does it: with the current password in the body.
    Gives the user DELETE_PASSWORD first (test users often have a placeholder hash)."""
    user.password_hash = Security.hash_password(DELETE_PASSWORD)
    await session.commit()
    body = {"current_password": password} if password is not None else None
    return await client.request("DELETE", "/users/me", json=body, headers=headers)
