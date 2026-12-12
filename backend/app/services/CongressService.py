"""Congress trackers: fetching disclosures, estimating allocations, and admin-reviewed drafts.

Flow (LEGAL.md A, nothing changes for users automatically):
  1. `CongressFetcher.run` stores new filings (House always; Senate only when enabled).
  2. `TrackerService.refresh_all` re-estimates every congress portfolio. When the rounded
     allocation changes, it saves a draft and tells the admins.
  3. An admin reviews the draft and publishes it; publishing replaces the holdings and
     gives each follower a rebalance to review and swipe-approve.

The parsers and HTTP client are synchronous (requests); they run in a worker thread so
the event loop stays free. Downloaded files are parsed in a separate process
(app/congress/Isolated.py).
"""
import asyncio
import base64
import json
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal
from typing import Callable, Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.congress import Allocation, Photos
from app.congress.Common import PoliteSession, SourceError, sanitize_holding, sanitize_trade
from app.congress.HouseAnnualSource import HouseAnnualSource
from app.congress.HouseSource import HouseSource
from app.congress.Legislators import Matcher, fetch_legislators, fold
from app.controllers.CongressDbContext import CongressDbContext
from app.helper.Config import settings
from app.helper.ErrorHandler import AppError, BadRequestError, NotFoundError
from app.helper.Logger import logger
from app.models.CongressModel import DraftStatus, PortfolioAllocationDraft
from app.models.PortfolioModel import Portfolio, PortfolioSource

LEGISLATORS_MAX_AGE = timedelta(days=7)

