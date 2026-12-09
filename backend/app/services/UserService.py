from decimal import Decimal
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.UserDbContext import UserDbContext
from app.controllers.AuthDbContext import AuthDbContext
from app.models.UserModel import User
from app.schemas.User import UserUpdatePayload
from app.helper.ErrorHandler import NotFoundError, BadRequestError

class UserService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.user_db = UserDbContext(session)
        self.auth_db = AuthDbContext(session)

    async def get_by_id(self, user_id: int) -> User:
        user = await self.user_db.find_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found")
        return user

    async def update_self(self, user_id: int, payload: UserUpdatePayload) -> User:
        if payload.avatar_url is not None and not payload.avatar_url.startswith("https://"):
            raise BadRequestError("avatar_url must be an https:// URL")

        updates = payload.model_dump(exclude_none=True)
        if "phone_number" in updates:
            from app.services.DataKeyService import DataKeyService, PHONE_NUMBER
            updates["phone_number"] = await DataKeyService(self.session).seal(
                user_id, PHONE_NUMBER, updates["phone_number"]
            )
        user = await self.user_db.update_by_id(user_id, **updates)
        if user is None:
            raise NotFoundError("User not found")

        await self.session.commit()
        return user

    MAX_PER_ORDER_LIMIT = Decimal("100000.00")
    MAX_DAILY_LIMIT = Decimal("250000.00")

    @staticmethod
    def trading_settings(user):
        from app.schemas.TradeBatch import TradingSettingsResponse
        return TradingSettingsResponse(
            live_trading_enabled=bool(user.live_trading_enabled),
            sim_trading_enabled=bool(user.sim_trading_enabled),
            per_order_limit=user.per_order_limit,
            daily_limit=user.daily_limit,
            max_per_order_limit=UserService.MAX_PER_ORDER_LIMIT,
            max_daily_limit=UserService.MAX_DAILY_LIMIT,
        )

    async def update_trading_settings(self, user, payload):
        from app.services.ChangeLogService import ChangeLogService
        per_order = payload.per_order_limit if payload.per_order_limit is not None else Decimal(user.per_order_limit)
        daily = payload.daily_limit if payload.daily_limit is not None else Decimal(user.daily_limit)
        if per_order > self.MAX_PER_ORDER_LIMIT:
            raise BadRequestError(f"The per-order limit can be at most ${self.MAX_PER_ORDER_LIMIT:,.0f}")
        if daily > self.MAX_DAILY_LIMIT:
            raise BadRequestError(f"The daily limit can be at most ${self.MAX_DAILY_LIMIT:,.0f}")
        if per_order > daily:
            raise BadRequestError("The per-order limit can't be higher than the daily limit")
        updates = {"per_order_limit": per_order, "daily_limit": daily}
        if payload.live_trading_enabled is not None:
            updates["live_trading_enabled"] = payload.live_trading_enabled
        updated = await self.user_db.update_by_id(user.id, **updates)
        await ChangeLogService(self.session).record(
            actor_id=user.id, entity_type="user", entity_id=user.id, action="trading_settings",
            detail=f"live_trading={updated.live_trading_enabled}; per_order={per_order}; daily={daily}",
        )
        await self.session.commit()
        return self.trading_settings(updated)

    async def delete_self(self, user_id: int) -> None:
        await self.user_db.update_by_id(
            user_id,
            deleted_at=datetime.now(timezone.utc),
            is_active=False,
        )
        await self.auth_db.revoke_all_refresh_tokens(user_id)
        from app.services.OrderGateway import cancel_open_orders
        await cancel_open_orders(self.session, user_id, reason="account_closed")
        await self.session.commit()
