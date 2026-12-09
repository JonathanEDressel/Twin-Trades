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

    @staticmethod
    def trading_settings(user):
        from app.schemas.TradeBatch import TradingSettingsResponse
        return TradingSettingsResponse(
            live_trading_enabled=bool(user.live_trading_enabled),
            sim_trading_enabled=bool(user.sim_trading_enabled),
        )

    async def update_trading_settings(self, user, payload):
        """The live-trading switch (step-up). Simulated trading is an admin's call."""
        from app.services.ChangeLogService import ChangeLogService
        if payload.live_trading_enabled is None:
            return self.trading_settings(user)
        updated = await self.user_db.update_by_id(user.id, live_trading_enabled=payload.live_trading_enabled)
        await ChangeLogService(self.session).record(
            actor_id=user.id, entity_type="user", entity_id=user.id, action="trading_settings",
            detail=f"live_trading={updated.live_trading_enabled}",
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
