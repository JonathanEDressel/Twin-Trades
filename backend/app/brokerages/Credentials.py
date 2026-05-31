from sqlalchemy.ext.asyncio import AsyncSession
from app.brokerages.Base import BrokerageCreds
from app.controllers.UserDbContext import UserDbContext
from app.models.BrokerageModel import BrokerageConnection


async def build_creds(session: AsyncSession, connection: BrokerageConnection) -> BrokerageCreds:
    """Resolve the credentials an adapter needs from a connection + its owner.

    The SnapTrade secret is a single source of truth on the user, so it is read
    here rather than duplicated onto each connection row.
    """
    user = await UserDbContext(session).find_by_id(connection.user_id)
    return BrokerageCreds(
        access_token_enc=connection.access_token_enc,
        account_id=connection.account_id,
        snaptrade_user_id=user.snaptrade_user_id if user else None,
        snaptrade_user_secret_enc=user.snaptrade_user_secret_enc if user else None,
    )
