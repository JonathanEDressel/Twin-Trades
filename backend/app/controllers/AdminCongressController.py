"""Admin: congress tracker portfolios and the drafts that update them."""
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.middleware.RateLimiters import admin_limiter
from app.middleware.RoleMiddleware import require_admin
from app.models.CongressModel import DraftStatus
from app.schemas.Congress import (
    CongressMemberResponse, CongressStatusResponse, CreateTrackerPayload, CreateTrackerResponse, DraftResponse,
    DraftSummary, TrackerGroupResponse,
)
from app.services.CongressService import TrackerService

router = APIRouter(prefix="/admin/congress", tags=["admin", "congress"])
ADMINS = ("admin", "ultimate_admin")


@router.get("/status", response_model=CongressStatusResponse)
@admin_limiter
async def status(request: Request, current_user=Depends(require_admin(*ADMINS)),
                 session: AsyncSession = Depends(get_session)):
    return await TrackerService(session).status()


@router.post("/fetch", status_code=202)
@admin_limiter
async def fetch_now(request: Request, background: BackgroundTasks, current_user=Depends(require_admin(*ADMINS)),
                    session: AsyncSession = Depends(get_session)):
    """Fetch new filings now instead of waiting for the schedule (same single-flight lock)."""
    from app.jobs.CongressFetch import fetch_congress
    from app.services.ChangeLogService import ChangeLogService
    await ChangeLogService(session).record(actor_id=current_user.id, entity_type="congress", entity_id=None,
                                           action="fetch")
    await session.commit()
    background.add_task(fetch_congress, force=True)
    return {"message": "Fetching new filings. Drafts appear here when allocations change."}


@router.get("/members", response_model=list[CongressMemberResponse])
@admin_limiter
async def members(request: Request, search: str | None = Query(None, max_length=60),
                  current_user=Depends(require_admin(*ADMINS)), session: AsyncSession = Depends(get_session)):
    return await TrackerService(session).list_members(search)


@router.get("/groups", response_model=list[TrackerGroupResponse])
@admin_limiter
async def groups(request: Request, current_user=Depends(require_admin(*ADMINS)),
                 session: AsyncSession = Depends(get_session)):
    return TrackerService(session).groups()


@router.post("/trackers", response_model=CreateTrackerResponse, status_code=201)
@admin_limiter
async def create_tracker(request: Request, body: CreateTrackerPayload, current_user=Depends(require_admin(*ADMINS)),
                         session: AsyncSession = Depends(get_session)):
    """A new private tracker portfolio with its first draft to review."""
    portfolio, draft = await TrackerService(session).create_tracker(
        current_user.id, body.source_type, body.source_key, body.name, body.description, body.max_positions
    )
    return CreateTrackerResponse(portfolio_id=portfolio.id, draft_id=draft.id if draft else None)


@router.get("/drafts", response_model=list[DraftSummary])
@admin_limiter
async def list_drafts(request: Request, status: DraftStatus = Query(DraftStatus.draft),
                      current_user=Depends(require_admin(*ADMINS)), session: AsyncSession = Depends(get_session)):
    return await TrackerService(session).list_drafts(status)


@router.get("/drafts/{draft_id}", response_model=DraftResponse)
@admin_limiter
async def get_draft(request: Request, draft_id: int, current_user=Depends(require_admin(*ADMINS)),
                    session: AsyncSession = Depends(get_session)):
    return await TrackerService(session).draft_detail(draft_id)


@router.post("/drafts/{draft_id}/publish")
@admin_limiter
async def publish_draft(request: Request, draft_id: int,
                        current_user=Depends(require_admin(*ADMINS, step_up=True)),
                        session: AsyncSession = Depends(get_session)):
    """Replace the tracker's holdings. Followers get a rebalance to review and approve;
    nothing is traded until each of them does."""
    portfolio = await TrackerService(session).publish(current_user.id, draft_id)
    return {"portfolio_id": portfolio.id, "message": "Published. Followers will be asked to review the update."}


@router.post("/drafts/{draft_id}/discard")
@admin_limiter
async def discard_draft(request: Request, draft_id: int, current_user=Depends(require_admin(*ADMINS)),
                        session: AsyncSession = Depends(get_session)):
    await TrackerService(session).discard(current_user.id, draft_id)
    return {"message": "Discarded. This exact allocation won't be proposed again."}
