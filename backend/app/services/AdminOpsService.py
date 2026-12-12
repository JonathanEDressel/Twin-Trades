"""Admin operations views (read-only): trade batches, system health, brokerage connections.

Nothing here reveals a secret or personal detail: users by id and username, accounts by
the stored masked last-4, failures by reason code. Sealed columns are never selected.
"""
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import and_, case, distinct, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.helper.Config import settings
from app.helper.ErrorHandler import BadRequestError, NotFoundError
from app.models.BrokerageModel import BrokerageConnection
from app.models.CongressModel import AppSetting, DraftStatus, PortfolioAllocationDraft
from app.models.OrderModel import (
    BatchOrderStatus, TradeBatch, TradeBatchKind, TradeBatchOrder, TradeBatchStatus,
)
from app.models.PerformanceModel import PortfolioPerformance, PriceHistory
from app.models.PortfolioModel import Portfolio
from app.models.SubscriptionModel import Subscription, SubscriptionStatus
from app.models.TradeModel import RebalanceEvent, RebalanceEventStatus, Trade, TradeStatus
from app.models.UserModel import User

PROBLEM_ORDER_STATUSES = (BatchOrderStatus.failed, BatchOrderStatus.blocked)

# Feature switches shown read-only on the settings screen. getattr: a switch that this
# build doesn't have yet reads as off.
SWITCHES = (
    ("FIDELITY_DIRECT_ENABLED", "Fidelity trading"),
    ("ROBINHOOD_DIRECT_ENABLED", "Robinhood trading"),
    ("CONGRESS_FETCH_ENABLED", "Congress disclosure fetch"),
    ("CONGRESS_SENATE_ENABLED", "Senate disclosures"),
    ("SEC13F_FETCH_ENABLED", "13F filings fetch"),
    ("PERFORMANCE_SYNC_ENABLED", "Daily performance sync"),
    ("SECURITY_ALERTS_ENABLED", "Failed sign-in alerts"),
)

# Scheduler job id -> (label, switch that turns it on, app_settings keys for last run/error).
JOBS = {
    "expire_rebalances": ("Expire rebalances and previews", None, None),
    "reconcile_orders": ("Reconcile submitted orders", None, None),
    "portfolio_sync": ("Performance vs SPY", "PERFORMANCE_SYNC_ENABLED", None),
    "subscription_sync": ("App Store subscription sync", None, None),
    "snapshot_values": ("Daily portfolio snapshots", None, None),
    "refresh_brokerage_tokens": ("Refresh brokerage tokens", None, None),
    "monthly_reports": ("Monthly report emails", None, None),
    "congress_fetch": ("Congress disclosures", "CONGRESS_FETCH_ENABLED",
                       ("congress_last_fetch_at", "congress_last_error")),
    "sec13f_fetch": ("13F filings", "SEC13F_FETCH_ENABLED", ("sec13f_last_fetch_at", "sec13f_last_error")),
    "security_alerts": ("Failed sign-in alerts", "SECURITY_ALERTS_ENABLED", None),
}


