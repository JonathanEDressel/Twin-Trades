"""Hedge-fund trackers from SEC Form 13F filings.

Same flow as congress trackers (LEGAL.md A): the fetch stores each tracked fund's latest
13F, `TrackerService.refresh_all(PortfolioSource.sec13f)` re-estimates every fund tracker
and makes a draft when the rounded allocation changes, an admin publishes it, and every
follower swipe-approves their own rebalance. Nothing changes for users automatically.

The weights are each common-stock position's share of the fund's reported value, mapped
from CUSIP to ticker through OpenFIGI, then capped (SEC13F_MAX_WEIGHT) and trimmed to the
largest SEC13F_MAX_POSITIONS. Options, bonds, preferreds and warrants are left out.
"""
import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.congress import Allocation
from app.congress.Common import SourceError
from app.controllers.CongressDbContext import CongressDbContext
from app.helper.Config import settings
from app.helper.ErrorHandler import BadRequestError, NotFoundError
from app.helper.Logger import logger
from app.models.PortfolioModel import Portfolio, PortfolioSource
from app.models.Sec13fModel import Sec13fFiler, Sec13fFiling, Sec13fHolding, SecurityIdentifier
from app.sec13f.Edgar import EdgarClient, FigiClient, parse_cik
from app.sec13f.Parse import days_between, is_common_equity, pick_filings

# Re-ask OpenFIGI about CUSIPs it couldn't match after this long (new listings, renames).
UNMAPPED_RECHECK = timedelta(days=30)
# A fund whose latest 13F is older than this has probably stopped filing.
STALE_DAYS = 200
FUND_MIN_WEIGHT = 0.01

