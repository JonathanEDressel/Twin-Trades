"""Company logos by ticker (served by us, never hot-linked)."""
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Database import get_session
from app.helper.ErrorHandler import NotFoundError
from app.middleware.RateLimiters import logo_limiter
from app.services.TickerLogoService import TickerLogoService

router = APIRouter(prefix="/tickers", tags=["tickers"])


@router.get("/{symbol}/logo")
@logo_limiter
async def logo(request: Request, symbol: str, session: AsyncSession = Depends(get_session)):
    """The company's logo (PNG, JPEG or WebP, checked by its bytes). 404 when there is none:
    the app then shows the ticker's letters instead."""
    found = await TickerLogoService(session).logo(symbol)
    if found is None:
        raise NotFoundError("Not found")
    data, content_type = found
    return Response(content=data, media_type=content_type, headers={
        "Cache-Control": "public, max-age=604800",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'",
    })
