"""Admin: hedge-fund (13F) tracker portfolios. Their drafts are reviewed with the
congress drafts (/admin/congress/drafts)."""
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.middleware.RateLimiters import admin_limiter
from app.middleware.RoleMiddleware import require_admin
from app.schemas.Sec13f import CreateFundTrackerPayload, CreateFundTrackerResponse, FundPreset, Sec13fStatusResponse
from app.services.Sec13fService import Sec13fService

router = APIRouter(prefix="/admin/sec13f", tags=["admin", "sec13f"])
ADMINS = ("admin", "ultimate_admin")


@router.get("/status", response_model=Sec13fStatusResponse)
@admin_limiter
async def status(request: Request, current_user=Depends(require_admin(*ADMINS)),
                 session: AsyncSession = Depends(get_session)):
    return await Sec13fService(session).status()


@router.get("/presets", response_model=list[FundPreset])
@admin_limiter
async def presets(request: Request, current_user=Depends(require_admin(*ADMINS)),
                  session: AsyncSession = Depends(get_session)):
    return Sec13fService(session).presets()


@router.post("/fetch", status_code=202)
@admin_limiter
async def fetch_now(request: Request, background: BackgroundTasks, current_user=Depends(require_admin(*ADMINS)),
                    session: AsyncSession = Depends(get_session)):
    from app.jobs.Sec13fFetch import fetch_13f
    from app.services.ChangeLogService import ChangeLogService
    await ChangeLogService(session).record(actor_id=current_user.id, entity_type="sec13f", entity_id=None,
                                           action="fetch")
    await session.commit()
    background.add_task(fetch_13f, force=True)
    return {"message": "Fetching the latest 13F filings. Drafts appear when allocations change."}


@router.post("/trackers", response_model=CreateFundTrackerResponse, status_code=201)
@admin_limiter
async def create_tracker(request: Request, body: CreateFundTrackerPayload, background: BackgroundTasks,
                         current_user=Depends(require_admin(*ADMINS)), session: AsyncSession = Depends(get_session)):
    """A new private fund tracker. Its filings are fetched in the background; the first
    draft appears for review when that finishes."""
    portfolio = await Sec13fService(session).create_tracker(
        current_user.id, body.cik, body.name, body.description, body.max_positions
    )
    from app.jobs.Sec13fFetch import fetch_13f
    background.add_task(fetch_13f, force=True)
    return CreateFundTrackerResponse(portfolio_id=portfolio.id,
                                     message="Tracker created (private). Its draft appears once the filing is fetched.")
