from decimal import Decimal
from datetime import datetime, timezone
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from app.controllers.AdminDbContext import AdminDbContext
from app.controllers.UserDbContext import UserDbContext
from app.controllers.AuthDbContext import AuthDbContext
from app.controllers.PortfolioDbContext import PortfolioDbContext
from app.models.PortfolioModel import Portfolio, PortfolioHolding
from app.services.ChangeLogService import ChangeLogService

from app.schemas.User import AdminUserUpdatePayload, PaginatedUsersResponse
from app.schemas.Portfolio import (
    PortfolioResponse, PortfolioHoldingHistoryResponse, largest_first,
    AdminPortfolioResponse, PaginatedAdminPortfoliosResponse, PaginatedPortfoliosResponse,
)
from app.helper.ErrorHandler import ConflictError, NotFoundError, BadRequestError, ForbiddenError
from app.services.CongressService import TrackerService

logger = logging.getLogger(__name__)

ADMIN_ROLES = {"admin", "ultimate_admin"}
# Fields a regular admin may not change on another admin's account.
ADMIN_PROTECTED_FIELDS = {"email", "password", "role", "is_active", "reset_mfa"}
# Fields nobody may change on their own account through the admin screens.
SELF_LOCKED_FIELDS = {"password", "role", "is_active", "reset_mfa"}
# Changing any of these signs the user out everywhere.
SESSION_ENDING_FIELDS = {"email", "password", "role", "is_active", "reset_mfa"}
# Values that are safe to keep in the audit log (no personal data).
_LOGGED_VALUE_FIELDS = {"role", "is_active", "subscription_exempt", "sim_trading_enabled", "live_trading_enabled",
                        "reset_mfa"}


def _describe_user_changes(changes: dict, previous_role: str) -> str:
    """Audit-log text for a user edit: field names, never emails or passwords."""
    parts = []
    for field in sorted(changes):
        if field == "role":
            parts.append(f"role: {previous_role} -> {changes['role']}")
        elif field in _LOGGED_VALUE_FIELDS:
            parts.append(f"{field}={changes[field]}")
        else:
            parts.append(f"{field} changed")
    return "; ".join(parts)


