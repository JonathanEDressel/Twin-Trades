from sqlalchemy.ext.asyncio import AsyncSession
from app.controllers.AdminDbContext import AdminDbContext
from app.helper.Logger import logger


class ChangeLogService:
    """The admin audit trail. Every admin write records who did what, in the same
    transaction as the change, before it commits.

    Fails closed: if the entry can't be written, the error propagates and the
    action is rolled back with it, so nothing changes without a record. `detail`
    must never hold passwords, tokens, emails or other personal data.
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.admin_db = AdminDbContext(session)

    async def record(self, actor_id: int | None, entity_type: str, entity_id: int | None, action: str, detail: str | None = None) -> None:
        try:
            await self.admin_db.insert_change_log(actor_id, entity_type, entity_id, action, detail)
        except Exception as e:
            logger.error("change_log_write_failed", error=type(e).__name__, entity_type=entity_type, action=action)
            raise
