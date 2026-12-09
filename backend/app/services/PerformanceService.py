"""Hypothetical performance of following each portfolio for the past year, against SPY.

Run daily (`jobs/PortfolioSync.py`): refresh the price histories the portfolios need, then
simulate each one with only what was known at the time (app/performance) and store the
result. Every figure is labelled hypothetical wherever it's shown.

  * congress trackers follow the estimate rebuilt from each day's disclosures;
  * 13F trackers follow each quarter's filing from the day it was filed;
  * curated portfolios follow their recorded holdings changes (from creation only).
"""
import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.congress.Common import SourceError
from app.controllers.CongressDbContext import CongressDbContext
from app.helper.Config import settings
from app.helper.Logger import logger
from app.models.PerformanceModel import PortfolioPerformance, PriceHistory
from app.models.PortfolioModel import Portfolio, PortfolioHolding, PortfolioHoldingHistory, PortfolioSource
from app.performance import Simulate, Sources
from app.prices.Providers import PriceProvider, get_provider

PERIOD_DAYS = 365
PRICE_LEAD_DAYS = 30           # closes before the period start, for the stale-price fill
REFRESH_AFTER = timedelta(hours=20)
RETRY_MISSING_AFTER = timedelta(days=7)
MAX_SYMBOLS_PER_RUN = 1500
HYPOTHETICAL_LABEL = ("Hypothetical, simulated from public filings; past performance does not "
                      "guarantee future results.")
