from decimal import Decimal
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.UserDbContext import UserDbContext
from app.controllers.BrokerageDbContext import BrokerageDbContext
from app.brokerages.snaptrade.Client import SnapTradeClient
from app.services.DataKeyService import DataKeyService, SNAPTRADE_SECRET
from app.helper.Config import settings
from app.helper.ErrorHandler import NotFoundError, BadRequestError
from app.models.BrokerageModel import BrokerageConnection

SNAPTRADE_SLUG = "snaptrade"


class SnapTradeService:
    """SnapTrade connection orchestration (registration, hosted portal, account
    sync, balances, positions). Trade execution lives in TradeService via the
    SnapTradeAdapter; this service never places orders.
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.user_db = UserDbContext(session)
        self.brokerage_db = BrokerageDbContext(session)
        self.client = SnapTradeClient()
        self.keys = DataKeyService(session)

    async def ensure_registered(self, user) -> tuple[str, str]:
        """Return (snaptrade_user_id, decrypted_secret), registering on first use."""
        if user.snaptrade_user_id and user.snaptrade_user_secret_enc:
            secret = await self.keys.unseal(user.id, SNAPTRADE_SECRET, user.snaptrade_user_secret_enc)
            return user.snaptrade_user_id, secret

        result = await self.client.register_user(str(user.id))
        secret_enc = await self.keys.seal(user.id, SNAPTRADE_SECRET, result["user_secret"])
        await self.user_db.set_snaptrade_credentials(user.id, result["user_id"], secret_enc)
        await self.session.commit()
        # keep the in-memory user consistent for the rest of the request
        user.snaptrade_user_id = result["user_id"]
        user.snaptrade_user_secret_enc = secret_enc
        return result["user_id"], result["user_secret"]

    async def get_connection_portal(self, user) -> dict:
        """Generate a fresh, short-lived hosted Connection Portal URL."""
        snap_user_id, secret = await self.ensure_registered(user)
        url = await self.client.login_portal_url(snap_user_id, secret, settings.SNAPTRADE_REDIRECT_URI)
        return {"portal_url": url}

    async def enable_trading_portal(self, user, connection_id: int) -> dict:
        """A portal link that re-authorises a read-only login with trading access. For
        Robinhood this is SnapTrade's Agentic Trading connection (no password shared)."""
        conn = await self._owned_connection(user, connection_id)
        if conn.brokerage_slug != SNAPTRADE_SLUG or not conn.brokerage_authorization_id:
            raise BadRequestError("This account can't be reconnected here")
        snap_user_id, secret = await self.ensure_registered(user)
        url = await self.client.login_portal_url(snap_user_id, secret, settings.SNAPTRADE_REDIRECT_URI,
                                                 connection_type="trade", reconnect=conn.brokerage_authorization_id)
        return {"portal_url": url}

    async def sync_accounts(self, user) -> list[BrokerageConnection]:
        """Pull all SnapTrade-connected accounts and upsert them locally.

        Supports multiple brokerage accounts per user — every account returned by
        SnapTrade becomes its own connection row.
        """
        snap_user_id, secret = await self.ensure_registered(user)
        accounts = await self.client.list_accounts(snap_user_id, secret)
        for acct in accounts:
            if not acct.get("snaptrade_account_id"):
                continue
            await self.brokerage_db.upsert_snaptrade_account(
                user_id=user.id,
                account_id=acct["snaptrade_account_id"],
                brokerage_name=acct.get("brokerage_name"),
                account_name=acct.get("account_name"),
                account_number_masked=acct.get("account_number_masked"),
                brokerage_authorization_id=acct.get("brokerage_authorization_id"),
                can_trade=acct.get("can_trade"),
            )
        await self.session.commit()
        return await self.brokerage_db.find_by_user(user.id)

    async def _owned_connection(self, user, connection_id: int) -> BrokerageConnection:
        conn = await self.brokerage_db.find_by_id_for_user(connection_id, user.id)
        if conn is None:
            raise NotFoundError("Brokerage connection not found")
        return conn

    async def get_balance(self, user, connection_id: int) -> Decimal:
        """Live available cash for a connection. Never cached (Feature #8)."""
        conn = await self._owned_connection(user, connection_id)
        snap_user_id, secret = await self.ensure_registered(user)
        if not conn.account_id:
            raise BadRequestError("Connection has no SnapTrade account id")
        return await self.client.get_balance(snap_user_id, secret, conn.account_id)

    async def get_positions(self, user, connection_id: int) -> list[dict]:
        conn = await self._owned_connection(user, connection_id)
        snap_user_id, secret = await self.ensure_registered(user)
        if not conn.account_id:
            raise BadRequestError("Connection has no SnapTrade account id")
        positions = await self.client.get_positions(snap_user_id, secret, conn.account_id)
        await self.brokerage_db.replace_position_cache(user.id, conn.id, conn.account_id, positions)
        await self.session.commit()
        return positions
