"""Shared helpers for creating real sessions in tests.

Access tokens are only accepted while they match a live session row and the
user's token_version, so tests must go through these rather than signing JWTs.
"""
import uuid
from datetime import datetime, timedelta, timezone

from app.helper.Security import Security
from app.models.UserModel import RefreshToken


async def start_session(session, user) -> str:
    """Create a live refresh-token family for the user; returns its session id."""
    family_id = uuid.uuid4().hex
    session.add(RefreshToken(
        user_id=user.id,
        token_hash=Security.hash_refresh_token(Security.new_opaque_token()),
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        family_id=family_id,
    ))
    await session.flush()
    return family_id


async def make_token(session, user) -> str:
    return Security.create_access_token(user, await start_session(session, user))


async def auth_headers(session, user, step_up: bool = False) -> dict:
    sid = await start_session(session, user)
    headers = {"Authorization": f"Bearer {Security.create_access_token(user, sid)}"}
    if step_up:
        headers["X-Step-Up-Token"] = Security.create_step_up_token(user, sid)
    return headers


async def give_snaptrade_secret(session, user, secret: str = "sek") -> None:
    """Store a properly sealed SnapTrade secret for the user."""
    from app.services.DataKeyService import DataKeyService, SNAPTRADE_SECRET
    user.snaptrade_user_secret_enc = await DataKeyService(session).seal(user.id, SNAPTRADE_SECRET, secret)
    await session.commit()
