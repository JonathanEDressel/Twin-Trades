import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.congress.Common import SourceError
from app.helper.Config import settings
from app.helper.Logger import logger
from app.models.TickerLogoModel import TickerLogo
from app.prices.Logos import SYMBOL_RE, get_logo_provider

# A ticker without a logo is asked about again after this long (new listings, renames).
RECHECK_MISSING = timedelta(days=30)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class TickerLogoService:
    def __init__(self, session: AsyncSession, provider=None):
        self.session = session
        self.provider = provider if provider is not None else get_logo_provider(settings)

    async def logo(self, symbol: str) -> Optional[Tuple[bytes, str]]:
        """(image bytes, content type), or None when there is no logo (the app shows a monogram)."""
        symbol = (symbol or "").upper()
        if not SYMBOL_RE.match(symbol):
            return None
        row = await self.session.get(TickerLogo, symbol)
        if row is not None and row.status == "ok" and row.data:
            return row.data, row.content_type or "image/png"
        fresh = row is not None and datetime.now(timezone.utc) - _aware(row.fetched_at) < RECHECK_MISSING
        if fresh or self.provider is None:
            return None
        # Hand the connection back while waiting on the provider (up to its timeout): a slow
        # provider and a screen of logos must not tie up the pool.
        await self.session.rollback()
        try:
            status, data, content_type = await asyncio.to_thread(self.provider.fetch, symbol)
        except SourceError as e:
            # Try again on a later request; nothing is cached for a failed fetch.
            logger.warning("ticker_logo_fetch_failed", provider=self.provider.name, error=str(e)[:80])
            return None
        await self._save(symbol, status, data, content_type)
        return (data, content_type) if status == "ok" else None

    async def _save(self, symbol: str, status: str, data, content_type) -> None:
        now = datetime.now(timezone.utc)
        row = await self.session.get(TickerLogo, symbol)
        if row is None:
            self.session.add(TickerLogo(symbol=symbol, status=status, data=data,
                                        content_type=content_type, fetched_at=now))
        else:
            row.status, row.data, row.content_type, row.fetched_at = status, data, content_type, now
        try:
            await self.session.commit()
        except IntegrityError:
            # Another request stored the same ticker first; theirs is as good.
            await self.session.rollback()