CURATED_LABEL = ("Hypothetical, simulated from this portfolio's recorded holdings; past performance does "
                 "not guarantee future results.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class _Plan:
    """One portfolio's simulation inputs."""

    def __init__(self, portfolio: Portfolio, events, weights_for: Callable, symbols: set, weekly: bool, basis: str):
        self.portfolio, self.events, self.weights_for = portfolio, events, weights_for
        self.symbols, self.weekly, self.basis = symbols, weekly, basis


class PerformanceService:

    def __init__(self, session: AsyncSession, provider_factory: Callable[[], Optional[PriceProvider]] = None):
        self.session = session
        self.provider_factory = provider_factory or (lambda: get_provider(settings))

    # ── The daily run ───────────────────────────────────────────────────────

    async def run(self, today: Optional[date] = None) -> dict:
        today = today or date.today()
        start = today - timedelta(days=PERIOD_DAYS)
        portfolios = (await self.session.execute(
            select(Portfolio).where(or_(Portfolio.is_active.is_(True), Portfolio.source != PortfolioSource.curated))
        )).scalars().all()
        plans = []
        for p in portfolios:
            try:
                plan = await self.plan(p, today)
            except Exception as e:  # noqa: BLE001 - one portfolio mustn't stop the rest
                logger.warning("performance_plan_failed", portfolio_id=p.id, error_type=type(e).__name__)
                continue
            if plan:
                plans.append(plan)
        symbols = set().union(*(p.symbols for p in plans)) | {Simulate.BENCHMARK} if plans else {Simulate.BENCHMARK}
        synced = await self.sync_prices(sorted(symbols), start - timedelta(days=PRICE_LEAD_DAYS), today)
        prices = await self.load_prices(symbols)
        stored = 0
        for plan in plans:
            result = Simulate.simulate(plan.events, plan.weights_for, prices, start, today, weekly=plan.weekly)
            await self.store(plan.portfolio, plan.basis, result)
            stored += 1 if result else 0
        await self.session.commit()
        return {"portfolios": len(plans), "stored": stored, **synced}

    async def plan(self, portfolio: Portfolio, today: date) -> Optional[_Plan]:
        start = today - timedelta(days=PERIOD_DAYS)
        if portfolio.source == PortfolioSource.congress:
            from app.services.CongressService import TrackerService
            since = Sources.months_before(start, settings.CONGRESS_LOOKBACK_MONTHS)
            member_ids, _ = await TrackerService(self.session).members_for(portfolio.source_type, portfolio.source_key, since)
            db = CongressDbContext(self.session)
            by_member: dict[int, list[dict]] = {mid: [] for mid in member_ids}
            for t in await db.trades_for_members(member_ids, since):
                by_member[t["member_id"]].append(t)
            baselines = await db.baselines(member_ids, since)
            events, weights_for = Sources.congress(by_member, settings.CONGRESS_LOOKBACK_MONTHS,
                                                   portfolio.max_positions or settings.CONGRESS_MAX_POSITIONS, baselines)
            symbols = {t["ticker"] for ts in by_member.values() for t in ts if t.get("ticker")}
            symbols |= {r["ticker"] for b in baselines.values() for r in b["rows"] if r.get("ticker")}
            return _Plan(portfolio, events, weights_for, symbols, portfolio.source_type == "group", "source_data")
        if portfolio.source == PortfolioSource.sec13f:
            from app.services.Sec13fService import Sec13fService
            snapshots = await Sec13fService(self.session).history(portfolio.source_key, portfolio.max_positions)
            if not snapshots:
                return None
            events, weights_for = Sources.changes(snapshots)
            return _Plan(portfolio, events, weights_for, {t for _, w in snapshots for t in w}, False, "source_data")
        holdings = (await self.session.execute(
            select(PortfolioHolding).where(PortfolioHolding.portfolio_id == portfolio.id)
        )).scalars().all()
        history = (await self.session.execute(
            select(PortfolioHoldingHistory).where(PortfolioHoldingHistory.portfolio_id == portfolio.id)
        )).scalars().all()
        snapshots = Sources.holdings_history(
            {h.ticker.upper(): float(h.target_pct) for h in holdings},
            [{"day": _aware(h.changed_at).date().isoformat(), "ticker": h.ticker, "change_type": h.change_type,
              "target_pct": h.target_pct, "old_target_pct": h.old_target_pct} for h in history],
            _aware(portfolio.created_at).date().isoformat(),
        )
        if not snapshots:
            return None
        events, weights_for = Sources.changes(snapshots)
        return _Plan(portfolio, events, weights_for, {t for _, w in snapshots for t in w}, False, "holdings_history")

    # ── Prices ──────────────────────────────────────────────────────────────

    async def sync_prices(self, symbols: list[str], start: date, end: date) -> dict:
        """Refresh the histories that are missing or older than REFRESH_AFTER, replacing each
        symbol's series whole. Returns counts; a provider failure stops the run quietly."""
        try:
            provider = self.provider_factory()
        except SourceError as e:
            logger.warning("prices_unavailable", error_type=type(e).__name__)
            provider = None
        if provider is None:
            return {"prices_fetched": 0, "prices_due": len(symbols), "price_source": None}
        stored = {row.ticker: row for row in (await self.session.execute(
            select(PriceHistory).where(PriceHistory.ticker.in_(symbols))
        )).scalars()} if symbols else {}
        now = _now()

        def due(symbol: str) -> bool:
            row = stored.get(symbol)
            if row is None:
                return True
            wait = REFRESH_AFTER if row.status == "ok" else RETRY_MISSING_AFTER
            return now - _aware(row.fetched_at) >= wait or row.source != provider.name

        pending = sorted((s for s in symbols if due(s)), key=lambda s: (s in stored, s))[:MAX_SYMBOLS_PER_RUN]
        fetched = 0
        for i in range(0, len(pending), max(1, provider.batch)):
            chunk = pending[i:i + max(1, provider.batch)]
            try:
                closes = await asyncio.to_thread(provider.daily_closes, chunk, start, end)
            except SourceError as e:
                logger.warning("prices_fetch_failed", provider=provider.name, error_type=type(e).__name__)
                break   # offline or rate-limited; try again next run
            for symbol in chunk:
                series = closes.get(symbol)
                row = stored.get(symbol) or PriceHistory(ticker=symbol)
                row.status = "ok" if series else "missing"
                row.source = provider.name
                row.closes = json.dumps(series, separators=(",", ":")) if series else None
                row.fetched_at = now
                self.session.add(row)
                stored[symbol] = row
                fetched += 1
            await self.session.commit()
        return {"prices_fetched": fetched, "prices_due": len(pending) - fetched, "price_source": provider.name}

    async def load_prices(self, symbols) -> Simulate.Prices:
        rows = (await self.session.execute(
            select(PriceHistory).where(PriceHistory.ticker.in_(list(symbols)), PriceHistory.status == "ok")
        )).scalars().all() if symbols else []
        closes = {}
        for row in rows:
            try:
                closes[row.ticker] = json.loads(row.closes or "{}")
            except ValueError:
                continue
        return Simulate.Prices(closes)

    # ── Results ─────────────────────────────────────────────────────────────

    async def store(self, portfolio: Portfolio, basis: str, result: Optional[dict]) -> None:
        row = await self.session.get(PortfolioPerformance, portfolio.id)
        if result is None:
            if row is not None:
                await self.session.delete(row)
            for field in ("return_1w", "return_1m", "return_3m", "return_6m", "return_1y"):
                setattr(portfolio, field, None)
            portfolio.total_return_pct = None
            return
        row = row or PortfolioPerformance(portfolio_id=portfolio.id)
        row.basis = basis
        row.start_day = date.fromisoformat(result["start"])
        row.end_day = date.fromisoformat(result["end"])
        row.full_period = result["full_period"]
        row.return_pct = Decimal(str(result["return_pct"]))
        row.benchmark_pct = Decimal(str(result["benchmark_pct"])) if result["benchmark_pct"] is not None else None
        row.coverage = Decimal(str(result["coverage"]))
        row.reliable = result["reliable"]
        row.rebalances = result["rebalances"]
        row.series = result["series"]
        row.computed_at = _now()
        self.session.add(row)
        # The marketplace cards show these; an unreliable figure is left blank there.
        periods = dict(result["periods"]) if result["reliable"] else {}
        if periods and periods.get("1y") is None and result["full_period"]:
            # A full-year run starts on the first trading day, a few days short of 365
            # days back, so the 1y look-up finds no base; the whole run is that year.
            periods["1y"] = result["return_pct"]
        for key in ("1w", "1m", "3m", "6m", "1y"):
            value = periods.get(key)
            setattr(portfolio, f"return_{key}", Decimal(str(value)) if value is not None else None)
        portfolio.total_return_pct = Decimal(str(result["return_pct"])) if result["reliable"] else None

    async def get(self, portfolio: Portfolio) -> Optional[dict]:
        row = await self.session.get(PortfolioPerformance, portfolio.id)
        if row is None:
            return None
        return {
            "portfolio_id": portfolio.id, "basis": row.basis, "start": row.start_day, "end": row.end_day,
            "full_period": row.full_period, "return_pct": row.return_pct, "benchmark": Simulate.BENCHMARK,
            "benchmark_pct": row.benchmark_pct, "coverage": row.coverage, "reliable": row.reliable,
            "rebalances": row.rebalances, "series": row.series, "computed_at": row.computed_at,
            "label": HYPOTHETICAL_LABEL if row.basis == "source_data" else CURATED_LABEL,
        }
