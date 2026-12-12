import re
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    DB_HOST: str
    DB_PORT: int = 3306
    DB_USER: str
    DB_PASSWORD: str
    DB_NAME: str
    # Log every SQL statement. Off unless asked for: statements carry user data.
    DB_ECHO: bool = False

    # JWT signing key (HS256): at least 32 random characters.
    JWT_SECRET: str
    # Mixed into every password hash with HMAC before Argon2id (app/helper/Security.py).
    # Keep it out of the database (env / secrets manager). Setting it later is fine: each
    # user's hash is upgraded at their next sign-in. Losing it means every password resets.
    PASSWORD_PEPPER: str = ""

    # API base URL (used by SimulatedAdapter to construct the auto-callback URL)
    API_BASE_URL: str = "http://localhost:8000"

    # Encryption of user secrets (see app/helper/Crypto.py).
    # Local master key: exactly 32 bytes as 64 hex characters. The app refuses
    # to start otherwise. In production set KMS_KEY_ID so AWS KMS holds the
    # master key instead; the local key then only decrypts pre-1.3 data.
    BROKERAGE_ENCRYPTION_KEY: str
    BROKERAGE_ENCRYPTION_KEY_VERSION: int = 1
    # Older local master keys still needed to unwrap data keys during a
    # rotation, as "version:hex,version:hex". Empty once rotate_keys.py has run.
    BROKERAGE_ENCRYPTION_RETIRED_KEYS: str = ""
    KMS_KEY_ID: str = ""

    # Apple / StoreKit
    APPLE_BUNDLE_ID: str = "com.twintrades.app"
    APPLE_ISSUER_ID: str = ""
    APPLE_KEY_ID: str = ""
    APPLE_PRIVATE_KEY_PATH: str = "secrets/apple_private_key.p8"
    APPLE_SHARED_SECRET: str = ""
    # Apple root certificates (.cer, DER) used to verify signed transactions
    # and notifications: AppleRootCA-G3.cer etc. from apple.com/certificateauthority.
    APPLE_ROOT_CERTS_DIR: str = "secrets/apple_root_certs"
    # The app's numeric Apple ID; required by Apple to verify production data.
    APPLE_APP_APPLE_ID: str = ""

    # Google Play Billing (docs/GOOGLE_PLAY.md)
    GOOGLE_PLAY_PACKAGE_NAME: str = "com.twintrades.app"
    # Service account JSON with access to the Play Developer API (View financial
    # data + Manage orders and subscriptions). Empty/missing = Google purchases refused.
    GOOGLE_SERVICE_ACCOUNT_FILE: str = "secrets/google-play-service-account.json"
    # Pub/Sub push subscription for real-time developer notifications: the OIDC
    # token's audience and the service account Pub/Sub signs it as.
    GOOGLE_PUBSUB_AUDIENCE: str = ""
    GOOGLE_PUBSUB_SERVICE_ACCOUNT: str = ""

    # Public legal pages (/legal/privacy, /legal/delete-account)
    COMPANY_LEGAL_NAME: str = "Twin Trades"
    PRIVACY_CONTACT_EMAIL: str = "privacy@twintrades.com"

    # APNs
    APNS_KEY_ID: str = ""
    APNS_TEAM_ID: str = ""
    APNS_PRIVATE_KEY_PATH: str = "secrets/apns_private_key.p8"
    APNS_TOPIC: str = "com.twintrades.app"

    # Email (SMTP)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASS: str = ""
    EMAIL_FROM: str = "noreply@twintrades.com"

    # Twilio (SMS 2FA)
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_FROM_NUMBER: str = ""

    # Webull Connect API  (register at developer.webull.com → Connect API)
    # OAuth2 grant credentials (obtained from Webull after app registration)
    WEBULL_CLIENT_ID: str = ""
    WEBULL_CLIENT_SECRET: str = ""
    # Request-signing keys (provided alongside client_id / client_secret)
    WEBULL_APP_KEY: str = ""
    WEBULL_APP_SECRET: str = ""
    WEBULL_REDIRECT_URI: str = ""
    # Set True to target UAT (test) environment; False for production
    WEBULL_USE_UAT: bool = True
    WEBULL_PAPER_TRADING: bool = True  # Set to False to use live trading endpoint

    # Robinhood and Fidelity through direct, user-present connectors (unofficial APIs,
    # app/direct). Off by default; turning one off is its kill switch (linking and
    # orders stop at once).
    FIDELITY_DIRECT_ENABLED: bool = False
    ROBINHOOD_DIRECT_ENABLED: bool = False
    DIRECT_CONSENT_VERSION: str = "2026-12-07"

    # Alpaca (stub)
    ALPACA_CLIENT_ID: str = ""
    ALPACA_CLIENT_SECRET: str = ""
    ALPACA_REDIRECT_URI: str = ""

    # Schwab (stub)
    SCHWAB_CLIENT_ID: str = ""
    SCHWAB_CLIENT_SECRET: str = ""
    SCHWAB_REDIRECT_URI: str = ""

    # Congressional disclosure trackers (app/congress). Fetching is off unless
    # enabled, so development and tests never hit the House Clerk by accident.
    CONGRESS_FETCH_ENABLED: bool = False
    CONGRESS_FETCH_HOURS: int = 6
    # The Senate eFD site makes the requester accept its terms; keep it off until
    # legal review of 5 U.S.C. 13107(c) (commercial use of disclosures).
    CONGRESS_SENATE_ENABLED: bool = False
    CONGRESS_LOOKBACK_MONTHS: int = 24
    CONGRESS_MAX_POSITIONS: int = 15

    # Hedge-fund 13F trackers (app/sec13f). SEC fair access requires a User-Agent
    # that names the requester and a contact email ("TwinTrades ops@example.com");
    # nothing is fetched without one.
    SEC13F_FETCH_ENABLED: bool = False
    SEC13F_FETCH_HOURS: int = 24
    SEC_USER_AGENT: str = ""
    # OpenFIGI maps CUSIPs to tickers. Works without a key, but much more slowly.
    OPENFIGI_API_KEY: str = ""
    SEC13F_MAX_POSITIONS: int = 20
    # Funds are often concentrated; a 25% cap keeps a top holding from dominating
    # without flattening the fund's shape the way congress's 15% cap would.
    SEC13F_MAX_WEIGHT: float = 0.25
    # Quarters of 13F history kept per fund (the latest drives the allocation; the
    # rest feed the hypothetical performance).
    SEC13F_HISTORY_QUARTERS: int = 5

    # Performance vs SPY (app/performance). Production needs a licensed price feed:
    # "alpaca" (Alpaca Market Data keys). "auto" uses Alpaca when keys are set, else
    # Yahoo's unofficial endpoint outside production only.
    PERFORMANCE_SYNC_ENABLED: bool = False
    PRICE_PROVIDER: str = "auto"          # auto | alpaca | yahoo | none
    ALPACA_DATA_KEY_ID: str = ""
    ALPACA_DATA_SECRET_KEY: str = ""
    ALPACA_DATA_FEED: str = "iex"         # iex (free) | sip (paid, all exchanges)

    # Company logos by ticker (app/prices/Logos.py), served by /tickers/{symbol}/logo.
    # "auto" uses Financial Modeling Prep's keyless images outside production only; until a
    # licensed source is added, production serves none and the app shows letter monograms.
    LOGO_PROVIDER: str = "auto"           # auto | fmp | none

    # AWS S3
    S3_BUCKET: str = ""
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""
    AWS_REGION: str = "us-east-1"

    # Rate limiting: counts must be shared across workers in production
    # (e.g. redis://host:6379/0). memory:// is per-process and dev-only.
    RATE_LIMIT_STORAGE_URI: str = "memory://"
    # Comma-separated IPs of the reverse proxies / load balancers in front of the
    # API. X-Forwarded-For is trusted ONLY from these; empty means never.
    TRUSTED_PROXY_IPS: str = ""

    # Security alerts (app/jobs/SecurityAlerts.py): every 5 minutes, admins are
    # emailed when failed logins spike (logged as security_alert either way).
    SECURITY_ALERTS_ENABLED: bool = True
    SECURITY_ALERT_IP_FAILURES: int = 20        # failed logins from one IP in 5 minutes
    SECURITY_ALERT_ACCOUNT_FAILURES: int = 10   # failed logins against one account in 5 minutes

    # Backups (scripts/backup_db.py, scripts/restore_db.py; docs/RECOVERY.md)
    BACKUP_DIR: str = "backups"
    BACKUP_KEEP: int = 14
    BACKUP_S3_BUCKET: str = ""
    BACKUP_S3_PREFIX: str = "db/"
    BACKUP_S3_ENDPOINT: str = ""            # e.g. Cloudflare R2's https://<account>.r2.cloudflarestorage.com
    MYSQL_BIN: str = ""                     # folder with mysqldump/mysql if not on PATH
    MYSQL_DOCKER_CONTAINER: str = ""        # run them inside this container instead (local dev)

    # App runtime
    # Required, no default: a missing ENV used to mean "development" (sandbox Apple
    # purchases accepted, API docs on, localhost CORS, production checks skipped).
    ENV: str
    PORT: int = 8000
    FRONTEND_URL: str = ""
    # Exact origin of the admin web dashboard (e.g. https://admin.example.com), no path,
    # no trailing slash, never "*". Empty means no admin dashboard can call the API.
    ADMIN_ORIGIN: str = ""


