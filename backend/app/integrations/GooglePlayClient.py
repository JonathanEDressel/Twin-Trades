"""Google Play Developer API (androidpublisher v3) for purchase verification.

Only the calls Twin Trades needs: read a subscription (subscriptionsv2) or a one-time
product purchase, acknowledge either, and cancel a subscription. The service account
key stays on the server (GOOGLE_SERVICE_ACCOUNT_FILE); purchase tokens are never logged.
"""
import asyncio
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from app.helper.Config import settings
from app.helper.ErrorHandler import AppError, BadRequestError
from app.helper.Logger import logger

API_BASE = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications"
SCOPE = "https://www.googleapis.com/auth/androidpublisher"
TIMEOUT = httpx.Timeout(10.0)


class GooglePlayUnavailable(AppError):
    """Google couldn't be asked (not configured, network, 5xx). Retry later."""

    def __init__(self, msg: str = "Google Play can't be reached right now"):
        super().__init__(503, msg, code="GOOGLE_UNAVAILABLE")


_credentials = None
_credentials_lock = asyncio.Lock()


def configured() -> bool:
    return bool(settings.GOOGLE_PLAY_PACKAGE_NAME) and Path(settings.GOOGLE_SERVICE_ACCOUNT_FILE).is_file()


async def _access_token() -> str:
    """A service-account access token, refreshed (in a thread) shortly before expiry."""
    global _credentials
    if not configured():
        logger.error("google_play_not_configured")
        raise GooglePlayUnavailable("Google Play purchases can't be verified right now")
    async with _credentials_lock:
        if _credentials is None:
            from google.oauth2 import service_account
            _credentials = service_account.Credentials.from_service_account_file(
                settings.GOOGLE_SERVICE_ACCOUNT_FILE, scopes=[SCOPE])
        creds = _credentials
        expiry = creds.expiry.timestamp() if creds.expiry else 0
        if not creds.token or expiry - time.time() < 120:
            from google.auth.transport.requests import Request
            try:
                await asyncio.to_thread(creds.refresh, Request())
            except Exception as exc:
                logger.error("google_play_auth_failed", error_type=type(exc).__name__)
                raise GooglePlayUnavailable() from exc
        return creds.token


def _url(*parts: str) -> str:
    return "/".join([API_BASE, quote(settings.GOOGLE_PLAY_PACKAGE_NAME, safe="")]
                    + [quote(p, safe=":") for p in parts])


async def _call(method: str, url: str, what: str) -> dict:
    if not url.startswith("https://androidpublisher.googleapis.com/"):
        raise GooglePlayUnavailable()
    token = await _access_token()
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
            response = await client.request(method, url, headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as exc:
        logger.warning("google_play_request_failed", call=what, error_type=type(exc).__name__)
        raise GooglePlayUnavailable() from exc
    if response.status_code in (400, 404, 410):
        logger.info("google_play_purchase_not_found", call=what, status=response.status_code)
        raise BadRequestError("Google Play could not verify the purchase")
    if response.status_code >= 300:
        # 401/403: the service account lacks access (configuration); 429/5xx: try again.
        logger.warning("google_play_error", call=what, status=response.status_code)
        raise GooglePlayUnavailable()
    return response.json() if response.content else {}


class GooglePlayClient:

    async def get_subscription(self, purchase_token: str) -> dict:
        return await _call("GET", _url("purchases", "subscriptionsv2", "tokens", purchase_token),
                           "subscriptionsv2.get")

    async def get_product(self, product_id: str, purchase_token: str) -> dict:
        return await _call("GET", _url("purchases", "products", product_id, "tokens", purchase_token),
                           "products.get")

    async def acknowledge_subscription(self, product_id: str, purchase_token: str) -> None:
        await _call("POST", _url("purchases", "subscriptions", product_id, "tokens",
                                 f"{purchase_token}:acknowledge"), "subscriptions.acknowledge")

    async def acknowledge_product(self, product_id: str, purchase_token: str) -> None:
        await _call("POST", _url("purchases", "products", product_id, "tokens",
                                 f"{purchase_token}:acknowledge"), "products.acknowledge")

    async def cancel_subscription(self, product_id: str, purchase_token: str) -> None:
        await _call("POST", _url("purchases", "subscriptions", product_id, "tokens",
                                 f"{purchase_token}:cancel"), "subscriptions.cancel")