class AdminService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.admin_db = AdminDbContext(session)
        self.user_db = UserDbContext(session)
        self.auth_db = AuthDbContext(session)
        self.portfolio_db = PortfolioDbContext(session)
        self.changelog = ChangeLogService(session)

    @staticmethod
    def _user_fields(row: dict) -> dict:
        u = row["user"]
        return dict(
            id=u.id,
            email=u.email,
            username=u.username,
            display_name=u.display_name,
            avatar_url=u.avatar_url,
            role=u.role,
            is_active=u.is_active,
            subscription_exempt=u.subscription_exempt,
            sim_trading_enabled=bool(u.sim_trading_enabled),
            live_trading_enabled=bool(u.live_trading_enabled),
            mfa_enabled=u.totp_enabled_at is not None,
            created_at=u.created_at,
            deleted_at=u.deleted_at,
            subscription_status=row["subscription_status"],
            subscription_plan=row["subscription_plan"],
            subscription_store=row.get("subscription_store"),
            portfolio_count=row["portfolio_count"],
            invested_amount=row["invested_amount"],
        )

    async def get_user_detail(self, user_id: int, include_deleted: bool = True):
        """One account with its full email and phone (the list shows them masked)."""
        from app.schemas.User import AdminUserDetailResponse
        from app.services.DataKeyService import PHONE_NUMBER, DataKeyService
        rows, _ = await self.admin_db.find_all_users(1, 1, user_id=user_id)
        if not rows or (rows[0]["user"].deleted_at is not None and not include_deleted):
            raise NotFoundError("User not found")
        user = rows[0]["user"]
        try:
            phone = await DataKeyService(self.session).unseal_optional(user.id, PHONE_NUMBER, user.phone_number)
        except Exception:
            phone = None        # key gone (an erased account): nothing readable
        from app.models.PortfolioModel import UserPortfolio
        followed = (await self.session.execute(
            select(Portfolio.id, Portfolio.name, func.count(UserPortfolio.id), func.min(UserPortfolio.joined_at))
            .join(UserPortfolio, UserPortfolio.portfolio_id == Portfolio.id)
            .where(UserPortfolio.user_id == user.id, UserPortfolio.left_at.is_(None))
            .group_by(Portfolio.id, Portfolio.name)
            .order_by(Portfolio.name)
        )).all()
        return AdminUserDetailResponse(
            **self._user_fields(rows[0]), phone_number=phone,
            must_change_password=bool(user.must_change_password),
            portfolios=[{"portfolio_id": r[0], "name": r[1], "copies": r[2], "joined_at": r[3]} for r in followed],
        )

    async def list_users(self, page: int, page_size: int, search: str | None = None, sort_by: str = "created_at", sort_order: str = "desc", deleted: bool = False) -> PaginatedUsersResponse:
        from app.helper.Security import Security
        from app.schemas.User import AdminUserResponse
        rows, total = await self.admin_db.find_all_users(page, page_size, search=search, sort_by=sort_by, sort_order=sort_order, deleted=deleted)
        users = [
            AdminUserResponse(**{**self._user_fields(row), "email": Security.mask_email(row["user"].email)})
            for row in rows
        ]
        return PaginatedUsersResponse(users=users, total=total, page=page, page_size=page_size)

    async def _count_other_site_admins(self, excluding_user_id: int) -> int:
        """Active site admins other than this user, with their rows locked.

        The lock (SELECT ... FOR UPDATE) makes two site admins demoting or
        deleting each other at the same moment queue up, so the second one
        sees the first one's change and the last site admin can't be removed.
        """
        from app.models.UserModel import User, UserRole
        rows = await self.session.execute(
            select(User.id)
            .where(
                User.role == UserRole.ultimate_admin,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
                User.id != excluding_user_id,
            )
            .with_for_update()
        )
        return len(rows.all())

    async def update_user(self, actor_id: int, actor_role: str, user_id: int, payload: AdminUserUpdatePayload) -> object:
        from app.helper.Security import Security
        user = await self.user_db.find_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found")

        actor_is_site_admin = actor_role == "ultimate_admin"
        target_role = user.role.value
        target_is_admin = target_role in ADMIN_ROLES
        is_self = actor_id == user_id

        # Only fields whose value actually changes count, so re-sending the
        # current role (for example) never trips a rule below.
        requested = payload.model_dump(exclude_unset=True, exclude_none=True)
        if "email" in requested:
            requested["email"] = requested["email"].lower()
        changes: dict = {}
        if requested.pop("reset_mfa", False):
            changes["reset_mfa"] = True
        for field, value in requested.items():
            if field == "password":
                changes["password"] = value
                continue
            if field == "display_name":
                value = value.strip() or None   # "" clears it
            current = getattr(user, field)
            if field == "role":
                current = current.value
                value = value.value
            if value != current:
                changes[field] = value
        if not changes:
            return user

        if not actor_is_site_admin:
            if "reset_mfa" in changes:
                raise ForbiddenError("Only a site admin can reset two-factor authentication")
            if "live_trading_enabled" in changes:
                raise ForbiddenError("Only a site admin can turn live trading on or off")
            if target_role == "ultimate_admin":
                raise ForbiddenError("Admins cannot edit site admin accounts")
            # Only a site admin grants or removes admin rights: otherwise one admin could
            # take over a regular account (email + password) and promote it to a second
            # admin account of their own.
            if "role" in changes:
                raise ForbiddenError("Only a site admin can change roles")
            if target_is_admin and not is_self and changes.keys() & ADMIN_PROTECTED_FIELDS:
                raise ForbiddenError(
                    "Only a site admin can change another admin's email, password, role or active status"
                )
        if is_self and changes.keys() & SELF_LOCKED_FIELDS:
            raise ForbiddenError(
                "You can't change your own password, role or active status here. "
                "Change your password in Settings; another site admin must change your role or status."
            )

        # Never leave the app without an active site admin.
        loses_site_admin = target_role == "ultimate_admin" and (
            ("role" in changes and changes["role"] != "ultimate_admin")
            or changes.get("is_active") is False
        )
        if loses_site_admin and await self._count_other_site_admins(user_id) == 0:
            raise BadRequestError("Cannot demote or deactivate the last site admin account")

        if "username" in changes:
            existing = await self.user_db.find_by_username(changes["username"])
            if existing and existing.id != user_id:
                raise BadRequestError("Username is already taken")
        if "email" in changes:
            existing = await self.user_db.find_by_email(changes["email"])
            if existing and existing.id != user_id:
                raise BadRequestError("Email is already in use")

        updates = {k: v for k, v in changes.items() if k not in ("password", "reset_mfa")}
        if "role" in updates:
            from app.models.UserModel import UserRole
            updates["role"] = UserRole(updates["role"])
        if "password" in changes:
            # A password someone else chose is only good for one sign-in:
            # the user must replace it before doing anything else.
            updates["password_hash"] = Security.hash_password(changes["password"])
            updates["must_change_password"] = True
        # Becoming an admin (or losing 2FA) means setting up an authenticator next. Whoever
        # holds the password first would get to enrol theirs, so the password must be
        # replaced before that: the restricted token can't reach /auth/mfa/totp/setup.
        promoted = "role" in changes and target_role not in ADMIN_ROLES and changes["role"] in ADMIN_ROLES
        if promoted or changes.get("reset_mfa"):
            updates["must_change_password"] = True
        previous_email = user.email

        updated = await self.user_db.update_by_id(user_id, **updates) if updates else user
        if changes.get("reset_mfa"):
            from app.services.MfaService import MfaService
            await MfaService(self.session).reset(user_id)

        # Any change to how the account signs in, or what it may do, ends
        # every existing session so old tokens can't keep the old access.
        if changes.keys() & SESSION_ENDING_FIELDS:
            await self.user_db.bump_token_version(user_id)
            await self.auth_db.revoke_all_refresh_tokens(user_id)

        await self.changelog.record(
            actor_id=actor_id,
            entity_type="user",
            entity_id=user_id,
            action="update",
            detail=_describe_user_changes(changes, previous_role=target_role),
        )
        await self.session.commit()
        await self.session.refresh(updated)

        from app.services import AccountAlertService
        changed_login = changes.keys() & {"email", "password"}
        if changed_login and not is_self:
            await AccountAlertService.account_changed_by_admin(previous_email, set(changed_login))
        if "role" in changes:
            await AccountAlertService.role_changed(self.session, user_id, target_role, changes["role"], actor_id)
        return updated

    async def delete_user(self, actor_id: int, user_id: int) -> None:
        user = await self.user_db.find_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found")
        if user.role.value == "ultimate_admin" and await self._count_other_site_admins(user_id) == 0:
            raise BadRequestError("Cannot delete the last site admin account")
        from app.services.SubscriptionService import SubscriptionService
        await SubscriptionService(self.session).cancel_google_for_closing_account(user_id)
        await self.user_db.update_by_id(
            user_id,
            deleted_at=datetime.now(timezone.utc),
            is_active=False,
        )
        await self.user_db.bump_token_version(user_id)
        await self.auth_db.revoke_all_refresh_tokens(user_id)
        from app.services.OrderGateway import cancel_open_orders
        await cancel_open_orders(self.session, user_id, reason="account_closed")
        await self.changelog.record(actor_id=actor_id, entity_type="user", entity_id=user_id, action="delete")
        await self.session.commit()

    async def _portfolio_response(
        self,
        p: Portfolio,
        user_count: int = 0,
        total_invested: str = "0.00",
    ) -> AdminPortfolioResponse:
        holdings = await self.portfolio_db.find_holdings(p.id)
        history = await self.portfolio_db.find_holding_history(p.id, limit=100)
        return AdminPortfolioResponse(
            id=p.id,
            name=p.name,
            description=p.description,
            icon_url=p.icon_url,
            is_active=p.is_active,
            total_return_pct=p.total_return_pct,
            return_1w=p.return_1w,
            return_1m=p.return_1m,
            return_3m=p.return_3m,
            return_6m=p.return_6m,
            return_1y=p.return_1y,
            return_3y=p.return_3y,
            holdings=largest_first(holdings),
            holding_history=[PortfolioHoldingHistoryResponse.model_validate(h) for h in history],
            user_count=user_count,
            total_invested=total_invested,
            created_at=p.created_at,
            source=p.source.value if p.source else "curated",
            tracker=await TrackerService(self.session).info(p),
        )

    async def create_portfolio(self, actor_id: int, name: str, description: str | None, icon_url: str | None = None) -> AdminPortfolioResponse:
        portfolio = Portfolio(name=name, description=description, icon_url=icon_url, created_by_id=actor_id)
        self.session.add(portfolio)
        await self.session.flush()
        await self.changelog.record(actor_id=actor_id, entity_type="portfolio", entity_id=portfolio.id, action="create", detail=name)
        await self.session.commit()
        return await self._portfolio_response(portfolio)

    async def update_portfolio(self, actor_id: int, portfolio_id: int, name: str | None, description: str | None, icon_url: str | None = None) -> AdminPortfolioResponse:
        result = await self.session.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
        portfolio = result.scalar_one_or_none()
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        if name is not None:
            portfolio.name = name
        if description is not None:
            portfolio.description = description.strip() or None   # "" clears it
        if icon_url is not None:
            portfolio.icon_url = icon_url or None
        await self.session.flush()
        await self.changelog.record(actor_id=actor_id, entity_type="portfolio", entity_id=portfolio_id, action="update")
        await self.session.commit()
        return await self._portfolio_response(portfolio)

    async def delete_portfolio(self, actor_id: int, portfolio_id: int) -> None:
        from sqlalchemy import delete as sa_delete, update as sa_update
        from app.models.PortfolioModel import UserPortfolio
        from app.models.TradeModel import RebalanceEvent, RebalanceEventStatus

        result = await self.session.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
        portfolio = result.scalar_one_or_none()
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        # Followers' copies hold their position books and history (what the app can sell
        # for them later); deleting the portfolio would erase them with it.
        followed = (await self.session.execute(
            select(func.count(UserPortfolio.id)).where(UserPortfolio.portfolio_id == portfolio_id)
        )).scalar_one()
        if followed:
            raise ConflictError(
                "People have followed this portfolio, so it can't be deleted (that would erase their records). "
                "Make it private instead."
            )
        await self.session.execute(
            sa_update(RebalanceEvent)
            .where(RebalanceEvent.portfolio_id == portfolio_id, RebalanceEvent.status == RebalanceEventStatus.pending_confirmation)
            .values(status=RebalanceEventStatus.expired)
        )
        await self.session.execute(sa_delete(PortfolioHolding).where(PortfolioHolding.portfolio_id == portfolio_id))
        await self.session.execute(sa_delete(UserPortfolio).where(UserPortfolio.portfolio_id == portfolio_id))
        await self.session.execute(sa_delete(Portfolio).where(Portfolio.id == portfolio_id))
        await self.changelog.record(actor_id=actor_id, entity_type="portfolio", entity_id=portfolio_id, action="delete", detail=portfolio.name)
        await self.session.commit()

    async def update_holdings(self, actor_id: int, portfolio_id: int, holdings: list[dict]) -> AdminPortfolioResponse:
        total = sum(Decimal(str(h["target_pct"])) for h in holdings)
        if abs(total - Decimal("100")) > Decimal("0.01"):
            raise BadRequestError(f"Holdings must sum to 100.00, got {total}")
        result = await self.session.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
        portfolio = result.scalar_one_or_none()
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        old_holdings = await self.portfolio_db.find_holdings(portfolio_id)
        # Capture the map before the session commit to avoid ORM detachment issues
        old_holdings_map = {h.ticker: h.target_pct for h in old_holdings}
        await self.portfolio_db.record_holding_history(portfolio_id, old_holdings, holdings, actor_id)
        await self.portfolio_db.replace_holdings(portfolio_id, holdings)
        await self.changelog.record(actor_id=actor_id, entity_type="portfolio", entity_id=portfolio_id, action="update_holdings")
        await self.session.commit()
        from app.services.RebalanceService import RebalanceService
        try:
            await RebalanceService(self.session).trigger_rebalance(portfolio_id, actor_id, old_holdings_map=old_holdings_map)
        except Exception:
            logger.exception(
                "Failed to trigger rebalance after holdings update for portfolio %s", portfolio_id
            )

        return await self._portfolio_response(portfolio)

    async def toggle_portfolio_active(self, actor_id: int, portfolio_id: int) -> AdminPortfolioResponse:
        result = await self.session.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
        portfolio = result.scalar_one_or_none()
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        portfolio.is_active = not portfolio.is_active
        await self.session.flush()
        await self.changelog.record(actor_id=actor_id, entity_type="portfolio", entity_id=portfolio_id, action="toggle", detail=f"is_active={portfolio.is_active}")
        await self.session.commit()
        return await self._portfolio_response(portfolio)

    async def remove_user_from_portfolio(self, actor_id: int, portfolio_id: int, user_id: int) -> None:
        existing = await self.portfolio_db.find_user_portfolio(user_id, portfolio_id)
        if existing is None:
            raise NotFoundError("User is not a member of this portfolio")
        from app.services.OrderGateway import cancel_open_orders
        await self.portfolio_db.set_user_portfolio_left_at(user_id, portfolio_id)
        await cancel_open_orders(self.session, user_id, portfolio_id)
        await self.changelog.record(actor_id=actor_id, entity_type="user_portfolio", entity_id=portfolio_id, action="remove_user", detail=f"user_id={user_id}")
        await self.session.commit()

    async def list_portfolios(self, page: int, page_size: int) -> PaginatedAdminPortfoliosResponse:
        rows, total = await self.admin_db.find_all_portfolios(page, page_size)
        portfolios = [
            await self._portfolio_response(row["portfolio"], row["user_count"], row["total_invested"])
            for row in rows
        ]
        return PaginatedAdminPortfoliosResponse(portfolios=portfolios, total=total, page=page, page_size=page_size)

    async def get_portfolio(self, portfolio_id: int) -> AdminPortfolioResponse:
        result = await self.session.execute(select(Portfolio).where(Portfolio.id == portfolio_id))
        portfolio = result.scalar_one_or_none()
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        stats = await self.admin_db.find_portfolio_stats(portfolio_id)
        return await self._portfolio_response(portfolio, stats["user_count"], stats["total_invested"])

    async def get_change_log(self, page: int, page_size: int) -> dict:
        entries, total = await self.admin_db.find_change_log(page, page_size)
        return {"entries": entries, "total": total, "page": page, "page_size": page_size}

    async def get_error_logs(self, page: int, page_size: int) -> dict:
        logs, total = await self.admin_db.find_error_logs(page, page_size)
        return {"logs": logs, "total": total, "page": page, "page_size": page_size}

    async def get_revenue(self) -> dict:
        return await self.admin_db.get_revenue_metrics()

    async def get_user_billing_history(self, user_id: int, page: int, page_size: int) -> dict:
        from app.controllers.SubscriptionDbContext import SubscriptionDbContext
        from app.schemas.Subscription import AdminBillingEventResponse, AdminBillingHistoryResponse
        user = await self.user_db.find_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found")
        events, total = await SubscriptionDbContext(self.session).get_billing_history(user_id, page, page_size)
        return AdminBillingHistoryResponse(
            events=[AdminBillingEventResponse.model_validate(e) for e in events],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def cancel_user_subscription(self, actor_id: int, user_id: int) -> dict:
        from app.controllers.SubscriptionDbContext import SubscriptionDbContext
        from app.models.SubscriptionModel import SubscriptionStatus
        from app.models.SubscriptionBillingEventModel import BillingEventType

        user = await self.user_db.find_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found")

        sub_db = SubscriptionDbContext(self.session)
        sub = await sub_db.find_active_for_user(user_id)
        if sub is None:
            raise NotFoundError("No active subscription found for this user")

        # A Google subscription is cancelled at Google too, or it would keep billing.
        from app.services.SubscriptionService import SubscriptionService
        await SubscriptionService(self.session).cancel_at_store(sub)

        sub.status = SubscriptionStatus.cancelled
        sub.cancelled_at = datetime.now(timezone.utc)
        await self.session.flush()

        await sub_db.insert_billing_event(
            user_id=user_id,
            subscription_id=sub.id,
            event_type=BillingEventType.cancellation,
            amount=sub.amount_paid,
            currency=sub.currency,
            apple_transaction_id=sub.apple_transaction_id,
            store=sub.store,
            google_order_id=sub.google_order_id,
        )

        await self.changelog.record(
            actor_id=actor_id,
            entity_type="subscription",
            entity_id=sub.id,
            action="cancel",
            detail=f"Admin cancelled subscription for user {user_id}",
        )
        await self.session.commit()

        store = getattr(sub.store, "value", sub.store)
        if store == "apple":
            message = ("Subscription cancelled here. Apple keeps billing until the user cancels "
                       "in their Apple subscription settings.")
        elif store == "google":
            message = "Subscription cancelled here and at Google Play."
        else:
            message = "Subscription cancelled."
        return {
            "message": message,
            "store": store,
            "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
        }