KNOWN_ENVIRONMENTS = {"development", "test", "production"}
_WEAK_SECRETS = {"", "secret", "changeme", "change-me", "password", "test", "dev", "jwt_secret"}


_ORIGIN = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$")


def _is_exact_origin(value: str) -> bool:
    """Empty, or scheme://host[:port] with nothing else (CORS compares origins exactly)."""
    return not value or bool(_ORIGIN.fullmatch(value))


def cors_origins(s: "Settings") -> list[str]:
    """Browser origins allowed to call the API. The native app isn't subject to CORS."""
    origins = [o for o in (s.FRONTEND_URL, s.ADMIN_ORIGIN) if o]
    if s.ENV == "development":
        # Expo web (8081/19006), the old CRA port, and the admin dashboard's Vite dev
        # server (5173) and preview (4173).
        origins += [f"http://localhost:{p}" for p in (8081, 19006, 3000, 5173, 4173)]
    return list(dict.fromkeys(origins))


def settings_problems(s: "Settings") -> list[str]:
    """Reasons the configuration is unsafe to run with. Empty means OK."""
    problems = []
    if s.ENV not in KNOWN_ENVIRONMENTS:
        problems.append(f"ENV must be one of {sorted(KNOWN_ENVIRONMENTS)}, got {s.ENV!r}")
    for name in ("FRONTEND_URL", "ADMIN_ORIGIN"):
        if not _is_exact_origin(getattr(s, name)):
            problems.append(f"{name} must be one exact origin like https://admin.example.com (no '*', path or slash)")
    if len(s.JWT_SECRET) < 32 or s.JWT_SECRET.lower() in _WEAK_SECRETS:
        problems.append("JWT_SECRET must be at least 32 random characters")
    if s.ENV == "production":
        if not s.DB_PASSWORD or s.DB_PASSWORD.lower() in _WEAK_SECRETS or len(s.DB_PASSWORD) < 12:
            problems.append("DB_PASSWORD is empty or weak")
        if s.DB_ECHO:
            problems.append("DB_ECHO must be off in production (it logs user data)")
        if not s.API_BASE_URL.startswith("https://"):
            problems.append("API_BASE_URL must be https:// in production")
        if s.FRONTEND_URL and not s.FRONTEND_URL.startswith("https://"):
            problems.append("FRONTEND_URL must be https:// in production")
        if s.ADMIN_ORIGIN and not s.ADMIN_ORIGIN.startswith("https://"):
            problems.append("ADMIN_ORIGIN must be https:// in production")
        if s.PASSWORD_PEPPER and len(s.PASSWORD_PEPPER) < 32:
            problems.append("PASSWORD_PEPPER must be at least 32 random characters")
        if s.PRICE_PROVIDER.lower() == "yahoo":
            problems.append("PRICE_PROVIDER=yahoo isn't licensed for commercial use; use alpaca in production")
        if "*" in [ip.strip() for ip in s.TRUSTED_PROXY_IPS.split(",")]:
            problems.append("TRUSTED_PROXY_IPS must list the proxies' addresses, never '*' "
                            "(anyone could set X-Forwarded-For and dodge per-IP limits and lockouts)")
        if s.LOGO_PROVIDER.lower() == "fmp":
            problems.append("LOGO_PROVIDER=fmp isn't licensed for commercial use; use none (or a licensed source) in production")
    return problems