def _enum(value) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _parse_time(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _short_error(value: Optional[str]) -> Optional[str]:
    """Job errors are stored as short codes/exception types; cap them anyway."""
    if not value:
        return None
    return value.strip()[:160] or None


class AdminOpsService:

    def __init__(self, session: AsyncSession):
        self.session = session

    # ── Trade batches ───────────────────────────────────────────────────────

    async def list_batches(self, page: int, page_size: int, status: Optional[str], kind: Optional[str],
                           problems_only: bool, user_id: Optional[int]) -> dict:
        filters = []
        if status:
            try:
                filters.append(TradeBatch.status == TradeBatchStatus(status))
            except ValueError:
                raise BadRequestError("Unknown batch status") from None
        if kind:
            try:
                filters.append(TradeBatch.kind == TradeBatchKind(kind))
            except ValueError:
                raise BadRequestError("Unknown batch kind") from None
        if user_id:
            filters.append(TradeBatch.user_id == user_id)

        problems = (
            select(TradeBatchOrder.batch_id, func.count(TradeBatchOrder.id).label("n"))
            .where(TradeBatchOrder.status.in_(PROBLEM_ORDER_STATUSES))
            .group_by(TradeBatchOrder.batch_id)
            .subquery()
        )
        orders = (
            select(TradeBatchOrder.batch_id, func.count(TradeBatchOrder.id).label("n"))
            .group_by(TradeBatchOrder.batch_id)
            .subquery()
        )
        if problems_only:
            filters.append(func.coalesce(problems.c.n, 0) > 0)

        base = (
            select(TradeBatch, User.username, Portfolio.name, BrokerageConnection.brokerage_slug,
                   func.coalesce(orders.c.n, 0), func.coalesce(problems.c.n, 0))
            .join(User, User.id == TradeBatch.user_id)
            .outerjoin(Portfolio, Portfolio.id == TradeBatch.portfolio_id)
            .outerjoin(BrokerageConnection, BrokerageConnection.id == TradeBatch.brokerage_connection_id)
            .outerjoin(orders, orders.c.batch_id == TradeBatch.id)
            .outerjoin(problems, problems.c.batch_id == TradeBatch.id)
            .where(*filters)
        )
        total = (await self.session.execute(
            select(func.count()).select_from(base.with_only_columns(TradeBatch.id).subquery())
        )).scalar_one()
        rows = (await self.session.execute(
            base.order_by(TradeBatch.created_at.desc(), TradeBatch.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).all()
        return {
            "batches": [self._summary(b, username, pname, slug, n, p) for b, username, pname, slug, n, p in rows],
            "total": total, "page": page, "page_size": page_size,
        }

    @staticmethod
    def _summary(batch: TradeBatch, username, portfolio_name, slug, order_count, problem_count) -> dict:
        return {
            "id": batch.id, "kind": _enum(batch.kind), "status": _enum(batch.status),
            "user": {"id": batch.user_id, "username": username},
            "portfolio_id": batch.portfolio_id, "portfolio_name": portfolio_name, "brokerage_slug": slug,
            "amount": batch.amount, "order_count": int(order_count or 0), "problem_count": int(problem_count or 0),
            "created_at": batch.created_at, "confirmed_at": batch.confirmed_at, "completed_at": batch.completed_at,
        }

    async def get_batch(self, batch_id: int) -> dict:
        batch = await self.session.get(TradeBatch, batch_id)
        if batch is None:
            raise NotFoundError("Batch not found")
        username = (await self.session.execute(select(User.username).where(User.id == batch.user_id))).scalar()
        portfolio_name = None
        if batch.portfolio_id:
            portfolio_name = (await self.session.execute(
                select(Portfolio.name).where(Portfolio.id == batch.portfolio_id))).scalar()
        rows = (await self.session.execute(
            select(TradeBatchOrder, BrokerageConnection.brokerage_slug, Trade.status, Trade.error_message,
                   Trade.filled_units, Trade.price)
            .outerjoin(BrokerageConnection, BrokerageConnection.id == TradeBatchOrder.brokerage_connection_id)
            .outerjoin(Trade, Trade.id == TradeBatchOrder.trade_id)
            .where(TradeBatchOrder.batch_id == batch.id)
            .order_by(TradeBatchOrder.seq, TradeBatchOrder.id)
        )).all()
        orders = [{
            "id": o.id, "seq": o.seq, "ticker": o.ticker, "action": o.action, "units": o.units,
            "notional": o.notional, "est_amount": o.est_amount, "status": _enum(o.status),
            "block_reason": o.block_reason, "brokerage_slug": slug,
            "trade_status": _enum(t_status) if t_status is not None else None,
            "trade_error": _short_error(t_error), "filled_units": filled, "filled_price": price,
        } for o, slug, t_status, t_error, filled, price in rows]
        problems = sum(1 for o in rows if o[0].status in PROBLEM_ORDER_STATUSES)
        slug = orders[0]["brokerage_slug"] if orders else None
        if batch.brokerage_connection_id:
            slug = (await self.session.execute(select(BrokerageConnection.brokerage_slug).where(
                BrokerageConnection.id == batch.brokerage_connection_id))).scalar() or slug
        return {**self._summary(batch, username, portfolio_name, slug, len(orders), problems),
                "expires_at": batch.expires_at, "orders": orders}

    async def trade_summary(self, days: int) -> dict:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        by_status = (await self.session.execute(
            select(TradeBatch.status, func.count(TradeBatch.id)).where(TradeBatch.created_at >= since)
            .group_by(TradeBatch.status)
        )).all()
        reasons = (await self.session.execute(
            select(func.coalesce(TradeBatchOrder.block_reason, "unknown"), func.count(TradeBatchOrder.id))
            .join(TradeBatch, TradeBatch.id == TradeBatchOrder.batch_id)
            .where(TradeBatch.created_at >= since, TradeBatchOrder.status.in_(PROBLEM_ORDER_STATUSES))
            .group_by(func.coalesce(TradeBatchOrder.block_reason, "unknown"))
        )).all()
        trades = (await self.session.execute(
            select(Trade.status, func.count(Trade.id)).where(Trade.created_at >= since).group_by(Trade.status)
        )).all()

        def rows(pairs):
            out = [{"key": _enum(k), "count": int(n)} for k, n in pairs]
            return sorted(out, key=lambda r: (-r["count"], r["key"]))

        return {"days": days, "batches_by_status": rows(by_status), "problems_by_reason": rows(reasons),
                "trades_by_status": rows(trades)}

    # ── System health ───────────────────────────────────────────────────────

    async def system(self) -> dict:
        now = datetime.now(timezone.utc)
        database_ok = True
        try:
            await self.session.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 - reported as a flag, not an error
            database_ok = False

        stored = {}
        keys = [k for _, _, ks in JOBS.values() if ks for k in ks]
        for row in (await self.session.execute(select(AppSetting).where(AppSetting.key.in_(keys)))).scalars():
            stored[row.key] = row.value

        scheduled = {}
        server = sys.modules.get("app.Server")       # never import it here (it builds the app)
        scheduler = getattr(server, "scheduler", None)
        if scheduler is not None:
            try:
                for job in scheduler.get_jobs():
                    scheduled[job.id] = getattr(job, "next_run_time", None)
            except Exception:  # noqa: BLE001
                scheduled = {}

        jobs = []
        for job_id, (label, switch, state_keys) in JOBS.items():
            last_run = last_error = None
            if state_keys:
                last_run = _parse_time(stored.get(state_keys[0]))
                last_error = _short_error(stored.get(state_keys[1]))
            jobs.append({
                "id": job_id, "label": label,
                "enabled": bool(getattr(settings, switch, False)) if switch else True,
                "next_run_at": scheduled.get(job_id), "last_run_at": last_run, "last_error": last_error,
            })

        perf_count, perf_last = (await self.session.execute(
            select(func.count(PortfolioPerformance.portfolio_id), func.max(PortfolioPerformance.computed_at))
        )).one()
        price_count, price_last = (await self.session.execute(
            select(func.count(PriceHistory.ticker), func.max(PriceHistory.fetched_at))
        )).one()

        provider = "none"
        try:
            from app.prices.Providers import get_provider
            chosen = get_provider(settings)
            provider = getattr(chosen, "name", None) or "none"
        except Exception:  # noqa: BLE001
            provider = "unknown"

        return {
            "env": settings.ENV, "server_time": now, "database_ok": database_ok, "price_provider": provider,
            "switches": [{"key": k, "label": label, "enabled": bool(getattr(settings, k, False))}
                         for k, label in SWITCHES],
            "jobs": jobs, "counts": await self._counts(now),
            "performance_portfolios": int(perf_count or 0), "performance_last_computed_at": perf_last,
            "price_symbols": int(price_count or 0), "prices_last_fetched_at": price_last,
        }

    async def _counts(self, now: datetime) -> dict:
        async def count(stmt) -> int:
            return int((await self.session.execute(stmt)).scalar_one() or 0)

        day_ago = now - timedelta(days=1)
        live_user = User.deleted_at.is_(None)
        return {
            "users": await count(select(func.count(User.id)).where(live_user)),
            "active_users": await count(select(func.count(User.id)).where(live_user, User.is_active.is_(True))),
            "active_subscriptions": await count(select(func.count(Subscription.id)).where(
                Subscription.status.in_((SubscriptionStatus.active, SubscriptionStatus.grace_period)))),
            "portfolios": await count(select(func.count(Portfolio.id))),
            "public_portfolios": await count(select(func.count(Portfolio.id)).where(Portfolio.is_active.is_(True))),
            "open_drafts": await count(select(func.count(PortfolioAllocationDraft.id)).where(
                PortfolioAllocationDraft.status == DraftStatus.draft)),
            "pending_rebalances": await count(select(func.count(RebalanceEvent.id)).where(
                RebalanceEvent.status == RebalanceEventStatus.pending_confirmation)),
            "trades_last_24h": await count(select(func.count(Trade.id)).where(Trade.created_at >= day_ago)),
            "failed_trades_last_24h": await count(select(func.count(Trade.id)).where(
                Trade.created_at >= day_ago, Trade.status == TradeStatus.failed)),
            "active_connections": await count(select(func.count(BrokerageConnection.id)).where(
                BrokerageConnection.is_active.is_(True), BrokerageConnection.revoked_at.is_(None))),
        }

    # ── Brokerage connections ───────────────────────────────────────────────

    async def brokerages(self, limit: int = 25) -> dict:
        active = and_(BrokerageConnection.is_active.is_(True), BrokerageConnection.revoked_at.is_(None))
        stats = (await self.session.execute(
            select(
                BrokerageConnection.brokerage_slug,
                func.sum(case((active, 1), else_=0)),
                func.sum(case((active, 0), else_=1)),
                func.count(distinct(case((active, BrokerageConnection.user_id), else_=None))),
                func.sum(case((and_(active, BrokerageConnection.can_trade.is_not(False)), 1), else_=0)),
            ).group_by(BrokerageConnection.brokerage_slug)
        )).all()
        by_brokerage = sorted(({
            "brokerage_slug": slug, "active": int(a or 0), "disconnected": int(d or 0), "users": int(u or 0),
            "trade_enabled": int(t or 0),
        } for slug, a, d, u, t in stats), key=lambda r: (-r["active"], r["brokerage_slug"]))

        # Only display columns: never tokens, sealed logins or the account id.
        recent = (await self.session.execute(
            select(BrokerageConnection.id, BrokerageConnection.brokerage_slug, BrokerageConnection.brokerage_name,
                   BrokerageConnection.account_number_masked, BrokerageConnection.user_id, User.username,
                   BrokerageConnection.is_active, BrokerageConnection.can_trade, BrokerageConnection.created_at,
                   BrokerageConnection.revoked_at)
            .join(User, User.id == BrokerageConnection.user_id)
            .order_by(func.coalesce(BrokerageConnection.revoked_at, BrokerageConnection.created_at).desc(),
                      BrokerageConnection.id.desc())
            .limit(limit)
        )).all()
        return {
            "by_brokerage": by_brokerage,
            "recent": [{
                "id": r.id, "brokerage_slug": r.brokerage_slug, "brokerage_name": r.brokerage_name,
                "account_number_masked": r.account_number_masked, "user": {"id": r.user_id, "username": r.username},
                "is_active": bool(r.is_active and r.revoked_at is None), "can_trade": r.can_trade,
                "created_at": r.created_at, "revoked_at": r.revoked_at,
            } for r in recent],
        }

    # ── Rebalances ──────────────────────────────────────────────────────────

    async def list_rebalances(self, page: int, page_size: int, open_only: Optional[bool]) -> dict:
        from app.models.PortfolioModel import UserPortfolio
        from app.models.TradeModel import RebalanceEventHolding, UserRebalanceDecision
        filters = []
        if open_only is True:
            filters.append(RebalanceEvent.status == RebalanceEventStatus.pending_confirmation)
        elif open_only is False:
            filters.append(RebalanceEvent.status != RebalanceEventStatus.pending_confirmation)
        total = (await self.session.execute(
            select(func.count(RebalanceEvent.id)).where(*filters)
        )).scalar_one()
        admin = User.__table__.alias("admin")
        rows = (await self.session.execute(
            select(RebalanceEvent, Portfolio.name, admin.c.username)
            .outerjoin(Portfolio, Portfolio.id == RebalanceEvent.portfolio_id)
            .outerjoin(admin, admin.c.id == RebalanceEvent.triggered_by_id)
            .where(*filters)
            .order_by(RebalanceEvent.created_at.desc(), RebalanceEvent.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).all()
        events = []
        for event, portfolio_name, admin_name in rows:
            followers = (await self.session.execute(
                select(func.count(distinct(UserPortfolio.user_id))).where(
                    UserPortfolio.portfolio_id == event.portfolio_id,
                    UserPortfolio.joined_at <= event.created_at,
                    (UserPortfolio.left_at.is_(None)) | (UserPortfolio.left_at > event.created_at),
                )
            )).scalar_one()
            decisions = dict((await self.session.execute(
                select(UserRebalanceDecision.decision, func.count(UserRebalanceDecision.id))
                .where(UserRebalanceDecision.event_id == event.id)
                .group_by(UserRebalanceDecision.decision)
            )).all())
            traded = (await self.session.execute(
                select(func.count(distinct(TradeBatch.user_id))).where(
                    TradeBatch.rebalance_event_id == event.id,
                    TradeBatch.status.in_((TradeBatchStatus.completed, TradeBatchStatus.partial,
                                           TradeBatchStatus.executing)),
                )
            )).scalar_one()
            changes = (await self.session.execute(
                select(RebalanceEventHolding).where(RebalanceEventHolding.event_id == event.id)
                .order_by(RebalanceEventHolding.target_pct.desc())
            )).scalars().all()
            approved = int(decisions.get("confirmed", 0))
            skipped = int(decisions.get("ignored", 0)) + int(decisions.get("rejected", 0))
            events.append({
                "id": event.id, "portfolio_id": event.portfolio_id, "portfolio_name": portfolio_name,
                "status": _enum(event.status), "triggered_by": admin_name,
                "created_at": event.created_at, "expires_at": event.expires_at,
                "followers": int(followers), "approved": approved, "skipped": skipped,
                "waiting": max(0, int(followers) - approved - skipped), "traded": int(traded),
                "changes": [{"ticker": h.ticker, "target_pct": h.target_pct,
                             "previous_target_pct": h.previous_target_pct} for h in changes],
            })
        return {"events": events, "total": total, "page": page, "page_size": page_size}

    # ── Subscriptions ───────────────────────────────────────────────────────

    async def subscriptions(self, page: int, page_size: int, status: Optional[str]) -> dict:
        from app.models.SubscriptionModel import AppleNotification, GoogleNotification
        filters = []
        if status:
            try:
                filters.append(Subscription.status == SubscriptionStatus(status))
            except ValueError:
                raise BadRequestError("Unknown subscription status") from None
        now = datetime.now(timezone.utc)
        by_status = {_enum(s): int(n) for s, n in (await self.session.execute(
            select(Subscription.status, func.count(Subscription.id)).group_by(Subscription.status)
        )).all()}
        paying = (Subscription.status.in_((SubscriptionStatus.active, SubscriptionStatus.grace_period))) | (
            (Subscription.status == SubscriptionStatus.cancelled) & (Subscription.expires_at > now))
        by_plan = {_enum(p): int(n) for p, n in (await self.session.execute(
            select(Subscription.plan, func.count(Subscription.id)).where(paying).group_by(Subscription.plan)
        )).all()}
        by_store = {_enum(st): int(n) for st, n in (await self.session.execute(
            select(Subscription.store, func.count(Subscription.id)).where(paying).group_by(Subscription.store)
        )).all()}
        exempt = (await self.session.execute(
            select(func.count(User.id)).where(User.subscription_exempt.is_(True), User.deleted_at.is_(None))
        )).scalar_one()
        renewing_soon = (await self.session.execute(
            select(func.count(Subscription.id)).where(
                Subscription.status == SubscriptionStatus.active,
                Subscription.expires_at.is_not(None),
                Subscription.expires_at <= now + timedelta(days=7),
            )
        )).scalar_one()
        total = (await self.session.execute(select(func.count(Subscription.id)).where(*filters))).scalar_one()
        rows = (await self.session.execute(
            select(Subscription, User.username).join(User, User.id == Subscription.user_id).where(*filters)
            .order_by(Subscription.updated_at.desc(), Subscription.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).all()
        notices = (await self.session.execute(
            select(AppleNotification, Subscription.user_id, User.username)
            .outerjoin(Subscription, Subscription.apple_original_transaction_id == AppleNotification.original_transaction_id)
            .outerjoin(User, User.id == Subscription.user_id)
            .order_by(AppleNotification.received_at.desc(), AppleNotification.id.desc()).limit(25)
        )).all()
        google_notices = (await self.session.execute(
            select(GoogleNotification, Subscription.user_id, User.username)
            .outerjoin(Subscription, Subscription.google_token_hash == GoogleNotification.token_hash)
            .outerjoin(User, User.id == Subscription.user_id)
            .order_by(GoogleNotification.received_at.desc(), GoogleNotification.id.desc()).limit(25)
        )).all()
        merged = sorted(
            [("apple", n.notification_type, n.subtype, n.outcome, n.received_at, uid, uname)
             for n, uid, uname in notices]
            + [("google", n.notification_type, None, n.outcome, n.received_at, uid, uname)
               for n, uid, uname in google_notices],
            key=lambda r: r[4], reverse=True)[:25]
        return {
            "by_status": by_status, "by_plan": by_plan, "by_store": by_store, "exempt_users": int(exempt),
            "renewing_soon": int(renewing_soon),
            "subscriptions": [{
                "id": s.id, "user": {"id": s.user_id, "username": username}, "store": _enum(s.store),
                "plan": _enum(s.plan),
                "product_id": s.product_id, "status": _enum(s.status), "amount_paid": s.amount_paid,
                "expires_at": s.expires_at, "renews_to_product_id": s.renews_to_product_id,
                "created_at": s.created_at, "updated_at": s.updated_at,
            } for s, username in rows],
            "total": total, "page": page, "page_size": page_size,
            "notices": [{
                "store": store, "notification_type": kind, "subtype": subtype, "outcome": outcome,
                "received_at": received_at,
                "user": {"id": uid, "username": uname} if uid else None,
            } for store, kind, subtype, outcome, received_at, uid, uname in merged],
        }
