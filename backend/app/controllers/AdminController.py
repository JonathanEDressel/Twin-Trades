from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.helper.Database import get_session
from app.middleware.RoleMiddleware import require_admin
from app.middleware.RateLimiters import admin_limiter
from app.schemas.User import UserResponse, AdminUserUpdatePayload, PaginatedUsersResponse, AdminUserDetailResponse
from app.schemas.Subscription import AdminBillingHistoryResponse
from app.schemas.Portfolio import (
    AdminPortfolioResponse, CreatePortfolioPayload, UpdatePortfolioPayload,
    UpdateHoldingsPayload, PaginatedAdminPortfoliosResponse,
)
from app.schemas.ChangeLog import PaginatedChangeLogResponse, PaginatedLogsResponse
from app.services.AdminService import AdminService
from app.helper.ErrorHandler import ForbiddenError

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/users", response_model=PaginatedUsersResponse)
@admin_limiter
async def list_users(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None, max_length=100),
    sort_by: str = Query("created_at"),
    sort_order: str = Query("desc"),
    deleted: bool = Query(False),
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    if deleted and current_user.role.value != "ultimate_admin":
        raise ForbiddenError("Only a site admin can list deleted accounts")
    return await AdminService(session).list_users(page, page_size, search, sort_by, sort_order, deleted=deleted)


@router.get("/users/{user_id}", response_model=AdminUserDetailResponse)
@admin_limiter
async def get_user(
    request: Request,
    user_id: int,
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    """One account with its full email and phone (lists show them masked). A deleted
    account is shown to site admins only, as in the list."""
    return await AdminService(session).get_user_detail(
        user_id, include_deleted=current_user.role.value == "ultimate_admin")


@router.patch("/users/{user_id}", response_model=UserResponse)
@admin_limiter
async def update_user(
    request: Request,
    user_id: int,
    body: AdminUserUpdatePayload,
    current_user=Depends(require_admin("admin", "ultimate_admin", step_up=True)),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).update_user(current_user.id, current_user.role.value, user_id, body)


@router.delete("/users/{user_id}")
@admin_limiter
async def delete_user(
    request: Request,
    user_id: int,
    current_user=Depends(require_admin("ultimate_admin", step_up=True)),
    session: AsyncSession = Depends(get_session)
):
    await AdminService(session).delete_user(current_user.id, user_id)
    return {"message": "User deleted"}


@router.get("/users/{user_id}/export")
@admin_limiter
async def export_user(
    request: Request,
    user_id: int,
    current_user=Depends(require_admin("ultimate_admin", step_up=True)),
    session: AsyncSession = Depends(get_session)
):
    """A copy of everything stored about the user (a privacy request), secrets left out."""
    from app.services.PrivacyService import PrivacyService
    return await PrivacyService(session).export_user(current_user.id, user_id)


@router.post("/users/{user_id}/erase")
@admin_limiter
async def erase_user(
    request: Request,
    user_id: int,
    current_user=Depends(require_admin("ultimate_admin", step_up=True)),
    session: AsyncSession = Depends(get_session)
):
    """Erase a deleted account's personal data; keeps orders, approvals and purchases."""
    from app.services.PrivacyService import PrivacyService
    await PrivacyService(session).erase_user(current_user.id, user_id)
    return {"message": "Personal data erased"}


@router.get("/portfolios", response_model=PaginatedAdminPortfoliosResponse)
@admin_limiter
async def list_portfolios(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).list_portfolios(page, page_size)


@router.get("/portfolios/{portfolio_id}", response_model=AdminPortfolioResponse)
@admin_limiter
async def get_portfolio(
    request: Request,
    portfolio_id: int,
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).get_portfolio(portfolio_id)


@router.post("/portfolios", response_model=AdminPortfolioResponse)
@admin_limiter
async def create_portfolio(
    request: Request,
    body: CreatePortfolioPayload,
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).create_portfolio(current_user.id, body.name, body.description, body.icon_url)


@router.patch("/portfolios/{portfolio_id}", response_model=AdminPortfolioResponse)
@admin_limiter
async def update_portfolio(
    request: Request,
    portfolio_id: int,
    body: UpdatePortfolioPayload,
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).update_portfolio(current_user.id, portfolio_id, body.name, body.description, body.icon_url)


@router.delete("/portfolios/{portfolio_id}")
@admin_limiter
async def delete_portfolio(
    request: Request,
    portfolio_id: int,
    current_user=Depends(require_admin("admin", "ultimate_admin", step_up=True)),
    session: AsyncSession = Depends(get_session)
):
    await AdminService(session).delete_portfolio(current_user.id, portfolio_id)
    return {"message": "Portfolio deleted"}


@router.put("/portfolios/{portfolio_id}/holdings", response_model=AdminPortfolioResponse)
@admin_limiter
async def update_holdings(request: Request, portfolio_id: int, body: UpdateHoldingsPayload, current_user=Depends(require_admin("admin", "ultimate_admin", step_up=True)), session: AsyncSession = Depends(get_session)):
    return await AdminService(session).update_holdings(
        current_user.id, portfolio_id, [h.model_dump() for h in body.holdings])


@router.patch("/portfolios/{portfolio_id}/toggle", response_model=AdminPortfolioResponse)
@admin_limiter
async def toggle_portfolio_active(
    request: Request,
    portfolio_id: int,
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).toggle_portfolio_active(current_user.id, portfolio_id)


@router.delete("/portfolios/{portfolio_id}/users/{user_id}")
@admin_limiter
async def remove_user_from_portfolio(
    request: Request,
    portfolio_id: int,
    user_id: int,
    current_user=Depends(require_admin("admin", "ultimate_admin", step_up=True)),
    session: AsyncSession = Depends(get_session)
):
    await AdminService(session).remove_user_from_portfolio(current_user.id, portfolio_id, user_id)
    return {"message": "User removed from portfolio"}


@router.get("/logs", response_model=PaginatedLogsResponse)
@admin_limiter
async def list_error_logs(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).get_error_logs(page, page_size)


@router.get("/revenue")
@admin_limiter
async def get_revenue(
    request: Request,
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).get_revenue()


@router.get("/changelog", response_model=PaginatedChangeLogResponse)
@admin_limiter
async def get_change_log(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session)
):
    return await AdminService(session).get_change_log(page, page_size)


@router.get("/users/{user_id}/billing-history", response_model=AdminBillingHistoryResponse)
@admin_limiter
async def admin_user_billing_history(
    request: Request,
    user_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user=Depends(require_admin("admin", "ultimate_admin")),
    session: AsyncSession = Depends(get_session),
):
    return await AdminService(session).get_user_billing_history(user_id, page, page_size)


@router.post("/users/{user_id}/subscription/cancel")
@admin_limiter
async def admin_cancel_subscription(
    request: Request,
    user_id: int,
    current_user=Depends(require_admin("admin", "ultimate_admin", step_up=True)),
    session: AsyncSession = Depends(get_session),
):
    return await AdminService(session).cancel_user_subscription(current_user.id, user_id)