GROUPS = {
    "all": "All of Congress",
    "party:D": "Democrats",
    "party:R": "Republicans",
    "chamber:house": "House",
    "chamber:senate": "Senate",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def lookback_start(months: int, today: Optional[date] = None) -> date:
    today = today or date.today()
    return today - timedelta(days=int(months * 30.5))


def _member_record(legislator: Optional[dict], chamber: str, name: str, state: Optional[str],
                   first: str, last: str, district: Optional[int] = None) -> dict:
    if legislator:
        return {"member_key": legislator["bioguide_id"], "bioguide_id": legislator["bioguide_id"],
                "name": legislator["name"], "party": legislator["party"], "chamber": legislator["chamber"],
                "state": legislator["state"], "district": legislator["district"], "title": legislator.get("title")}
    # Not in the current-members list (e.g. left office): keep them, party unknown.
    return {"member_key": f"{chamber}:{state or ''}:{fold(last)}:{fold(first)}", "bioguide_id": None,
            "name": name, "party": None, "chamber": chamber, "state": state, "district": district}


def _newest_per_filer(filings: list[dict]) -> list[dict]:
    """Only each filer's latest annual report is needed (amendments are filed later and win)."""
    newest: dict[tuple, dict] = {}
    for f in filings:
        key = (fold(f.get("last") or ""), fold(f.get("first") or ""), f.get("state_district") or f.get("state") or "")
        rank = (f.get("year") or 0, f.get("filed_date") or "")
        if key not in newest or rank > (newest[key].get("year") or 0, newest[key].get("filed_date") or ""):
            newest[key] = f
    return list(newest.values())


# ── Fetching ────────────────────────────────────────────────────────────────

class CongressFetcher:
    """Pulls filings we haven't stored yet, newest first, one commit per filing (so a run
    that stops partway keeps what it got and the rest is fetched next time)."""

    def __init__(self, session: AsyncSession, http: Optional[PoliteSession] = None,
                 sources: Optional[list] = None, should_stop: Callable[[], bool] = lambda: False):
        self.session = session
        self.db = CongressDbContext(session)
        self.http = http or PoliteSession()
        self.sources = sources
        self.should_stop = should_stop
        self._matcher: Optional[Matcher] = None
        self.errors: list[str] = []

    async def matcher(self) -> Matcher:
        """Current members, refreshed at most weekly."""
        if self._matcher is None:
            legislators = None
            fetched_at = await self.db.get_setting("congress_legislators_at")
            cached = await self.db.get_setting("congress_legislators_json")
            if fetched_at and cached:
                try:
                    if _now() - datetime.fromisoformat(fetched_at) < LEGISLATORS_MAX_AGE:
                        legislators = json.loads(cached)
                except ValueError:
                    legislators = None
            if legislators is None:
                legislators = await asyncio.to_thread(fetch_legislators, self.http)
                await self.db.set_setting("congress_legislators_json", json.dumps(legislators))
                await self.db.set_setting("congress_legislators_at", _now().isoformat())
                await self.session.commit()
            self._matcher = Matcher(legislators)
        return self._matcher

    async def run(self, include_senate: Optional[bool] = None) -> dict:
        include_senate = settings.CONGRESS_SENATE_ENABLED if include_senate is None else include_senate
        start = lookback_start(settings.CONGRESS_LOOKBACK_MONTHS)
        summary: dict = {"failed": 0}
        sources = self.sources
        if sources is None:
            # Trade reports first, so the members whose annual reports matter are known.
            sources = [HouseSource(self.http), HouseAnnualSource(self.http)]
            if include_senate:
                from app.congress.SenateSource import SenateAnnualSource, SenateSource
                sources += [SenateSource(self.http), SenateAnnualSource(self.http)]
        finished = 0
        for source in sources:
            if self.should_stop():
                break
            try:
                summary[source.name] = await self._run_source(source, start)
                finished += 1
            except SourceError as e:
                await self.session.rollback()
                self.errors.append(f"{source.name}: {e}")
                logger.warning("congress_source_failed", source=source.name, error_type="SourceError")
            except Exception as e:  # noqa: BLE001 - one source failing mustn't stop the others
                await self.session.rollback()
                self.errors.append(f"{source.name}: unexpected error")
                logger.error("congress_source_failed", source=source.name, error_type=type(e).__name__)
        summary["failed"] = len(self.errors)
        summary["complete"] = not self.should_stop() and (finished > 0 or not sources)
        await self.db.set_setting("congress_last_error", "; ".join(self.errors)[:1000] or None)
        if summary["complete"]:
            await self.db.set_setting("congress_last_fetch_at", _now().isoformat())
        await self.session.commit()
        return summary

    async def _run_source(self, source, start: date) -> int:
        known = await self.db.known_source_ids(source.name, getattr(source, "parser_version", 1),
                                               getattr(source, "reparse_parsed", False))
        listed = await asyncio.to_thread(source.list_filings_since, start)
        listed = [f for f in listed if (f.get("filed_date") or "9999") >= start.isoformat()]
        holdings = getattr(source, "kind", "trades") == "holdings"
        if holdings:
            listed = _newest_per_filer(listed)
        filings = [f for f in listed if f["source_id"] not in known]
        filings.sort(key=lambda f: f.get("filed_date") or "", reverse=True)
        saved = 0
        for filing in filings:
            if self.should_stop():
                break
            stored = await (self._save_holdings(source, filing, start) if holdings else self._save(source, filing))
            await self.session.commit()
            saved += 1 if stored else 0
        if filings:
            logger.info("congress_filings_stored", source=source.name, stored=saved, new=len(filings))
        return saved

    async def _member_for(self, source, filing: dict) -> dict:
        matcher = await self.matcher()
        name = f"{filing['first']} {filing['last']}".strip()
        if source.name.startswith("house"):
            legislator = matcher.house(filing["state_district"], filing["first"], filing["last"])
            state = filing["state_district"][:2] or None
            district = filing["state_district"][2:]
            return _member_record(legislator, "house", name, state, filing["first"], filing["last"],
                                  int(district) if district.isdigit() else None)
        legislator = matcher.senate(filing.get("state"), filing["first"], filing["last"])
        return _member_record(legislator, "senate", name, filing.get("state"), filing["first"], filing["last"])

    async def _save(self, source, filing: dict) -> bool:
        record = await self._member_for(source, filing)
        member_id = await self.db.upsert_member(record)
        url = source.filing_url(filing)
        version = getattr(source, "parser_version", 1)
        try:
            trades = await asyncio.to_thread(source.fetch_trades, filing)
        except SourceError as e:
            # Not stored, so it's tried again next run.
            self.errors.append(f"{source.name} filing {filing['source_id']}: {e}")
            return False
        except Exception as e:  # noqa: BLE001
            logger.error("congress_filing_failed", source=source.name, source_id=filing["source_id"],
                         error_type=type(e).__name__)
            await self.db.save_filing(source.name, filing["source_id"], member_id, record["name"],
                                      filing.get("filed_date"), url, "failed", [], error=type(e).__name__,
                                      parser_version=version)
            return True
        trades = [t for t in (sanitize_trade(t) for t in trades) if t]
        status = "parsed" if trades else ("empty" if filing.get("electronic", True) else "unparseable")
        await self.db.save_filing(source.name, filing["source_id"], member_id, record["name"], filing.get("filed_date"),
                                  url, status, trades, parser_version=version)
        return True

    async def _save_holdings(self, source, filing: dict, start: date) -> bool:
        """A member's annual report, if they're one we estimate (trades in the look-back window).
        Others are skipped without downloading and looked at again next run."""
        record = await self._member_for(source, filing)
        member_id = await self.db.member_id_for_key(record["member_key"])
        if member_id is None or not await self.db.has_trades_since(member_id, start):
            return False
        url = source.filing_url(filing)
        version = getattr(source, "parser_version", 1)
        try:
            parsed = await asyncio.to_thread(source.fetch_holdings, filing)
        except SourceError as e:
            self.errors.append(f"{source.name} {filing['source_id']}: {e}")
            return False
        except Exception as e:  # noqa: BLE001
            logger.error("congress_filing_failed", source=source.name, source_id=filing["source_id"],
                         error_type=type(e).__name__)
            await self.db.save_holdings(source.name, filing["source_id"], member_id, record["name"],
                                        filing.get("filed_date"), url, "failed", None, [], parser_version=version)
            return True
        year = parsed.get("year") or filing.get("year")
        holdings = [h for h in (sanitize_holding(h) for h in parsed.get("holdings") or []) if h]
        status = "parsed" if holdings and year else ("empty" if filing.get("electronic", True) else "unparseable")
        await self.db.save_holdings(source.name, filing["source_id"], member_id, record["name"], filing.get("filed_date"),
                                    url, status, f"{year}-12-31" if year else None, holdings, parser_version=version)
        return True


async def sync_photos(session: AsyncSession, http: Optional[PoliteSession] = None, limit: int = Photos.BATCH) -> int:
    """Download portraits that are missing or stale. Returns how many were checked."""
    db = CongressDbContext(session)
    now = _now()
    wanted = []
    for row in await db.photo_candidates():
        fetched = row["fetched_at"]
        if fetched is not None and fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        age_limit = Photos.REFRESH_FOUND if row["status"] == "ok" else Photos.RETRY_MISSING
        if fetched is None or now - fetched >= age_limit:
            wanted.append(row["bioguide_id"])
    http = http or PoliteSession()
    checked = 0
    for bioguide_id in wanted[:limit]:
        try:
            status, data = await asyncio.to_thread(Photos.fetch_photo, http, bioguide_id)
        except SourceError:
            break   # offline or the host is struggling; try again next run
        await db.save_photo(bioguide_id, status, base64.b64decode(data) if data else None)
        await session.commit()
        checked += 1
    return checked


# ── Estimates and drafts ────────────────────────────────────────────────────

def pcts_from_weights(weights: dict[str, float]) -> dict[str, Decimal]:
    """Weights (fractions) to target percentages with 2 decimals that add up to exactly
    100.00 (largest remainder), as portfolio holdings require."""
    total = sum(w for w in weights.values() if w > 0)
    if total <= 0:
        return {}
    cents = {t: Decimal(str(w / total)) * 10000 for t, w in weights.items() if w > 0}
    floors = {t: int(c.to_integral_value(rounding=ROUND_DOWN)) for t, c in cents.items()}
    short = 10000 - sum(floors.values())
    for t in sorted(cents, key=lambda t: (-(cents[t] - floors[t]), t))[:short]:
        floors[t] += 1
    return {t: (Decimal(c) / 100).quantize(Decimal("0.01")) for t, c in floors.items() if c > 0}


def _warnings(estimate: dict, unparseable: int, members_total: int) -> list[dict]:
    out = []
    method = estimate.get("method") or {}
    if unparseable:
        out.append({"code": "UNPARSEABLE", "text": f"{unparseable} filing(s) couldn't be read (scanned paper) "
                                                    "and aren't included."})
    if members_total and estimate.get("members_used", 0) < members_total:
        out.append({"code": "COVERAGE", "text": f"{estimate.get('members_used', 0)} of {members_total} members "
                                                 "hold something the estimate could use."})
    if method.get("left_out_count"):
        out.append({"code": "LEFT_OUT", "text": f"{method['left_out_count']} smaller position(s) were left out "
                                                 f"(top {method.get('max_positions')} kept)."})
    if method.get("sold_out"):
        out.append({"code": "SOLD_OUT", "text": "Bought then fully sold: " + ", ".join(method["sold_out"][:10])})
    options = [w["ticker"] for w in estimate.get("weights", []) if w.get("via_options_pct", 0) >= 0.5]
    if options:
        out.append({"code": "OPTIONS", "text": "Mostly estimated from call options: " + ", ".join(options)})
    lag = estimate.get("avg_lag_days")
    if lag is not None and lag > 45:
        out.append({"code": "LAG", "text": f"Trades were disclosed {lag} days after they happened, on average."})
    return out


class TrackerService:

    def __init__(self, session: AsyncSession):
        self.session = session
        self.db = CongressDbContext(session)

    @staticmethod
    def member_label(m: dict) -> str:
        party = m.get("party") or "?"
        where = m.get("state") or ""
        if m.get("chamber") == "house" and m.get("district") is not None:
            where = f"{where}-{m['district']}"
        return f"{m['name']} ({party}-{where})" if where else m["name"]

    async def members_for(self, source_type: str, source_key: str, start: date) -> tuple[list[int], str]:
        """The member ids a member or group tracker follows, and its label."""
        include_senate = settings.CONGRESS_SENATE_ENABLED
        if source_type == "member":
            try:
                member = await self.db.get_member(int(source_key))
            except (TypeError, ValueError):
                member = None
            if not member or (member["chamber"] == "senate" and not include_senate):
                raise NotFoundError("Member not found")
            member_ids, label = [member["id"]], self.member_label(member)
        elif source_type == "group" and source_key in GROUPS:
            if source_key == "chamber:senate" and not include_senate:
                raise NotFoundError("Group not available")
            member_ids = await self.db.member_ids_for_group(source_key, start, include_senate)
            label = GROUPS[source_key]
        else:
            raise BadRequestError("Unknown tracker")
        return member_ids, label

    async def estimate(self, source_type: str, source_key: str, max_positions: Optional[int] = None) -> dict:
        """The estimated allocation for a member or group, with how it was worked out."""
        start = lookback_start(settings.CONGRESS_LOOKBACK_MONTHS)
        member_ids, label = await self.members_for(source_type, source_key, start)
        by_member: dict[int, list[dict]] = {mid: [] for mid in member_ids}
        for t in await self.db.trades_for_members(member_ids, start):
            by_member[t["member_id"]].append(t)
        result = Allocation.estimate(by_member, max_positions or settings.CONGRESS_MAX_POSITIONS,
                                     baselines=await self.db.baselines(member_ids, start))
        result["label"] = label
        result["members_total"] = len(member_ids)
        result["unparseable"] = await self.db.unparseable_count(member_ids, start)
        return result

    async def create_tracker(self, actor_id: int, source_type: str, source_key: str, name: Optional[str],
                             description: Optional[str], max_positions: Optional[int]) -> tuple[Portfolio, Optional[PortfolioAllocationDraft]]:
        """A new congress portfolio, private until an admin publishes its first allocation
        and makes it public."""
        estimate = await self.estimate(source_type, source_key, max_positions)
        if not estimate["weights"]:
            raise BadRequestError(
                f"No stock trades in the last {settings.CONGRESS_LOOKBACK_MONTHS} months to build a portfolio from."
            )
        portfolio = Portfolio(
            name=(name or f"{estimate['label']} Tracker")[:200], description=description, is_active=False,
            created_by_id=actor_id, source=PortfolioSource.congress, source_type=source_type,
            source_key=str(source_key), max_positions=max_positions,
        )
        self.session.add(portfolio)
        await self.session.flush()
        draft = await self._draft_from(portfolio, estimate)
        from app.services.ChangeLogService import ChangeLogService
        await ChangeLogService(self.session).record(actor_id=actor_id, entity_type="portfolio", entity_id=portfolio.id,
                                                    action="create_tracker", detail=f"source=congress {source_type}")
        await self.session.commit()
        return portfolio, draft

    async def refresh(self, portfolio: Portfolio) -> Optional[PortfolioAllocationDraft]:
        """Re-estimate one tracker; a draft only when the rounded allocation changed."""
        if portfolio.source == PortfolioSource.sec13f:
            from app.services.Sec13fService import Sec13fService
            estimate = await Sec13fService(self.session).estimate(portfolio.source_key, portfolio.max_positions)
        else:
            estimate = await self.estimate(portfolio.source_type, portfolio.source_key, portfolio.max_positions)
        return await self._draft_from(portfolio, estimate)

    async def _draft_from(self, portfolio: Portfolio, estimate: dict) -> Optional[PortfolioAllocationDraft]:
        weights = {w["ticker"]: w["weight"] for w in estimate["weights"]}
        if not weights:
            return None
        allocation_hash = Allocation.allocation_hash(weights)
        if allocation_hash == portfolio.allocation_hash:
            return None
        same = (await self.session.execute(
            select(PortfolioAllocationDraft.id).where(
                PortfolioAllocationDraft.portfolio_id == portfolio.id,
                PortfolioAllocationDraft.allocation_hash == allocation_hash,
                # Already waiting, or an admin turned this exact allocation down. (Drafts
                # superseded automatically have no reviewer and may come back.)
                (PortfolioAllocationDraft.status == DraftStatus.draft)
                | ((PortfolioAllocationDraft.status == DraftStatus.discarded)
                   & PortfolioAllocationDraft.reviewed_by_id.isnot(None)),
            ).limit(1)
        )).first()
        if same:
            return None
        open_drafts = (await self.session.execute(
            select(PortfolioAllocationDraft).where(PortfolioAllocationDraft.portfolio_id == portfolio.id,
                                                   PortfolioAllocationDraft.status == DraftStatus.draft)
        )).scalars().all()
        for d in open_drafts:   # superseded by the newer estimate
            d.status = DraftStatus.discarded
            d.reviewed_at = _now()
        pcts = pcts_from_weights(weights)
        rows = {w["ticker"]: w for w in estimate["weights"]}
        draft = PortfolioAllocationDraft(
            portfolio_id=portfolio.id,
            holdings=[{"ticker": t, "target_pct": str(p), "asset_name": rows[t].get("asset_name") or "",
                       "trades": rows[t].get("trades", 0), "holders": rows[t].get("holders", 0),
                       "last_traded": rows[t].get("last_traded")}
                      for t, p in sorted(pcts.items(), key=lambda kv: (-kv[1], kv[0]))],
            allocation_hash=allocation_hash,
            # Fund (13F) estimates carry their own method and warnings.
            method=estimate.get("draft_method") or {
                **(estimate.get("method") or {}), "label": estimate.get("label"),
                "members_used": estimate.get("members_used"), "trade_count": estimate.get("trade_count"),
                "last_disclosed": estimate.get("last_disclosed"), "avg_lag_days": estimate.get("avg_lag_days")},
            warnings=(estimate["warnings"] if "warnings" in estimate
                      else _warnings(estimate, estimate.get("unparseable", 0), estimate.get("members_total", 0))),
            status=DraftStatus.draft,
        )
        self.session.add(draft)
        await self.session.flush()
        return draft

    async def refresh_all(self, source: PortfolioSource = PortfolioSource.congress) -> int:
        """Re-estimate every tracker from `source`. Returns how many new drafts were made."""
        # Ids, not rows: a rollback after one tracker fails expires every loaded row.
        portfolio_ids = (await self.session.execute(
            select(Portfolio.id).where(Portfolio.source == source).order_by(Portfolio.id)
        )).scalars().all()
        made = 0
        for portfolio_id in portfolio_ids:
            try:
                portfolio = await self.session.get(Portfolio, portfolio_id, populate_existing=True)
                if portfolio is None:
                    continue
                if await self.refresh(portfolio):
                    made += 1
                await self.session.commit()
            except (NotFoundError, BadRequestError):
                await self.session.rollback()   # e.g. a Senate tracker while Senate is off
            except Exception as e:  # noqa: BLE001 - one tracker mustn't stop the rest
                await self.session.rollback()
                logger.error("tracker_refresh_failed", portfolio_id=portfolio_id, error_type=type(e).__name__)
        if made:
            await self._notify_admins(made)
        return made

    async def _notify_admins(self, count: int) -> None:
        from app.models.UserModel import User, UserRole
        from app.services.PushService import PushService
        admins = (await self.session.execute(
            select(User).where(User.role.in_((UserRole.admin, UserRole.ultimate_admin)), User.is_active.is_(True),
                               User.deleted_at.is_(None), User.apns_device_token.isnot(None))
        )).scalars().all()
        tokens = [a.apns_device_token for a in admins]
        logger.info("tracker_drafts_ready", drafts=count, admins_notified=len(tokens))
        if tokens:
            try:
                await PushService().send_bulk(tokens, "Tracker updates to review",
                                              f"{count} tracker portfolio update(s) are waiting for review.",
                                              {"deep_link": "twintrades://admin/congress"})
            except Exception as e:  # noqa: BLE001
                logger.warning("tracker_notify_failed", error_type=type(e).__name__)

    # ── Review ──────────────────────────────────────────────────────────────

    async def get_draft(self, draft_id: int) -> tuple[PortfolioAllocationDraft, Portfolio]:
        draft = await self.session.get(PortfolioAllocationDraft, draft_id)
        if draft is None:
            raise NotFoundError("Draft not found")
        portfolio = await self.session.get(Portfolio, draft.portfolio_id)
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        return draft, portfolio

    async def publish(self, actor_id: int, draft_id: int) -> Portfolio:
        """Replace the tracker's holdings with the draft's. Followers get a rebalance to review."""
        draft, portfolio = await self.get_draft(draft_id)
        # Claim the draft first so two admins can't both publish it.
        claimed = await self.session.execute(
            update(PortfolioAllocationDraft)
            .where(PortfolioAllocationDraft.id == draft_id, PortfolioAllocationDraft.status == DraftStatus.draft)
            .values(status=DraftStatus.published, reviewed_by_id=actor_id, reviewed_at=_now())
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            raise AppError(409, "This draft was already reviewed.", code="DRAFT_REVIEWED")
        portfolio.allocation_hash = draft.allocation_hash
        await self.session.flush()
        from app.services.ChangeLogService import ChangeLogService
        await ChangeLogService(self.session).record(actor_id=actor_id, entity_type="allocation_draft",
                                                    entity_id=draft_id, action="publish",
                                                    detail=f"portfolio_id={portfolio.id}")
        from app.services.AdminService import AdminService
        # Records history and the change log, commits, then creates the followers' rebalance.
        await AdminService(self.session).update_holdings(
            actor_id, portfolio.id, [{"ticker": h["ticker"], "target_pct": h["target_pct"]} for h in draft.holdings]
        )
        return portfolio

    async def discard(self, actor_id: int, draft_id: int) -> None:
        claimed = await self.session.execute(
            update(PortfolioAllocationDraft)
            .where(PortfolioAllocationDraft.id == draft_id, PortfolioAllocationDraft.status == DraftStatus.draft)
            .values(status=DraftStatus.discarded, reviewed_by_id=actor_id, reviewed_at=_now())
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            raise AppError(409, "This draft was already reviewed.", code="DRAFT_REVIEWED")
        from app.services.ChangeLogService import ChangeLogService
        await ChangeLogService(self.session).record(actor_id=actor_id, entity_type="allocation_draft",
                                                    entity_id=draft_id, action="discard")
        await self.session.commit()

    # ── Read models ─────────────────────────────────────────────────────────

    @staticmethod
    def photo_url(bioguide_id: Optional[str]) -> Optional[str]:
        return f"/congress/photos/{bioguide_id}" if bioguide_id else None

    async def list_members(self, search: Optional[str]) -> list[dict]:
        start = lookback_start(settings.CONGRESS_LOOKBACK_MONTHS)
        members = await self.db.list_members(start, settings.CONGRESS_SENATE_ENABLED, search)
        # Only link portraits that are stored; the app shows initials for the rest.
        stored = await self.db.stored_photos([m["bioguide_id"] for m in members])
        return [{**m, "photo_url": self.photo_url(m["bioguide_id"]) if m["bioguide_id"] in stored else None}
                for m in members]

    def groups(self) -> list[dict]:
        return [{"key": k, "label": v} for k, v in GROUPS.items()
                if k != "chamber:senate" or settings.CONGRESS_SENATE_ENABLED]

    async def status(self) -> dict:
        from sqlalchemy import func
        open_drafts = (await self.session.execute(
            select(func.count(PortfolioAllocationDraft.id)).where(PortfolioAllocationDraft.status == DraftStatus.draft)
        )).scalar_one()
        return {
            "fetch_enabled": settings.CONGRESS_FETCH_ENABLED,
            "senate_enabled": settings.CONGRESS_SENATE_ENABLED,
            "last_fetch_at": await self.db.get_setting("congress_last_fetch_at"),
            "last_error": await self.db.get_setting("congress_last_error"),
            "open_drafts": open_drafts,
        }

    async def info(self, portfolio: Portfolio):
        """TrackerInfo for a congress portfolio (None for curated ones)."""
        from app.schemas.Congress import FUND_DATA_LIMITS, FUND_DISCLAIMER, TrackerInfo
        if portfolio.source not in (PortfolioSource.congress, PortfolioSource.sec13f):
            return None
        published = (await self.session.execute(
            select(PortfolioAllocationDraft)
            .where(PortfolioAllocationDraft.portfolio_id == portfolio.id,
                   PortfolioAllocationDraft.status == DraftStatus.published)
            .order_by(PortfolioAllocationDraft.reviewed_at.desc(), PortfolioAllocationDraft.id.desc())
            .limit(1)
        )).scalar_one_or_none()
        method = (published.method if published else None) or {}
        if portfolio.source == PortfolioSource.sec13f:
            return TrackerInfo(
                kind="fund", label=method.get("label") or portfolio.name, period=method.get("period"),
                last_disclosed=method.get("last_disclosed"), avg_lag_days=method.get("avg_lag_days"),
                max_positions=method.get("max_positions"), updated_at=published.reviewed_at if published else None,
                disclaimer=FUND_DISCLAIMER, data_limits=FUND_DATA_LIMITS,
            )
        info = TrackerInfo(
            kind=portfolio.source_type or "member",
            label=method.get("label") or portfolio.name,
            last_disclosed=method.get("last_disclosed"),
            avg_lag_days=method.get("avg_lag_days"),
            members_used=method.get("members_used"),
            trade_count=method.get("trade_count"),
            window_months=method.get("window_months"),
            max_positions=method.get("max_positions"),
            updated_at=published.reviewed_at if published else None,
        )
        if portfolio.source_type == "member" and (portfolio.source_key or "").isdigit():
            member = await self.db.get_member(int(portfolio.source_key))
            if member:
                info.party, info.chamber, info.state = member["party"], member["chamber"], member["state"]
                if member["bioguide_id"] in await self.db.stored_photos([member["bioguide_id"]]):
                    info.photo_url = self.photo_url(member["bioguide_id"])
        return info

    async def _followers(self, portfolio_id: int) -> int:
        from sqlalchemy import func
        from app.models.PortfolioModel import UserPortfolio
        return (await self.session.execute(
            select(func.count(func.distinct(UserPortfolio.user_id)))
            .where(UserPortfolio.portfolio_id == portfolio_id, UserPortfolio.left_at.is_(None))
        )).scalar_one()

    async def _diff(self, portfolio_id: int, draft: PortfolioAllocationDraft) -> list[dict]:
        from app.controllers.PortfolioDbContext import PortfolioDbContext
        current = {h.ticker.upper(): Decimal(str(h.target_pct))
                   for h in await PortfolioDbContext(self.session).find_holdings(portfolio_id)}
        proposed = {h["ticker"].upper(): Decimal(h["target_pct"]) for h in draft.holdings}
        rows = []
        for ticker in sorted(set(current) | set(proposed)):
            old, new = current.get(ticker), proposed.get(ticker)
            change = ("added" if old is None else "removed" if new is None
                      else "same" if abs(old - new) < Decimal("0.01") else "changed")
            rows.append({"ticker": ticker, "current_pct": old, "new_pct": new, "change": change})
        order = {"changed": 0, "added": 1, "removed": 2, "same": 3}
        return sorted(rows, key=lambda r: (order[r["change"]], r["ticker"]))

    def _summary(self, draft: PortfolioAllocationDraft, portfolio: Portfolio, diff: list[dict]) -> dict:
        return {
            "id": draft.id, "portfolio_id": portfolio.id, "portfolio_name": portfolio.name,
            "portfolio_is_active": portfolio.is_active, "status": draft.status.value, "created_at": draft.created_at,
            "positions": len(draft.holdings), "changes": sum(1 for r in diff if r["change"] != "same"),
            "warnings": len(draft.warnings or []),
        }

    async def list_drafts(self, status: DraftStatus = DraftStatus.draft, limit: int = 50) -> list[dict]:
        rows = (await self.session.execute(
            select(PortfolioAllocationDraft, Portfolio)
            .join(Portfolio, Portfolio.id == PortfolioAllocationDraft.portfolio_id)
            .where(PortfolioAllocationDraft.status == status)
            .order_by(PortfolioAllocationDraft.created_at.desc(), PortfolioAllocationDraft.id.desc())
            .limit(limit)
        )).all()
        return [self._summary(d, p, await self._diff(p.id, d)) for d, p in rows]

    async def draft_detail(self, draft_id: int) -> dict:
        draft, portfolio = await self.get_draft(draft_id)
        diff = await self._diff(portfolio.id, draft)
        return {
            **self._summary(draft, portfolio, diff),
            "holdings": draft.holdings, "diff": diff, "warning_list": draft.warnings or [],
            "method": draft.method or {}, "followers": await self._followers(portfolio.id),
            "reviewed_at": draft.reviewed_at,
        }
