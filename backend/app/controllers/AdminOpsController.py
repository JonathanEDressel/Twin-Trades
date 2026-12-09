"""Admin: trade-batch monitor, system health and brokerage connection overview (read-only)."""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.middleware.RateLimiters import admin_limiter
from app.middleware.RoleMiddleware import require_role
from app.schemas.AdminOps import (
    AdminBatchDetail, AdminBrokeragesResponse, AdminSystemResponse, AdminTradeSummary, PaginatedAdminBatches,
)
from app.services.AdminOpsService import AdminOpsService

router = APIRouter(prefix="/admin", tags=["admin"])
ADMINS = ("admin", "ultimate_admin")


@router.get("/trades/batches", response_model=PaginatedAdminBatches)
@admin_limiter
async def list_batches(request: Request,
                       page: int = Query(1, ge=1),
                       page_size: int = Query(20, ge=1, le=100),
                       status: Optional[str] = Query(None, max_length=20),
                       kind: Optional[str] = Query(None, max_length=20),
                       problems: bool = Query(False),
                       user_id: Optional[int] = Query(None, ge=1),
                       current_user=Depends(require_role(*ADMINS)),
                       session: AsyncSession = Depends(get_session)):
    """Recent order batches across users, newest first. `problems` keeps only batches with
    a failed or blocked order."""
    return await AdminOpsService(session).list_batches(page, page_size, status, kind, problems, user_id)


@router.get("/trades/summary", response_model=AdminTradeSummary)
@admin_limiter
async def trade_summary(request: Request, days: int = Query(7, ge=1, le=90),
                        current_user=Depends(require_role(*ADMINS)),
                        session: AsyncSession = Depends(get_session)):
    return await AdminOpsService(session).trade_summary(days)


@router.get("/trades/batches/{batch_id}", response_model=AdminBatchDetail)
@admin_limiter
async def get_batch(request: Request, batch_id: int, current_user=Depends(require_role(*ADMINS)),
                    session: AsyncSession = Depends(get_session)):
    return await AdminOpsService(session).get_batch(batch_id)


@router.get("/system", response_model=AdminSystemResponse)
@admin_limiter
async def system(request: Request, current_user=Depends(require_role(*ADMINS)),
                 session: AsyncSession = Depends(get_session)):
    """Database, scheduled jobs, feature switches and headline counts. No secrets."""
    return await AdminOpsService(session).system()


@router.get("/brokerages", response_model=AdminBrokeragesResponse)
@admin_limiter
async def brokerages(request: Request, current_user=Depends(require_role(*ADMINS)),
                     session: AsyncSession = Depends(get_session)):
    """Connection counts per brokerage and the latest links/disconnects (masked)."""
    return await AdminOpsService(session).brokerages()
