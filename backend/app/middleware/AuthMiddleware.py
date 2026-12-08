from dataclasses import dataclass

from fastapi import Depends, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.helper.ErrorHandler import UnauthorizedError, ForbiddenError, StepUpRequiredError
from app.helper.Security import (
    Security, TOKEN_TYPE_ACCESS, TOKEN_TYPE_STEP_UP, SCOPE_CHANGE_PASSWORD_ONLY,
)

bearer_scheme = HTTPBearer(auto_error=False)

_INVALID = "Invalid or expired token"


@dataclass
class AuthContext:
    user: object
    session_id: str
    scope: str | None


async def get_auth_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
) -> AuthContext:
    """Validate the access token against live state, not just its signature.

    A token is accepted only while the user exists, is active, still has the
    token_version the token was issued with, and its session hasn't been
    revoked (logout, refresh-token reuse, password change).
    """
    if credentials is None:
        raise UnauthorizedError("Authentication required")
    claims = Security.verify_jwt(credentials.credentials, TOKEN_TYPE_ACCESS)

    try:
        user_id = int(claims["sub"])
    except (KeyError, TypeError, ValueError):
        raise UnauthorizedError(_INVALID)
    session_id = claims.get("sid")
    if not isinstance(session_id, str) or not session_id:
        raise UnauthorizedError(_INVALID)

    from app.controllers.UserDbContext import UserDbContext
    from app.controllers.AuthDbContext import AuthDbContext
    user = await UserDbContext(session).find_by_id(user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError(_INVALID)
    if claims.get("ver") != (user.token_version or 0):
        raise UnauthorizedError(_INVALID)
    if not await AuthDbContext(session).is_session_active(user.id, session_id):
        raise UnauthorizedError(_INVALID)

    return AuthContext(user=user, session_id=session_id, scope=claims.get("scope"))


async def get_full_auth_context(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if ctx.scope == SCOPE_CHANGE_PASSWORD_ONLY:
        raise ForbiddenError("Token is restricted to password change only")
    return ctx


async def get_current_user(ctx: AuthContext = Depends(get_full_auth_context)):
    return ctx.user


async def get_current_user_any_scope(ctx: AuthContext = Depends(get_auth_context)):
    """Like get_current_user but also accepts change_password_only scoped tokens."""
    return ctx.user


@dataclass
class StepUpContext:
    user: object
    session_id: str
    jti: str


async def get_step_up(
    ctx: AuthContext = Depends(get_full_auth_context),
    x_step_up_token: str | None = Header(default=None, alias="X-Step-Up-Token"),
) -> StepUpContext:
    """Gate for sensitive actions: a step-up token from the last 5 minutes,
    issued to this same user, session and token_version."""
    if not x_step_up_token:
        raise StepUpRequiredError()
    try:
        claims = Security.verify_jwt(x_step_up_token, TOKEN_TYPE_STEP_UP)
    except Exception:
        raise StepUpRequiredError()
    if (
        claims.get("sub") != str(ctx.user.id)
        or claims.get("sid") != ctx.session_id
        or claims.get("ver") != (ctx.user.token_version or 0)
    ):
        raise StepUpRequiredError()
    return StepUpContext(user=ctx.user, session_id=ctx.session_id, jti=str(claims.get("jti")))


async def require_step_up(step_up: StepUpContext = Depends(get_step_up)):
    return step_up.user
