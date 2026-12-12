from fastapi import APIRouter, Request, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.middleware.AuthMiddleware import (
    AuthContext, get_auth_context, get_full_auth_context, get_current_user, get_current_user_any_scope,
)
from app.middleware.RateLimiters import (
    auth_limiter, otp_limiter, otp_user_limiter, password_reset_limiter, step_up_limiter, step_up_user_limiter,
)
from app.services.AuthService import AuthService
from app.schemas.Auth import (
    LoginPayload, RegisterPayload, OtpPayload, RequestOtpPayload,
    ChangePasswordPayload, ForgotPasswordPayload, ResetPasswordPayload,
    RefreshPayload, LogoutPayload, TokenResponse,
    MfaStatusResponse, MfaSetupResponse, MfaCodePayload, MfaVerifyPayload, MfaConfirmResponse,
    StepUpResponse,
)
from app.services.MfaService import MfaService

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_info(request: Request) -> tuple[str | None, str | None]:
    # request.client is the real client IP: ProxyHeadersMiddleware rewrites it
    # from X-Forwarded-For only when the request came from a trusted proxy.
    ip = request.client.host if request.client else None
    return ip, request.headers.get("user-agent")


@router.post("/login", response_model=TokenResponse)
@auth_limiter
async def login(request: Request, body: LoginPayload, session: AsyncSession = Depends(get_session)):
    ip, user_agent = _client_info(request)
    return await AuthService(session).login(body, ip, user_agent)


@router.post("/register", response_model=TokenResponse)
@auth_limiter
async def register(request: Request, body: RegisterPayload, session: AsyncSession = Depends(get_session)):
    return await AuthService(session).register(body)


@router.post("/refresh", response_model=TokenResponse)
@auth_limiter
async def refresh(request: Request, body: RefreshPayload, session: AsyncSession = Depends(get_session)):
    return await AuthService(session).refresh_tokens(body)


@router.post("/logout")
async def logout(
    body: LogoutPayload | None = None,
    ctx: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_session),
):
    """End this device's session. Its access token stops working immediately."""
    await AuthService(session).logout(ctx.session_id, ctx.user.id)
    return {"message": "Logged out successfully"}


@router.post("/logout-all")
async def logout_all(ctx: AuthContext = Depends(get_full_auth_context), session: AsyncSession = Depends(get_session)):
    """End every session on every device."""
    await AuthService(session).logout_everywhere(ctx.user.id)
    return {"message": "Logged out everywhere"}


@router.post("/request-otp")
@otp_limiter
async def request_otp(request: Request, body: RequestOtpPayload, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    await AuthService(session).request_otp(current_user, body.purpose)
    return {"message": "If allowed, a code has been sent"}


@router.post("/verify-otp")
@otp_limiter
async def verify_otp(request: Request, body: OtpPayload, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    await AuthService(session).verify_otp(current_user.id, body.otp, body.purpose)
    return {"message": "Verified"}


@router.post("/change-password", response_model=TokenResponse)
@otp_limiter
@otp_user_limiter
async def change_password(request: Request, body: ChangePasswordPayload, current_user=Depends(get_current_user_any_scope), session: AsyncSession = Depends(get_session)):
    return await AuthService(session).change_password(body, current_user)


@router.post("/forgot-password")
@password_reset_limiter
async def forgot_password(request: Request, body: ForgotPasswordPayload, session: AsyncSession = Depends(get_session)):
    await AuthService(session).forgot_password(body.email)
    return {"message": "If that email exists, a reset code has been sent."}


@router.post("/reset-password")
@password_reset_limiter
async def reset_password(request: Request, body: ResetPasswordPayload, session: AsyncSession = Depends(get_session)):
    await AuthService(session).reset_password(body.email, body.token, body.new_password)
    return {"message": "Password reset successfully"}


# -- Two-factor (authenticator app; required for admin roles) -----------------

@router.get("/mfa/status", response_model=MfaStatusResponse)
async def mfa_status(ctx: AuthContext = Depends(get_full_auth_context), session: AsyncSession = Depends(get_session)):
    return await MfaService(session).status(ctx.user, ctx.session_id)


@router.post("/mfa/totp/setup", response_model=MfaSetupResponse)
@otp_limiter
@otp_user_limiter
async def mfa_setup(request: Request, ctx: AuthContext = Depends(get_full_auth_context),
                    session: AsyncSession = Depends(get_session)):
    """Start setting up an authenticator app. The secret is returned this once."""
    return await MfaService(session).setup(ctx.user)


@router.post("/mfa/totp/confirm", response_model=MfaConfirmResponse)
@otp_limiter
@otp_user_limiter
async def mfa_confirm(request: Request, body: MfaCodePayload, ctx: AuthContext = Depends(get_full_auth_context),
                      session: AsyncSession = Depends(get_session)):
    """Finish setting up with a first code: returns recovery codes (once) and a new,
    verified session (the old session is ended)."""
    ip, user_agent = _client_info(request)
    return await MfaService(session).confirm(ctx.user, ctx.session_id, body.code, ip, user_agent)


@router.post("/mfa/verify", response_model=TokenResponse)
@otp_limiter
@otp_user_limiter
async def mfa_verify(request: Request, body: MfaVerifyPayload, ctx: AuthContext = Depends(get_full_auth_context),
                     session: AsyncSession = Depends(get_session)):
    """Prove the second factor for this sign-in. Returns a new, verified session."""
    ip, user_agent = _client_info(request)
    return await MfaService(session).verify(ctx.user, ctx.session_id, body.code, body.recovery_code, ip, user_agent)


@router.post("/step-up", response_model=StepUpResponse)
@step_up_limiter
@step_up_user_limiter
async def step_up(request: Request, body: MfaCodePayload, ctx: AuthContext = Depends(get_full_auth_context),
                  session: AsyncSession = Depends(get_session)):
    """A fresh authenticator code for one sensitive admin action. Returns a 5-minute,
    single-use token for the X-Step-Up-Token header. Admin sessions only."""
    ip, user_agent = _client_info(request)
    return await MfaService(session).step_up(ctx.user, ctx.session_id, body.code, ip, user_agent)