def production_warnings(s: "Settings") -> list[str]:
    """Not fatal, but should be fixed before real users are on the system."""
    warnings = []
    if s.ENV == "production":
        if not s.PASSWORD_PEPPER:
            warnings.append("PASSWORD_PEPPER is not set: password hashes are salted but not peppered")
        if not s.KMS_KEY_ID:
            warnings.append("KMS_KEY_ID is not set: user data keys are wrapped by a key in the environment")
        if s.RATE_LIMIT_STORAGE_URI.startswith("memory://"):
            warnings.append(
                "RATE_LIMIT_STORAGE_URI is memory://: each worker counts on its own and a restart "
                "forgets, so every limit is effectively multiplied; set redis://host:6379/0"
            )
        if not s.TRUSTED_PROXY_IPS:
            warnings.append("TRUSTED_PROXY_IPS is empty: behind a proxy every client shares one rate limit")
        if s.SEC13F_FETCH_ENABLED and "@" not in s.SEC_USER_AGENT:
            warnings.append("SEC_USER_AGENT has no contact email: SEC EDGAR will refuse 13F requests")
        from pathlib import Path
        if not Path(s.GOOGLE_SERVICE_ACCOUNT_FILE).is_file():
            warnings.append("GOOGLE_SERVICE_ACCOUNT_FILE is missing: Google Play purchases can't be verified")
        if not (s.GOOGLE_PUBSUB_AUDIENCE and s.GOOGLE_PUBSUB_SERVICE_ACCOUNT):
            warnings.append("GOOGLE_PUBSUB_AUDIENCE/GOOGLE_PUBSUB_SERVICE_ACCOUNT not set: "
                            "Google Play notifications are refused (renewals and refunds only via the daily sync)")
        direct_on = s.ROBINHOOD_DIRECT_ENABLED or s.FIDELITY_DIRECT_ENABLED
        has_alpaca = bool(s.ALPACA_DATA_KEY_ID and s.ALPACA_DATA_SECRET_KEY)
        if direct_on and (not has_alpaca or s.PRICE_PROVIDER.lower() == "none"):
            warnings.append("No price provider (ALPACA_DATA_KEY_ID/ALPACA_DATA_SECRET_KEY): Robinhood and Fidelity "
                            "reviews will fail with PRICES_UNAVAILABLE")
    return warnings


def validate_settings(s: "Settings") -> None:
    problems = settings_problems(s)
    if problems:
        raise RuntimeError("Refusing to start: " + "; ".join(problems))


settings = Settings()
