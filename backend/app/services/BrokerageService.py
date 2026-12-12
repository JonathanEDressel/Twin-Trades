from datetime import datetime, timedelta, timezone
import secrets
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.controllers.BrokerageDbContext import BrokerageDbContext
from app.brokerages.Factory import BrokerageFactory
from app.brokerages.Credentials import build_creds
from app.helper.Security import Security, OAUTH_STATE_EXPIRE_MINUTES
from app.controllers.AuthDbContext import AuthDbContext
from app.helper.ErrorHandler import AppError, NotFoundError, ForbiddenError, BadRequestError, UnauthorizedError
from app.helper.Logger import logger
from app.models.BrokerageModel import BrokerageConnection
from app.services.DataKeyService import DataKeyService, ACCESS_TOKEN, REFRESH_TOKEN


class SimAccountExists(AppError):
    def __init__(self):
        super().__init__(409, "You already have a simulated account. Disconnect it before linking another.",
                         code="SIM_ACCOUNT_EXISTS")


class BrokerageService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.brokerage_db = BrokerageDbContext(session)
        self.keys = DataKeyService(session)

    async def list_connections(self, user_id: int) -> list[BrokerageConnection]:
        return await self.brokerage_db.find_by_user(user_id)

    async def initiate_oauth(self, user, brokerage_slug: str) -> dict:
        adapter = BrokerageFactory.get(brokerage_slug)
        if brokerage_slug not in BrokerageFactory.list_available(user):
            raise BadRequestError(f"Brokerage '{brokerage_slug}' is not available for connection")
        if adapter.IS_SIMULATED:
            existing = await self.brokerage_db.latest_for_slug(user.id, brokerage_slug)
            if existing is not None and existing.is_active:
                raise SimAccountExists()
        # A random, single-use state bound to this user and brokerage (CSRF
        # protection for the OAuth redirect). Only its hash is stored.
        state = Security.new_opaque_token()
        await AuthDbContext(self.session).insert_oauth_state(
            user.id,
            brokerage_slug,
            Security.hash_opaque_token(state),
            datetime.now(timezone.utc) + timedelta(minutes=OAUTH_STATE_EXPIRE_MINUTES),
        )
        await self.session.commit()
        auth_url = adapter.get_auth_url(state)
        return {"auth_url": auth_url, "state": state}

    async def handle_oauth_callback(self, user_id: int, brokerage_slug: str, code: str, state: str) -> BrokerageConnection:
        consumed = await AuthDbContext(self.session).consume_oauth_state(
            user_id, brokerage_slug, Security.hash_opaque_token(state),
        )
        if not consumed:
            raise BadRequestError("Invalid or expired OAuth state")
        await self.session.commit()

        adapter = BrokerageFactory.get(brokerage_slug)
        # One simulated account per user: a linked one is kept as is, a disconnected
        # one is linked again, and only a user without any gets a new one.
        existing = None
        if adapter.IS_SIMULATED:
            existing = await self.brokerage_db.latest_for_slug(user_id, brokerage_slug)
            if existing is not None and existing.is_active:
                return existing

        token_data = await adapter.exchange_code(code)

        access_token_enc = await self.keys.seal(user_id, ACCESS_TOKEN, token_data["access_token"])
        refresh_token_enc = await self.keys.seal_optional(user_id, REFRESH_TOKEN, token_data.get("refresh_token") or None)
        expires_at = (
            datetime.now(timezone.utc) + timedelta(seconds=token_data["expires_in"])
            if token_data.get("expires_in")
            else None
        )

        if existing is not None:
            existing.access_token_enc = access_token_enc
            existing.refresh_token_enc = refresh_token_enc
            existing.token_expires_at = expires_at
            existing.is_active = True
            existing.revoked_at = None
            await self.session.commit()
            return existing

        account_id = token_data.get("account_id")
        if adapter.IS_SIMULATED:
            # Fixed per user, so the (user, brokerage, account) unique key refuses a
            # second simulated account even when two links finish at once.
            account_id = f"SIM-U{user_id}"
        conn = await self.brokerage_db.insert(
            user_id=user_id,
            brokerage_slug=brokerage_slug,
            access_token_enc=access_token_enc,
            refresh_token_enc=refresh_token_enc,
            token_expires_at=expires_at,
            account_id=account_id,
        )
        await self.session.commit()
        return conn

    async def rename(self, user_id: int, connection_id: int, nickname: str | None) -> BrokerageConnection:
        """Set or clear the user's nickname for one of their linked accounts (display only)."""
        connection = await self.brokerage_db.find_by_id(connection_id)
        if connection is None or connection.user_id != user_id or connection.revoked_at is not None:
            raise NotFoundError("Brokerage connection not found")
        if nickname:
            # Two accounts with one name would look the same in an order review.
            others = await self.brokerage_db.find_by_user(user_id)
            if any(c.id != connection.id and c.revoked_at is None and (c.nickname or "").casefold() == nickname.casefold()
                   for c in others):
                raise AppError(409, f"Another account is already called {nickname}.", code="NICKNAME_TAKEN")
        connection.nickname = nickname
        await self.session.commit()
        await self.session.refresh(connection)
        return connection

    async def disconnect(self, user_id: int, connection_id: int) -> None:
        connection = await self.brokerage_db.find_by_id(connection_id)
        # Someone else's connection looks exactly like a missing one.
        if connection is None or connection.user_id != user_id or connection.revoked_at is not None:
            raise NotFoundError("Brokerage connection not found")
        try:
            adapter = BrokerageFactory.get(connection.brokerage_slug)
            creds = await build_creds(self.session, connection)
            await adapter.revoke(creds)
        except Exception as e:
            logger.warning("token_revocation_failed", connection_id=connection_id, error=type(e).__name__)
        await self.brokerage_db.deactivate(connection_id)
        connection.direct_login_enc = None      # a direct login is deleted, not just switched off
        await self.session.commit()

    async def refresh_expiring_tokens(self) -> int:
        threshold = datetime.now(timezone.utc) + timedelta(hours=1)
        result = await self.session.execute(
            select(BrokerageConnection).where(
                BrokerageConnection.is_active == True,
                BrokerageConnection.revoked_at.is_(None),
                BrokerageConnection.token_expires_at <= threshold,
                BrokerageConnection.refresh_token_enc.is_not(None),
            )
        )
        connections = list(result.scalars().all())
        refreshed = 0
        for conn in connections:
            try:
                adapter = BrokerageFactory.get(conn.brokerage_slug)
                refresh_token = await self.keys.unseal(conn.user_id, REFRESH_TOKEN, conn.refresh_token_enc)
                token_data = await adapter.refresh_token(refresh_token)
                new_access_enc = await self.keys.seal(conn.user_id, ACCESS_TOKEN, token_data["access_token"])
                new_refresh_enc = await self.keys.seal_optional(
                    conn.user_id, REFRESH_TOKEN, token_data.get("refresh_token") or None
                )
                new_expires_at = (
                    datetime.now(timezone.utc) + timedelta(seconds=token_data["expires_in"])
                    if token_data.get("expires_in")
                    else None
                )
                await self.brokerage_db.update_tokens(conn.id, new_access_enc, new_refresh_enc, new_expires_at)
                refreshed += 1
            except Exception as e:
                logger.warning("token_refresh_failed", connection_id=conn.id, error=type(e).__name__)
        await self.session.commit()
        return refreshed