# Notable 13F filers, so an admin needn't look up CIKs. The name shown on the tracker is
# always the one EDGAR returns, not this label.
PRESETS = [
    {"cik": 1067983, "label": "Berkshire Hathaway"},
    {"cik": 1336528, "label": "Pershing Square"},
    {"cik": 1649339, "label": "Scion Asset Management"},
    {"cik": 1350694, "label": "Bridgewater Associates"},
    {"cik": 1061768, "label": "Baupost Group"},
    {"cik": 1536411, "label": "Duquesne Family Office"},
    {"cik": 1079114, "label": "Greenlight Capital"},
    {"cik": 1040273, "label": "Third Point"},
    {"cik": 1167483, "label": "Tiger Global Management"},
    {"cik": 1656456, "label": "Appaloosa"},
    {"cik": 1709323, "label": "Himalaya Capital"},
    {"cik": 1697748, "label": "ARK Investment Management"},
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _day(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _edgar() -> EdgarClient:
    return EdgarClient(settings.SEC_USER_AGENT)


def _figi() -> FigiClient:
    return FigiClient(settings.OPENFIGI_API_KEY)


class Sec13fFetcher:
    """Stores the latest 13F filings for the given funds and maps their CUSIPs."""

    def __init__(self, session: AsyncSession, edgar_factory: Callable[[], EdgarClient] = _edgar,
                 figi_factory: Callable[[], FigiClient] = _figi):
        self.session = session
        self.edgar_factory = edgar_factory
        self.figi_factory = figi_factory

    async def filer_name(self, cik: int) -> str:
        """The fund's name from EDGAR (checks the CIK exists and files 13Fs)."""
        subs = await asyncio.to_thread(self.edgar_factory().submissions, cik)
        if not subs["filings"]:
            raise BadRequestError("EDGAR has no 13F filings for that CIK.")
        return subs["name"] or f"CIK {cik}"

    async def run(self, ciks: list[int]) -> dict:
        db = CongressDbContext(self.session)
        summary = {"filers": 0, "filings": 0, "failed": 0, "mapped": 0}
        last_error = None
        try:
            edgar = self.edgar_factory()
        except SourceError as e:
            ciks, last_error = [], str(e)[:300]
        for cik in ciks:
            try:
                saved, failed = await self.fetch_filer(edgar, cik)
                summary["filers"] += 1
                summary["filings"] += saved
                summary["failed"] += failed
            except SourceError as e:
                await self.session.rollback()
                last_error = f"CIK {cik}: {e}"[:300]
                logger.warning("sec13f_fetch_failed", cik=cik, error_type=type(e).__name__)
        try:
            summary["mapped"] = await self.map_cusips()
        except SourceError as e:
            await self.session.rollback()
            last_error = f"OpenFIGI: {e}"[:300]
            logger.warning("sec13f_figi_failed", error_type=type(e).__name__)
        await db.set_setting("sec13f_last_fetch_at", _now().isoformat())
        await db.set_setting("sec13f_last_error", last_error)
        await self.session.commit()
        return summary

    async def ensure_filer(self, cik: int, name: str) -> Sec13fFiler:
        filer = (await self.session.execute(select(Sec13fFiler).where(Sec13fFiler.cik == cik))).scalar_one_or_none()
        if filer is None:
            filer = Sec13fFiler(cik=cik, name=name or f"CIK {cik}")
            self.session.add(filer)
            await self.session.flush()
        elif name and filer.name != name:
            filer.name = name
        return filer

    async def fetch_filer(self, edgar: EdgarClient, cik: int) -> tuple[int, int]:
        """Store every 13F for the fund's latest SEC13F_HISTORY_QUARTERS periods not stored yet
        (the latest drives the allocation, older ones the hypothetical performance). (saved, failed)"""
        subs = await asyncio.to_thread(edgar.submissions, cik)
        filer = await self.ensure_filer(cik, subs["name"])
        await self.session.commit()
        periods = [f["period"] for f in subs["filings"] if f["period"]]
        if not periods:
            return 0, 0
        keep = set(sorted(set(periods), reverse=True)[:max(1, settings.SEC13F_HISTORY_QUARTERS)])
        wanted = sorted((f for f in subs["filings"] if f["period"] in keep),
                        key=lambda f: (f["period"], f["filed_date"] or ""), reverse=True)
        known = set((await self.session.execute(
            select(Sec13fFiling.accession).where(Sec13fFiling.accession.in_([f["accession"] for f in wanted]))
        )).scalars())
        saved = failed = 0
        for f in wanted:
            if f["accession"] in known:
                continue
            filing = Sec13fFiling(filer_id=filer.id, accession=f["accession"], form=f["form"],
                                  period=_day(f["period"]), filed_date=_day(f["filed_date"]),
                                  is_amendment=f["form"].endswith("/A"))
            try:
                parsed = await asyncio.to_thread(edgar.filing, cik, f["accession"])
            except SourceError as e:
                filing.status, filing.error = "failed", str(e)[:300]
                self.session.add(filing)
                await self.session.commit()
                failed += 1
                continue
            cover = parsed["cover"]
            filing.is_amendment = bool(cover.get("is_amendment")) or filing.is_amendment
            filing.amendment_type = cover.get("amendment_type")
            filing.report_type = cover.get("report_type")
            filing.period = _day(cover.get("period")) or filing.period
            filing.status = "parsed" if parsed["rows"] else "notice"
            filing.row_count = len(parsed["rows"])
            self.session.add(filing)
            await self.session.flush()
            self.session.add_all([
                Sec13fHolding(filing_id=filing.id, cusip=r["cusip"], issuer=r["issuer"], title_class=r["title_class"],
                              value=Decimal(r["value"]), shares=Decimal(r["shares"]) if r.get("shares") else None,
                              share_type=r.get("share_type"), put_call=r.get("put_call"))
                for r in parsed["rows"]
            ])
            await self.session.commit()   # one filing at a time, so a later failure keeps this one
            saved += 1
        return saved, failed

    async def map_cusips(self) -> int:
        """Ask OpenFIGI about stock CUSIPs we hold rows for but haven't matched (or not lately)."""
        held = set((await self.session.execute(
            select(Sec13fHolding.cusip).where(Sec13fHolding.put_call.is_(None)).distinct()
        )).scalars())
        known = {row.cusip: row for row in (await self.session.execute(
            select(SecurityIdentifier).where(SecurityIdentifier.cusip.in_(held))
        )).scalars()} if held else {}
        cutoff = _now() - UNMAPPED_RECHECK
        todo = sorted(c for c in held if c not in known or (known[c].ticker is None and _aware(known[c].checked_at) < cutoff))
        if not todo:
            return 0
        results = await asyncio.to_thread(self.figi_factory().map_cusips, todo)
        for cusip, found in results.items():
            row = known.get(cusip) or SecurityIdentifier(cusip=cusip)
            row.ticker = found["ticker"] if found else None
            row.name = found["name"] if found else None
            row.security_type = found["security_type"] if found else None
            row.checked_at = _now()
            self.session.add(row)
        await self.session.commit()
        return sum(1 for v in results.values() if v)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class Sec13fService:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def filer(self, cik) -> Optional[Sec13fFiler]:
        try:
            cik = parse_cik(cik)
        except ValueError:
            return None
        return (await self.session.execute(select(Sec13fFiler).where(Sec13fFiler.cik == cik))).scalar_one_or_none()

    async def current_filings(self, filer_id: int) -> list[Sec13fFiling]:
        """The filings that make up the fund's latest reported holdings."""
        latest = (await self.session.execute(
            select(func.max(Sec13fFiling.period)).where(Sec13fFiling.filer_id == filer_id,
                                                        Sec13fFiling.status == "parsed")
        )).scalar_one_or_none()
        if latest is None:
            return []
        filings = (await self.session.execute(
            select(Sec13fFiling).where(Sec13fFiling.filer_id == filer_id, Sec13fFiling.period == latest,
                                       Sec13fFiling.status == "parsed")
        )).scalars().all()
        by_acc = {f.accession: f for f in filings}
        chosen = pick_filings([{"accession": f.accession, "filed_date": f.filed_date.isoformat() if f.filed_date else "",
                                "is_amendment": f.is_amendment, "amendment_type": f.amendment_type} for f in filings])
        return [by_acc[c["accession"]] for c in chosen]

    async def _ticker_values(self, rows: list[Sec13fHolding]) -> dict:
        """Reported value by ticker (common stock only), plus what couldn't be used."""
        stock = [r for r in rows if is_common_equity({"put_call": r.put_call, "share_type": r.share_type,
                                                       "title_class": r.title_class})]
        by_cusip: dict[str, dict] = {}
        for r in stock:
            entry = by_cusip.setdefault(r.cusip, {"value": Decimal(0), "issuer": r.issuer})
            entry["value"] += r.value
        ids = {i.cusip: i for i in (await self.session.execute(
            select(SecurityIdentifier).where(SecurityIdentifier.cusip.in_(list(by_cusip)))
        )).scalars()} if by_cusip else {}
        by_ticker: dict[str, dict] = {}
        unmapped_value, unmapped = Decimal(0), []
        for cusip, entry in by_cusip.items():
            ident = ids.get(cusip)
            if not ident or not ident.ticker:
                unmapped_value += entry["value"]
                unmapped.append(entry["issuer"] or cusip)
                continue
            t = by_ticker.setdefault(ident.ticker, {"value": Decimal(0), "issuer": entry["issuer"], "top": Decimal(0)})
            t["value"] += entry["value"]
            if entry["value"] > t["top"]:
                t["top"], t["issuer"] = entry["value"], entry["issuer"]
        return {"total": sum((r.value for r in rows), Decimal(0)), "stock": stock, "by_cusip": by_cusip,
                "by_ticker": by_ticker, "unmapped": unmapped, "unmapped_value": unmapped_value}

    @staticmethod
    def _weights(by_ticker: dict, max_positions: int) -> dict[str, float]:
        raw = {t: float(v["value"]) for t, v in by_ticker.items() if v["value"] > 0}
        return Allocation.cap_and_floor(raw, max_positions, max_weight=settings.SEC13F_MAX_WEIGHT,
                                        min_weight=FUND_MIN_WEIGHT) if raw else {}

    async def history(self, cik, max_positions: Optional[int] = None) -> list[tuple[str, dict[str, float]]]:
        """[(day it became public, weights)] for every stored filing: what a follower would
        have held from each filing date on (the newest period known by then, with the
        amendments filed by then)."""
        filer = await self.filer(cik)
        if filer is None:
            return []
        max_positions = max_positions or settings.SEC13F_MAX_POSITIONS
        filings = (await self.session.execute(
            select(Sec13fFiling).where(Sec13fFiling.filer_id == filer.id, Sec13fFiling.status == "parsed",
                                       Sec13fFiling.filed_date.isnot(None), Sec13fFiling.period.isnot(None))
        )).scalars().all()
        rows_by_filing: dict[int, list] = {}
        if filings:
            for r in (await self.session.execute(
                select(Sec13fHolding).where(Sec13fHolding.filing_id.in_([f.id for f in filings]))
            )).scalars():
                rows_by_filing.setdefault(r.filing_id, []).append(r)
        out = []
        for day in sorted({f.filed_date for f in filings}):
            known = [f for f in filings if f.filed_date <= day]
            period = max(f.period for f in known)
            same = [f for f in known if f.period == period]
            by_acc = {f.accession: f for f in same}
            chosen = pick_filings([{"accession": f.accession, "filed_date": f.filed_date.isoformat(),
                                    "is_amendment": f.is_amendment, "amendment_type": f.amendment_type} for f in same])
            rows = [r for c in chosen for r in rows_by_filing.get(by_acc[c["accession"]].id, [])]
            weights = self._weights((await self._ticker_values(rows))["by_ticker"], max_positions)
            if weights:
                out.append((day.isoformat(), weights))
        return out

    async def estimate(self, cik, max_positions: Optional[int] = None) -> dict:
        filer = await self.filer(cik)
        if filer is None:
            raise NotFoundError("No 13F data for this fund yet")
        filings = await self.current_filings(filer.id)
        max_positions = max_positions or settings.SEC13F_MAX_POSITIONS
        base = {"label": filer.name, "weights": [], "warnings": [], "draft_method": {"label": filer.name}}
        if not filings:
            return base
        rows = (await self.session.execute(
            select(Sec13fHolding).where(Sec13fHolding.filing_id.in_([f.id for f in filings]))
        )).scalars().all()
        values = await self._ticker_values(rows)
        total, stock, by_cusip, by_ticker = values["total"], values["stock"], values["by_cusip"], values["by_ticker"]
        unmapped, unmapped_value = values["unmapped"], values["unmapped_value"]
        raw = {t: float(v["value"]) for t, v in by_ticker.items() if v["value"] > 0}
        weights = self._weights(by_ticker, max_positions)
        period = filings[0].period.isoformat() if filings[0].period else None
        filed = max((f.filed_date for f in filings if f.filed_date), default=None)
        filed_iso = filed.isoformat() if filed else None
        pct = (lambda part: round(float(part / total * 100), 1)) if total > 0 else (lambda part: 0.0)
        non_stock_value = total - sum((r.value for r in stock), Decimal(0))
        kept_value = sum((by_ticker[t]["value"] for t in weights), Decimal(0))

        warnings = []
        if unmapped:
            warnings.append({"code": "UNMAPPED", "text": f"{len(unmapped)} holding(s), {pct(unmapped_value)}% of reported "
                                                         "value, have no US ticker match and aren't included: "
                                                         + ", ".join(sorted(unmapped)[:8])})
        if non_stock_value > 0:
            warnings.append({"code": "NON_EQUITY", "text": f"{pct(non_stock_value)}% of reported value is options, bonds, "
                                                           "preferreds or warrants, which are left out."})
        if len(raw) > len(weights):
            warnings.append({"code": "LEFT_OUT", "text": f"{len(raw) - len(weights)} smaller position(s) were left out "
                                                         f"(top {max_positions} kept), {pct(total - kept_value - unmapped_value - non_stock_value)}% "
                                                         "of reported value."})
        if any(f.is_amendment for f in filings):
            warnings.append({"code": "AMENDED", "text": "Includes an amendment to the original filing."})
        age = days_between(period, date.today().isoformat())
        if age is not None and age > STALE_DAYS:
            warnings.append({"code": "STALE", "text": f"The latest 13F is for the quarter ending {period}; "
                                                      "the fund may have stopped filing."})
        return {
            "label": filer.name,
            "weights": [{"ticker": t, "weight": w, "asset_name": by_ticker[t]["issuer"]}
                        for t, w in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))],
            "warnings": warnings,
            "draft_method": {
                "label": filer.name, "kind": "fund", "cik": filer.cik, "period": period, "last_disclosed": filed_iso,
                "avg_lag_days": days_between(period, filed_iso), "positions_reported": len(by_cusip),
                "max_positions": max_positions, "coverage_pct": pct(kept_value),
            },
        }

    async def create_tracker(self, actor_id: int, cik: int, name: Optional[str], description: Optional[str],
                             max_positions: Optional[int], fetcher: Optional[Sec13fFetcher] = None) -> Portfolio:
        """A new private fund tracker. Its first draft comes from the next fetch."""
        if not settings.SEC_USER_AGENT and fetcher is None:
            raise BadRequestError("Set SEC_USER_AGENT (with a contact email) before adding fund trackers.")
        fetcher = fetcher or Sec13fFetcher(self.session)
        try:
            fund_name = await fetcher.filer_name(cik)
        except SourceError:
            raise BadRequestError("Couldn't reach SEC EDGAR for that CIK. Check it and try again.")
        await fetcher.ensure_filer(cik, fund_name)
        portfolio = Portfolio(name=(name or f"{fund_name} Tracker")[:200], description=description, is_active=False,
                              created_by_id=actor_id, source=PortfolioSource.sec13f, source_type="fund",
                              source_key=str(cik), max_positions=max_positions)
        self.session.add(portfolio)
        await self.session.flush()
        from app.services.ChangeLogService import ChangeLogService
        await ChangeLogService(self.session).record(actor_id=actor_id, entity_type="portfolio", entity_id=portfolio.id,
                                                    action="create_tracker", detail="source=sec13f fund")
        await self.session.commit()
        return portfolio

    async def tracked_ciks(self) -> list[int]:
        keys = (await self.session.execute(
            select(Portfolio.source_key).where(Portfolio.source == PortfolioSource.sec13f).distinct()
        )).scalars()
        out = []
        for k in keys:
            try:
                out.append(parse_cik(k))
            except ValueError:
                continue
        return sorted(set(out))

    async def status(self) -> dict:
        db = CongressDbContext(self.session)
        return {
            "fetch_enabled": settings.SEC13F_FETCH_ENABLED,
            "configured": bool(settings.SEC_USER_AGENT),
            "figi_key": bool(settings.OPENFIGI_API_KEY),
            "last_fetch_at": await db.get_setting("sec13f_last_fetch_at"),
            "last_error": await db.get_setting("sec13f_last_error"),
            "tracked": len(await self.tracked_ciks()),
        }

    def presets(self) -> list[dict]:
        return list(PRESETS)
