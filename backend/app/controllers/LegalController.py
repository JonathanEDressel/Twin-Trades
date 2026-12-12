"""Public legal pages the app stores require: the privacy policy and how to delete an
account (Google Play asks for a web page, reachable without the app). Static HTML,
no scripts, no sign-in."""
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader

from app.helper.Config import settings
from app.middleware.RateLimiters import api_limiter

router = APIRouter(prefix="/legal", tags=["legal"])

_TEMPLATE_DIR = Path(__file__).parent.parent / "templates" / "legal"
_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "public, max-age=3600",
}


@lru_cache(maxsize=1)
def _env() -> Environment:
    return Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=True)


def _page(name: str) -> HTMLResponse:
    html = _env().get_template(name).render(
        company=settings.COMPANY_LEGAL_NAME,
        contact=settings.PRIVACY_CONTACT_EMAIL,
        app_name="Twin Trades",
    )
    return HTMLResponse(html, headers=_HEADERS)


@router.get("/privacy", response_class=HTMLResponse)
@api_limiter
async def privacy(request: Request):
    return _page("privacy.html")


@router.get("/delete-account", response_class=HTMLResponse)
@api_limiter
async def delete_account(request: Request):
    return _page("delete_account.html")
