from slowapi import Limiter
from slowapi.util import get_remote_address

from app.helper.Config import settings

# Keyed on the client IP. Behind a proxy, ProxyHeadersMiddleware (Server.py)
# rewrites the client address from X-Forwarded-For, but only for requests that
# come from TRUSTED_PROXY_IPS, so the header can't be spoofed to dodge limits.
# Every route without its own limit gets the default 100/minute.
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["100/minute"],
    storage_uri=settings.RATE_LIMIT_STORAGE_URI,
)

# login, register, /auth/refresh
auth_limiter = limiter.limit("10/15minutes")

# OTP request/verify, step-up, change-password
otp_limiter = limiter.limit("5/10minutes")

# forgot-password and reset-password
password_reset_limiter = limiter.limit("5/hour")

# all protected user endpoints (same as the default)
api_limiter = limiter.limit("100/minute")

# all /admin/* endpoints
admin_limiter = limiter.limit("200/minute")

# brokerage OAuth initiation / direct brokerage linking
brokerage_auth_limiter = limiter.limit("10/hour")

# endpoints that trigger brokerage trade orders
trade_limiter = limiter.limit("20/hour")
