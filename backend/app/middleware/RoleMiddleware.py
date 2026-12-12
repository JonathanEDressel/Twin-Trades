from typing import Callable

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.helper.ErrorHandler import ForbiddenError
from app.middleware.AuthMiddleware import AuthContext, get_current_user, get_full_auth_context


def require_role(*roles: str) -> Callable:
    """Role check only. Admin routes use require_admin, which also needs 2FA."""
    async def dependency(current_user=Depends(get_current_user)):
        if current_user.role.value not in roles:
            raise ForbiddenError(f"Requires role: {', '.join(roles)}")
        return current_user
    return dependency


def require_admin(*roles: str) -> Callable:
    """Every /admin route: the role, then an authenticator app that is set up and a
    session that proved a code within MfaService.MFA_SESSION_HOURS.

    403 MFA_ENROLL_REQUIRED or MFA_REQUIRED tell the dashboard which screen to show.
    The role is checked first, so a plain user learns nothing about 2FA.
    """
    async def dependency(ctx: AuthContext = Depends(get_full_auth_context),
                         session: AsyncSession = Depends(get_session)):
        from app.services.MfaService import MfaEnrollRequiredError, MfaRequiredError, MfaService
        user = ctx.user
        if user.role.value not in roles:
            raise ForbiddenError(f"Requires role: {', '.join(roles)}")
        if user.totp_enabled_at is None:
            raise MfaEnrollRequiredError()
        if not await MfaService(session).session_verified(user.id, ctx.session_id):
            raise MfaRequiredError()
        return user
    return dependency
