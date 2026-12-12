from typing import Callable

from fastapi import Depends, Request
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


def require_admin(*roles: str, step_up: bool = False) -> Callable:
    """Every /admin route: the role, then an authenticator app that is set up and a
    session that proved a code within MfaService.MFA_SESSION_HOURS.

    403 MFA_ENROLL_REQUIRED or MFA_REQUIRED tell the dashboard which screen to show.
    The role is checked first, so a plain user learns nothing about 2FA.

    step_up=True (destructive or sensitive actions) also needs an X-Step-Up-Token
    from POST /auth/step-up, spent on first use: 403 STEP_UP_REQUIRED otherwise.
    """
    async def dependency(request: Request, ctx: AuthContext = Depends(get_full_auth_context),
                         session: AsyncSession = Depends(get_session)):
        from app.services.MfaService import MfaEnrollRequiredError, MfaRequiredError, MfaService
        user = ctx.user
        if user.role.value not in roles:
            raise ForbiddenError(f"Requires role: {', '.join(roles)}")
        if user.totp_enabled_at is None:
            raise MfaEnrollRequiredError()
        mfa = MfaService(session)
        if not await mfa.session_verified(user.id, ctx.session_id):
            raise MfaRequiredError()
        if step_up:
            await mfa.consume_step_up(user, ctx.session_id, request.headers.get("x-step-up-token"))
        return user
    return dependency
