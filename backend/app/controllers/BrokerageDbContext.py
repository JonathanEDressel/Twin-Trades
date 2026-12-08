from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, desc, delete
from datetime import datetime, timezone
from app.models.BrokerageModel import BrokerageConnection, BrokeragePositionCache


class BrokerageDbContext:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def find_by_user(self, user_id: int) -> list[BrokerageConnection]:
        result = await self.session.execute(
            select(BrokerageConnection)
            .where(BrokerageConnection.user_id == user_id, BrokerageConnection.is_active == True)
            .order_by(desc(BrokerageConnection.created_at))
        )
        return list(result.scalars().all())

    async def find_by_id(self, connection_id: int) -> BrokerageConnection | None:
        result = await self.session.execute(
            select(BrokerageConnection)
            .where(BrokerageConnection.id == connection_id, BrokerageConnection.is_active == True)
        )
        return result.scalar_one_or_none()

    async def insert(self, user_id: int, brokerage_slug: str, access_token_enc: str, refresh_token_enc: str | None, token_expires_at: datetime | None, account_id: str | None) -> BrokerageConnection:
        conn = BrokerageConnection(
            user_id=user_id,
            brokerage_slug=brokerage_slug,
            access_token_enc=access_token_enc,
            refresh_token_enc=refresh_token_enc,
            token_expires_at=token_expires_at,
            account_id=account_id,
        )
        self.session.add(conn)
        await self.session.flush()
        return conn

    async def update_tokens(self, connection_id: int, access_token_enc: str, refresh_token_enc: str | None, token_expires_at: datetime | None) -> None:
        values: dict = {"access_token_enc": access_token_enc}
        if refresh_token_enc is not None:
            values["refresh_token_enc"] = refresh_token_enc
        if token_expires_at is not None:
            values["token_expires_at"] = token_expires_at
        await self.session.execute(
            update(BrokerageConnection)
            .where(BrokerageConnection.id == connection_id)
            .values(**values)
        )

    async def find_by_id_for_user(self, connection_id: int, user_id: int) -> BrokerageConnection | None:
        """Return the connection only if it is active and belongs to the given user."""
        result = await self.session.execute(
            select(BrokerageConnection)
            .where(
                BrokerageConnection.id == connection_id,
                BrokerageConnection.user_id == user_id,
                BrokerageConnection.is_active == True,
            )
        )
        return result.scalar_one_or_none()

    async def deactivate(self, connection_id: int) -> None:
        """The user disconnected: switch the row off for good (see upsert_snaptrade_account)."""
        from datetime import timezone
        await self.session.execute(
            update(BrokerageConnection)
            .where(BrokerageConnection.id == connection_id)
            .values(is_active=False, revoked_at=datetime.now(timezone.utc))
        )

    async def count_active_with_authorization(self, user_id: int, authorization_id: str, excluding_id: int) -> int:
        from sqlalchemy import func
        return (await self.session.execute(
            select(func.count(BrokerageConnection.id)).where(
                BrokerageConnection.user_id == user_id,
                BrokerageConnection.brokerage_authorization_id == authorization_id,
                BrokerageConnection.is_active == True,
                BrokerageConnection.id != excluding_id,
            )
        )).scalar_one()

    # ── SnapTrade ────────────────────────────────────────────────────────────

    async def find_by_account(self, user_id: int, account_id: str, brokerage_slug: str) -> BrokerageConnection | None:
        result = await self.session.execute(
            select(BrokerageConnection).where(
                BrokerageConnection.user_id == user_id,
                BrokerageConnection.account_id == account_id,
                BrokerageConnection.brokerage_slug == brokerage_slug,
            )
        )
        return result.scalar_one_or_none()

    async def upsert_snaptrade_account(
        self,
        user_id: int,
        account_id: str,
        brokerage_name: str | None,
        account_name: str | None,
        account_number_masked: str | None,
        brokerage_authorization_id: str | None = None,
        can_trade: bool | None = None,
    ) -> BrokerageConnection | None:
        """Insert or refresh a SnapTrade-connected brokerage account for a user.

        A row the user disconnected stays off. It comes back only when the
        account shows up under a *different* brokerage authorization, which
        means the user connected it again through the portal. Returns None
        for a row that stays off.
        """
        from app.helper.Security import Security
        account_number_masked = Security.mask_account_number(account_number_masked)
        existing = await self.find_by_account(user_id, account_id, "snaptrade")
        if existing is not None:
            if existing.revoked_at is not None:
                reconnected = (
                    brokerage_authorization_id is not None
                    and existing.brokerage_authorization_id is not None
                    and brokerage_authorization_id != existing.brokerage_authorization_id
                )
                if not reconnected:
                    if existing.brokerage_authorization_id is None and brokerage_authorization_id:
                        existing.brokerage_authorization_id = brokerage_authorization_id
                        await self.session.flush()
                    return None
                existing.revoked_at = None
            existing.brokerage_name = brokerage_name
            existing.account_name = account_name
            existing.account_number_masked = account_number_masked
            if brokerage_authorization_id:
                existing.brokerage_authorization_id = brokerage_authorization_id
            if can_trade is not None:
                existing.can_trade = can_trade
            existing.is_active = True
            await self.session.flush()
            return existing
        conn = BrokerageConnection(
            user_id=user_id,
            brokerage_slug="snaptrade",
            account_id=account_id,
            brokerage_name=brokerage_name,
            account_name=account_name,
            account_number_masked=account_number_masked,
            brokerage_authorization_id=brokerage_authorization_id,
            can_trade=can_trade,
        )
        self.session.add(conn)
        await self.session.flush()
        return conn

    async def replace_position_cache(
        self, user_id: int, connection_id: int, account_id: str | None, positions: list[dict]
    ) -> None:
        await self.session.execute(
            delete(BrokeragePositionCache).where(
                BrokeragePositionCache.brokerage_connection_id == connection_id
            )
        )
        now = datetime.now(timezone.utc)
        for pos in positions:
            self.session.add(BrokeragePositionCache(
                user_id=user_id,
                brokerage_connection_id=connection_id,
                snaptrade_account_id=account_id,
                ticker=str(pos["ticker"]),
                quantity=pos.get("quantity") or 0,
                market_value=pos.get("market_value") or 0,
                last_synced_at=now,
            ))
        await self.session.flush()
