from sqlalchemy.ext.asyncio import AsyncSession
from app.brokerages.Base import BrokerageCreds
from app.models.BrokerageModel import BrokerageConnection
from app.services.DataKeyService import DataKeyService, ACCESS_TOKEN


async def build_creds(session: AsyncSession, connection: BrokerageConnection, direct=None) -> BrokerageCreds:
    """Resolve the credentials an adapter needs from a connection.

    OAuth tokens are decrypted here with the owner's data key, so adapters never touch
    keys. Direct (user-present) brokerages get the batch's open session instead.
    """
    keys = DataKeyService(session)
    return BrokerageCreds(
        access_token=await keys.unseal_optional(connection.user_id, ACCESS_TOKEN, connection.access_token_enc),
        account_id=connection.account_id,
        direct=direct,
    )
