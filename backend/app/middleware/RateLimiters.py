from fastapi import Request
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.helper.Config import settings

# Keyed on the client IP. Behind a proxy, ProxyHeadersMiddleware (Server.py)
# rewrites the client address from X-Forwarded-For, but only for requests that
# come from TRUSTED_PROXY_IPS, so the header can't be spoofed to dodge limits.
# Every route without its own limit gets the default 100/minute.
#
# Storage: memory:// is per process (each worker counts on its own and a
# restart forgets). Production sets RATE_LIMIT_STORAGE_URI=redis://... so all
# workers share one count.
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["100/minute"],
    storage_uri=settings.RATE_LIMIT_STORAGE_URI,
)


def user_key(request: Request) -> str:
    """Rate-limit key for the signed-in user, so one account can't spread its
    calls over many IPs (or share a carrier IP's bucket with strangers).

    The token's signature is checked here, so a made-up `sub` can't buy a fresh
    bucket; without a valid token the caller is counted by IP. (Decorated routes
    run this after their auth dependency has already accepted the token.)
    """
    from app.helper.Security import Security, TOKEN_TYPE_ACCESS

    header = request.headers.get("authorization", "")
    if header[:7].lower() == "bearer ":
        try:
            claims = Security.verify_jwt(header[7:].strip(), TOKEN_TYPE_ACCESS)
            return f"user:{int(claims['sub'])}"
        except Exception:
            pass
    return f"anon:{get_remote_address(request)}"


def _per_user(limit: str):
    return limiter.limit(limit, key_func=user_key)


# login, register, /auth/refresh
auth_limiter = limiter.limit("10/15minutes")

# OTP request/verify, change-password, account deletion
otp_limiter = limiter.limit("5/10minutes")
otp_user_limiter = _per_user("5/10minutes")

# /auth/step-up: one fresh authenticator code per sensitive admin action. Wrong codes
# also count toward the account lockout (5 for admins).
step_up_limiter = limiter.limit("20/10minutes")
step_up_user_limiter = _per_user("20/10minutes")

# forgot-password and reset-password
password_reset_limiter = limiter.limit("5/hour")

# all protected user endpoints (same as the default)
api_limiter = limiter.limit("100/minute")

# all /admin/* endpoints
admin_limiter = limiter.limit("200/minute")

# brokerage OAuth initiation and callback / direct brokerage linking
brokerage_auth_limiter = limiter.limit("10/hour")
brokerage_auth_user_limiter = _per_user("10/hour")

# company logos: one screen asks for many at once (served from our cache)
logo_limiter = limiter.limit("600/minute")

# endpoints that trigger brokerage trade orders
trade_limiter = limiter.limit("20/hour")
trade_user_limiter = _per_user("20/hour")

# order previews: each one fetches live quotes and stores a batch
preview_limiter = limiter.limit("60/hour")
preview_user_limiter = _per_user("60/hour")

# Apple purchase verification: each call goes to the App Store Server API
apple_verify_limiter = limiter.limit("20/hour")
apple_verify_user_limiter = _per_user("20/hour")

# /subscriptions/verify-google: each call asks Google's Play Developer API.
google_verify_limiter = limiter.limit("20/hour")
google_verify_user_limiter = _per_user("20/hour")

# /webhooks/google: Pub/Sub pushes from Google's (shared) addresses, signed.
webhook_limiter = limiter.limit("600/minute")


def rate_limited_handler(request: Request, exc: RateLimitExceeded):
    """Same 429 as slowapi's, plus a structured `rate_limited` event to alert on."""
    from app.helper.Logger import logger

    user = user_key(request)
    logger.warning(
        "rate_limited",
        ip=get_remote_address(request),
        user_id=int(user[5:]) if user.startswith("user:") else None,
        path=request.url.path,
        method=request.method,
        limit=str(exc.detail),
    )
    return _rate_limit_exceeded_handler(request, exc)
