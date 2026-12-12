"""Admin: app-wide settings (the minimum amount to start a portfolio)."""
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper import AppSettings
from app.helper.Database import get_session
from app.middleware.RateLimiters import admin_limiter
from app.middleware.RoleMiddleware import require_admin
from app.services.ChangeLogService import ChangeLogService

router = APIRouter(prefix="/admin/settings", tags=["admin"])
ADMINS = ("admin", "ultimate_admin")


class SettingsResponse(BaseModel):
    min_investment: Decimal


class SettingsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_investment: Decimal = Field(ge=Decimal("10"), le=Decimal("100000"), max_digits=9, decimal_places=2)


@router.get("", response_model=SettingsResponse)
@admin_limiter
async def get_settings(request: Request, current_user=Depends(require_admin(*ADMINS)),
                       session: AsyncSession = Depends(get_session)):
    return SettingsResponse(min_investment=await AppSettings.min_investment(session))


@router.put("", response_model=SettingsResponse)
@admin_limiter
async def put_settings(request: Request, body: SettingsPayload, current_user=Depends(require_admin(*ADMINS)),
                       session: AsyncSession = Depends(get_session)):
    await AppSettings.set_min_investment(session, body.min_investment)
    await ChangeLogService(session).record(actor_id=current_user.id, entity_type="settings", entity_id=None,
                                           action="update", detail=f"min_investment={body.min_investment}")
    await session.commit()
    return SettingsResponse(min_investment=await AppSettings.min_investment(session))
