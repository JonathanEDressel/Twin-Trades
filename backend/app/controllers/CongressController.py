"""Public congress data the app shows: member portraits (served by us, never hot-linked)."""
import re

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.CongressDbContext import CongressDbContext
from app.helper.Database import get_session
from app.helper.ErrorHandler import NotFoundError
from app.middleware.RateLimiters import api_limiter

router = APIRouter(prefix="/congress", tags=["congress"])
BIOGUIDE_RE = re.compile(r"^[A-Z]\d{6}$")


@router.get("/photos/{bioguide_id}")
@api_limiter
async def photo(request: Request, bioguide_id: str, session: AsyncSession = Depends(get_session)):
    """An official portrait (public domain). Stored only after checking it is a small JPEG."""
    if not BIOGUIDE_RE.match(bioguide_id):
        raise NotFoundError("Not found")
    data = await CongressDbContext(session).photo(bioguide_id)
    if data is None:
        raise NotFoundError("Not found")
    return Response(content=data, media_type="image/jpeg", headers={
        "Cache-Control": "public, max-age=86400",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'",
    })
