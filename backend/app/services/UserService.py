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
        """Live and simulated trading are both set by a site admin now (live is on for
        everyone by default). Sending the current value is a no-op; changing it is 403."""
        from app.helper.ErrorHandler import ForbiddenError
        if payload.live_trading_enabled is not None and payload.live_trading_enabled != bool(user.live_trading_enabled):
            raise ForbiddenError("Live trading is managed by Twin Trades. Contact support to change it.")
        return self.trading_settings(user)

    async def delete_self(self, user, current_password: str, ip: str | None = None,
                          user_agent: str | None = None) -> None:
        """Close the account once the current password is proven. A wrong password is a
        failed sign-in (it counts toward the lockout); a locked address is refused too."""
        from app.helper.Security import Security
        from app.services.AuthService import AuthService
        auth = AuthService(self.session)
        await auth.throttle(user)
        locked = await auth.account_locked(user, ip)
        if locked or not Security.verify_password(current_password, user.password_hash):
            await self.auth_db.insert_login_audit(user.id, ip, user_agent, False,
                                                  "locked" if locked else "bad_password_delete")
            await self.session.commit()
            raise BadRequestError("Password is incorrect")
        await self._close(user.id)

    async def _close(self, user_id: int) -> None:
        # Google Play subscriptions are stopped at Google first (an App Store one can
        # only be cancelled by the user); if Google can't be asked, nothing is deleted.
        from app.services.SubscriptionService import SubscriptionService
        await SubscriptionService(self.session).cancel_google_for_closing_account(user_id)
        await self.user_db.update_by_id(
            user_id,
            deleted_at=datetime.now(timezone.utc),
            is_active=False,
        )
        await self.auth_db.revoke_all_refresh_tokens(user_id)
        from app.services.OrderGateway import cancel_open_orders
        await cancel_open_orders(self.session, user_id, reason="account_closed")
        await self.session.commit()
