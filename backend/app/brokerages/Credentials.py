from sqlalchemy.ext.asyncio import AsyncSession
from app.brokerages.Base import BrokerageCreds
from app.controllers.UserDbContext import UserDbContext
from app.models.BrokerageModel import BrokerageConnection
from app.services.DataKeyService import DataKeyService, ACCESS_TOKEN, SNAPTRADE_SECRET


async def build_creds(session: AsyncSession, connection: BrokerageConnection, direct=None) -> BrokerageCreds:
    """Resolve the credentials an adapter needs from a connection + its owner.

    Secrets are decrypted here with the owner's data key, so adapters never
    touch keys. The SnapTrade secret is a single source of truth on the user,
    so it is read here rather than duplicated onto each connection row.
    """
    keys = DataKeyService(session)
    user = await UserDbContext(session).find_by_id(connection.user_id)
    return BrokerageCreds(
        access_token=await keys.unseal_optional(connection.user_id, ACCESS_TOKEN, connection.access_token_enc),
        account_id=connection.account_id,
        snaptrade_user_id=user.snaptrade_user_id if user else None,
        snaptrade_user_secret=(
            await keys.unseal_optional(user.id, SNAPTRADE_SECRET, user.snaptrade_user_secret_enc)
            if user else None
        ),
        direct=direct,
    )
