"""Admin-adjustable values kept in app_settings (key/value)."""
from decimal import Decimal, InvalidOperation

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.CongressModel import AppSetting

MIN_INVESTMENT_KEY = "min_investment"
DEFAULT_MIN_INVESTMENT = Decimal("100.00")
# Smallest add or withdrawal: below this most of it would be eaten by order minimums.
MIN_CHANGE = Decimal("10.00")


async def min_investment(session: AsyncSession) -> Decimal:
    row = await session.get(AppSetting, MIN_INVESTMENT_KEY)
    try:
        value = Decimal(row.value) if row and row.value else DEFAULT_MIN_INVESTMENT
    except InvalidOperation:
        value = DEFAULT_MIN_INVESTMENT
    return value.quantize(Decimal("0.01")) if value > 0 else DEFAULT_MIN_INVESTMENT


async def set_min_investment(session: AsyncSession, value: Decimal) -> None:
    value = value.quantize(Decimal("0.01"))
    row = await session.get(AppSetting, MIN_INVESTMENT_KEY)
    if row is None:
        session.add(AppSetting(key=MIN_INVESTMENT_KEY, value=str(value)))
    else:
        row.value = str(value)
    await session.flush()
