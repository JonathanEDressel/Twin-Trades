from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.helper.Config import settings
from app.helper.Logger import configure_logging
from sqlalchemy.exc import IntegrityError
from app.helper.ErrorHandler import AppError, app_error_handler, integrity_error_handler, unexpected_error_handler
from app.middleware.RateLimiters import limiter, rate_limited_handler
from app.middleware.RequestId import RequestIdMiddleware
from app.Routes import register_routes

from app.jobs.PendingRebalances import expire_pending_rebalances
from app.jobs.PortfolioSync import sync_portfolio_returns
from app.jobs.SubscriptionSync import sync_subscriptions
from app.jobs.SnapshotValues import snapshot_portfolio_values
from app.jobs.RefreshBrokerageTokens import refresh_expiring_tokens
from app.jobs.MonthlyReports import send_monthly_reports
from app.jobs.ReconcileOrders import reconcile_orders
from app.jobs.CongressFetch import fetch_congress
from app.jobs.Sec13fFetch import fetch_13f
from app.jobs.SecurityAlerts import check_security_alerts

from app.brokerages.Factory import BrokerageFactory
from app.brokerages.webull.Adapter import WebullAdapter
from app.brokerages.alpaca.Adapter import AlpacaAdapter
from app.brokerages.schwab.Adapter import SchwabAdapter
from app.brokerages.simulated.Adapter import SimulatedAdapter
from app.brokerages.fidelity.Adapter import FidelityDirectAdapter
from app.brokerages.robinhood.Adapter import RobinhoodDirectAdapter

scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    from app.helper.Config import production_warnings
    from app.helper.Logger import logger
    for warning in production_warnings(settings):
        logger.warning("insecure_configuration", detail=warning)

    # Register brokerage adapters. Robinhood and Fidelity are the live (direct,
    # user-present) integrations; Webull, Alpaca and Schwab stay registered but
    # unavailable so older rows still resolve.
    BrokerageFactory.register(WebullAdapter())
    BrokerageFactory.register(AlpacaAdapter())
    BrokerageFactory.register(SchwabAdapter())
    BrokerageFactory.register(SimulatedAdapter())
    BrokerageFactory.register(FidelityDirectAdapter())
    BrokerageFactory.register(RobinhoodDirectAdapter())

    # Schedule cron jobs
    scheduler.add_job(expire_pending_rebalances, "interval", minutes=5, id="expire_rebalances")
    scheduler.add_job(reconcile_orders, "interval", minutes=5, id="reconcile_orders", max_instances=1, coalesce=True)
    # After the US close, when the day's adjusted closes are in.
    scheduler.add_job(sync_portfolio_returns, "cron", hour=22, minute=15, id="portfolio_sync",
                      max_instances=1, coalesce=True)
    scheduler.add_job(sync_subscriptions, "cron", hour=0, minute=0, id="subscription_sync")
    scheduler.add_job(snapshot_portfolio_values, "cron", hour=23, minute=59, id="snapshot_values")
    scheduler.add_job(refresh_expiring_tokens, "interval", hours=6, id="refresh_brokerage_tokens")
    scheduler.add_job(send_monthly_reports, "cron", day=1, hour=8, minute=0, id="monthly_reports")
    scheduler.add_job(fetch_congress, "interval", hours=settings.CONGRESS_FETCH_HOURS, id="congress_fetch",
                      max_instances=1, coalesce=True)
    scheduler.add_job(fetch_13f, "interval", hours=settings.SEC13F_FETCH_HOURS, id="sec13f_fetch",
                      max_instances=1, coalesce=True)
    scheduler.add_job(check_security_alerts, "interval", minutes=5, id="security_alerts",
                      max_instances=1, coalesce=True)
    scheduler.start()

    yield

    scheduler.shutdown()


def create_app() -> FastAPI:
    # Refuse to start with weak secrets or a missing/malformed encryption key.
    from app.helper.Config import validate_settings
    from app.helper.Crypto import validate_configuration
    validate_settings(settings)
    validate_configuration()

    # Interactive API docs only on a developer machine, never anywhere else.
    docs_enabled = settings.ENV == "development"
    app = FastAPI(
        title="TwinTrades API",
        version="1.0.0",
        docs_url="/docs" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limited_handler)
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)
    app.add_middleware(SlowAPIMiddleware)

    # Browsers only: the native app isn't subject to CORS. Exact origins only
    # (FRONTEND_URL, ADMIN_ORIGIN, plus localhost in development), no wildcards.
    # No cookies are used (tokens travel in the Authorization header), so
    # credentials stay off.
    from app.helper.Config import cors_origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins(settings),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Accept", "X-Step-Up-Token", "X-Request-ID",
                       "X-Device-Key"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(RequestIdMiddleware)

    # Added last so it runs first: fixes request.client before rate limiting and
    # login auditing see it. X-Forwarded-For is honoured only from these hosts.
    trusted_proxies = [ip.strip() for ip in settings.TRUSTED_PROXY_IPS.split(",") if ip.strip()]
    if trusted_proxies:
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=trusted_proxies)

    register_routes(app)
    return app


app = create_app()
