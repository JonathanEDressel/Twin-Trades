from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.helper.Database import get_session
from app.middleware.AuthMiddleware import get_current_user
from app.middleware.RateLimiters import otp_limiter, otp_user_limiter
from app.schemas.User import DeleteAccountPayload, UserResponse, UserUpdatePayload
from app.schemas.TradeBatch import TradingSettingsPayload, TradingSettingsResponse
from app.services.UserService import UserService

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserResponse)
async def get_me(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return await UserService(session).get_by_id(current_user.id)


@router.patch("/me", response_model=UserResponse)
async def update_me(body: UserUpdatePayload, current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    # Apply the partial update fields from the payload to the current user's row.
    # Validate that avatar_url, if supplied, is an https:// URL before saving.
    # Return the updated UserResponse with the new field values reflected.
    return await UserService(session).update_self(current_user.id, body)


@router.delete("/me")
@otp_limiter
@otp_user_limiter
async def delete_me(request: Request, body: DeleteAccountPayload, current_user=Depends(get_current_user),
                    session: AsyncSession = Depends(get_session)):
    ip = request.client.host if request.client else None
    await UserService(session).delete_self(current_user, body.current_password, ip, request.headers.get("user-agent"))
    return {"message": "Account deleted successfully"}


@router.get("/me/trading", response_model=TradingSettingsResponse)
async def get_trading_settings(current_user=Depends(get_current_user), session: AsyncSession = Depends(get_session)):
    return UserService.trading_settings(current_user)


@router.put("/me/trading", response_model=TradingSettingsResponse)
async def update_trading_settings(
    body: TradingSettingsPayload,
    current_user=Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Turn live trading on/off."""
    return await UserService(session).update_trading_settings(current_user, body)
