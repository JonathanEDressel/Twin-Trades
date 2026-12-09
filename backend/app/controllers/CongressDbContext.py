"""Database access for congressional disclosures (async rewrite of the desktop app's SQLite layer).

The allocation code (app/congress/Allocation.py) works on plain dicts with ISO date
strings and float amounts, as the parsers produce them; `_trade_dict` / `_holding_dict`
convert rows to that shape.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.CongressModel import (
    AppSetting, CongressFiling, CongressHolding, CongressMember, CongressPhoto, CongressTrade,
)

# Only stocks and ETFs are bought when copying. Options on them shape an estimate too
# (a bought call counts as exposure to its stock; puts are read and skipped).
COPYABLE_TYPES = ("ST", "EF")
ESTIMABLE_TYPES = COPYABLE_TYPES + ("OP",)

GROUP_FILTERS = {
    "all": None,
    "party:D": CongressMember.party == "D",
    "party:R": CongressMember.party == "R",
    "chamber:house": CongressMember.chamber == "house",
    "chamber:senate": CongressMember.chamber == "senate",
}

TRADE_COLUMNS = ("owner", "ticker", "asset_name", "asset_type", "tx_type", "tx_date", "disclosed_date",
                 "amount_low", "amount_high", "description")
HOLDING_COLUMNS = ("owner", "ticker", "asset_name", "asset_type", "value_low", "value_high", "description")


def _day(value) -> Optional[date]:
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _iso(value) -> Optional[str]:
    return value.isoformat() if isinstance(value, date) else value


def _num(value) -> Optional[float]:
    return float(value) if value is not None else None


def _money(value) -> Optional[Decimal]:
    return Decimal(str(value)).quantize(Decimal("0.01")) if value is not None else None


def _estimable(column_owner=CongressTrade):
    return and_(column_owner.ticker.isnot(None), column_owner.asset_type.in_(ESTIMABLE_TYPES))


def _chamber_filter(include_senate: bool):
    return None if include_senate else CongressMember.chamber != "senate"


def _trade_dict(t: CongressTrade) -> dict:
    return {
        "id": t.id, "filing_id": t.filing_id, "member_id": t.member_id, "row_no": t.row_no,
        "owner": t.owner, "ticker": t.ticker, "asset_name": t.asset_name, "asset_type": t.asset_type,
        "tx_type": t.tx_type, "tx_date": _iso(t.tx_date), "disclosed_date": _iso(t.disclosed_date),
        "amount_low": _num(t.amount_low), "amount_high": _num(t.amount_high), "description": t.description,
    }


def _holding_dict(h: CongressHolding) -> dict:
    return {
        "id": h.id, "filing_id": h.filing_id, "member_id": h.member_id, "as_of": _iso(h.as_of),
        "owner": h.owner, "ticker": h.ticker, "asset_name": h.asset_name, "asset_type": h.asset_type,
        "value_low": _num(h.value_low), "value_high": _num(h.value_high), "description": h.description,
    }


def member_dict(m: CongressMember) -> dict:
    return {"id": m.id, "member_key": m.member_key, "bioguide_id": m.bioguide_id, "name": m.name,
            "party": m.party, "chamber": m.chamber, "state": m.state, "district": m.district, "title": m.title}


class CongressDbContext:

    def __init__(self, session: AsyncSession):
        self.session = session

    # ── settings ────────────────────────────────────────────────────────────

    async def get_setting(self, key: str) -> Optional[str]:
        row = await self.session.get(AppSetting, key)
        return row.value if row else None

    async def set_setting(self, key: str, value: Optional[str]) -> None:
        row = await self.session.get(AppSetting, key)
        if row is None:
            self.session.add(AppSetting(key=key, value=value))
        else:
            row.value = value
        await self.session.flush()

    # ── members ─────────────────────────────────────────────────────────────

    async def upsert_member(self, record: dict) -> int:
        member = (await self.session.execute(
            select(CongressMember).where(CongressMember.member_key == record["member_key"])
        )).scalar_one_or_none()
        if member is None:
            member = CongressMember(member_key=record["member_key"], name=record["name"], chamber=record["chamber"])
            self.session.add(member)
        member.name = record["name"]
        member.chamber = record["chamber"]
        # Keep what we knew when a later filing doesn't say.
        for field in ("bioguide_id", "party", "state", "district", "title"):
            if record.get(field) is not None:
                setattr(member, field, record[field])
        await self.session.flush()
        return member.id

    async def member_id_for_key(self, member_key: str) -> Optional[int]:
        return (await self.session.execute(
            select(CongressMember.id).where(CongressMember.member_key == member_key)
        )).scalar_one_or_none()

    async def get_member(self, member_id: int) -> Optional[dict]:
        m = await self.session.get(CongressMember, member_id)
        return member_dict(m) if m else None

    async def has_trades_since(self, member_id: int, since: date) -> bool:
        return (await self.session.execute(
            select(CongressTrade.id).where(CongressTrade.member_id == member_id, CongressTrade.tx_date >= since).limit(1)
        )).first() is not None

    async def list_members(self, since: date, include_senate: bool, search: Optional[str] = None,
                           limit: int = 200) -> list[dict]:
        """Members with at least one stock, ETF or option trade since `since`, most recent first."""
        q = (
            select(
                CongressMember,
                func.count(CongressTrade.id).label("trade_count"),
                func.max(CongressTrade.disclosed_date).label("last_disclosed"),
                func.max(CongressTrade.tx_date).label("last_traded"),
            )
            .join(CongressTrade, CongressTrade.member_id == CongressMember.id)
            .where(CongressTrade.tx_date >= since, _estimable())
            .group_by(CongressMember.id)
            .order_by(func.max(CongressTrade.disclosed_date).desc(), CongressMember.name)
            .limit(limit)
        )
        chamber = _chamber_filter(include_senate)
        if chamber is not None:
            q = q.where(chamber)
        if search:
            pattern = f"%{search.strip()[:60]}%"
            q = q.where(or_(CongressMember.name.ilike(pattern), CongressMember.state.ilike(pattern)))
        rows = (await self.session.execute(q)).all()
        return [{**member_dict(m), "trade_count": count, "last_disclosed": _iso(disclosed), "last_traded": _iso(traded)}
                for m, count, disclosed, traded in rows]

    async def member_ids_for_group(self, group: str, since: date, include_senate: bool) -> list[int]:
        if group not in GROUP_FILTERS:
            return []
        q = (select(CongressMember.id).distinct()
             .join(CongressTrade, CongressTrade.member_id == CongressMember.id)
             .where(CongressTrade.tx_date >= since, _estimable()))
        for clause in (GROUP_FILTERS[group], _chamber_filter(include_senate)):
            if clause is not None:
                q = q.where(clause)
        return list((await self.session.execute(q)).scalars())

    # ── filings ─────────────────────────────────────────────────────────────

    async def known_source_ids(self, source: str, parser_version: int, reparse_parsed: bool = False) -> set[str]:
        """Filings that don't need fetching again. Empty or failed ones are retried once the
        parser changes; with `reparse_parsed`, parsed ones from an older parser are too.
        Scanned paper filings (unparseable) never are."""
        settled = ["unparseable"] if reparse_parsed else ["parsed", "unparseable"]
        rows = await self.session.execute(
            select(CongressFiling.source_id).where(
                CongressFiling.source == source,
                or_(CongressFiling.status.in_(settled), CongressFiling.parser_version >= parser_version),
            )
        )
        return set(rows.scalars())

    async def _replace_filing(self, source: str, source_id: str, member_id: Optional[int], filer_name: str,
                              filed_date, url: Optional[str], status: str, row_count: int,
                              error: Optional[str], parser_version: int) -> int:
        await self.session.execute(
            delete(CongressFiling).where(CongressFiling.source == source, CongressFiling.source_id == source_id)
        )
        filing = CongressFiling(
            source=source, source_id=source_id, member_id=member_id, filer_name=(filer_name or "")[:120],
            filed_date=_day(filed_date), url=(url or None) and url[:500], status=status,
            error=(error or None) and error[:300], row_count=row_count, parser_version=parser_version,
        )
        self.session.add(filing)
        await self.session.flush()
        return filing.id

    async def save_filing(self, source: str, source_id: str, member_id: Optional[int], filer_name: str,
                          filed_date, url: Optional[str], status: str, trades: list[dict],
                          error: Optional[str] = None, parser_version: int = 1) -> int:
        """Store one filing and its trades, replacing any earlier copy."""
        filing_id = await self._replace_filing(source, source_id, member_id, filer_name, filed_date, url, status,
                                               len(trades), error, parser_version)
        for i, t in enumerate(trades):
            self.session.add(CongressTrade(
                filing_id=filing_id, member_id=member_id, row_no=t.get("row_no", i),
                owner=t.get("owner") or "self", ticker=t.get("ticker"), asset_name=(t.get("asset_name") or "")[:200],
                asset_type=(t.get("asset_type") or None) and t["asset_type"][:32], tx_type=t["tx_type"],
                tx_date=_day(t.get("tx_date")), disclosed_date=_day(t.get("disclosed_date")),
                amount_low=_money(t.get("amount_low")), amount_high=_money(t.get("amount_high")),
                description=(t.get("description") or None) and t["description"][:300],
            ))
        await self.session.flush()
        return filing_id

    async def save_holdings(self, source: str, source_id: str, member_id: Optional[int], filer_name: str,
                            filed_date, url: Optional[str], status: str, as_of, holdings: list[dict],
                            parser_version: int = 1) -> int:
        """Store one annual report and its holdings, replacing any earlier copy."""
        filing_id = await self._replace_filing(source, source_id, member_id, filer_name, filed_date, url, status,
                                               len(holdings), None, parser_version)
        as_of_day = _day(as_of)
        for h in holdings if as_of_day else []:
            self.session.add(CongressHolding(
                filing_id=filing_id, member_id=member_id, as_of=as_of_day, owner=h.get("owner") or "self",
                ticker=h.get("ticker"), asset_name=(h.get("asset_name") or "")[:200],
                asset_type=(h.get("asset_type") or None) and h["asset_type"][:32],
                value_low=_money(h.get("value_low")), value_high=_money(h.get("value_high")),
                description=(h.get("description") or None) and h["description"][:300],
            ))
        await self.session.flush()
        return filing_id

    # ── estimate inputs ─────────────────────────────────────────────────────

    async def trades_for_members(self, member_ids: Iterable[int], since: date) -> list[dict]:
        ids = [int(i) for i in member_ids]
        if not ids:
            return []
        rows = await self.session.execute(
            select(CongressTrade)
            .where(CongressTrade.member_id.in_(ids), CongressTrade.tx_date >= since, _estimable())
            .order_by(CongressTrade.tx_date, CongressTrade.id)
        )
        return [_trade_dict(t) for t in rows.scalars()]

    async def baselines(self, member_ids: Iterable[int], since: date) -> dict:
        """{member_id: {'as_of', 'year', 'filed_date', 'url', 'rows'}}: each member's latest parsed
        annual report dated on or after `since`, with only the holdings an estimate can use."""
        ids = [int(i) for i in member_ids]
        if not ids:
            return {}
        filings = (await self.session.execute(
            select(CongressFiling.id, CongressFiling.member_id, CongressFiling.filed_date, CongressFiling.url,
                   func.max(CongressHolding.as_of).label("as_of"))
            .join(CongressHolding, CongressHolding.filing_id == CongressFiling.id)
            .where(CongressFiling.member_id.in_(ids), CongressFiling.status == "parsed")
            .group_by(CongressFiling.id, CongressFiling.member_id, CongressFiling.filed_date, CongressFiling.url)
            .having(func.max(CongressHolding.as_of) >= since)
        )).all()
        latest: dict[int, tuple] = {}
        for f in filings:
            best = latest.get(f.member_id)
            if not best or (f.as_of, f.filed_date or date.min) > (best.as_of, best.filed_date or date.min):
                latest[f.member_id] = f
        if not latest:
            return {}
        out = {mid: {"as_of": _iso(f.as_of), "year": f.as_of.year, "filed_date": _iso(f.filed_date), "url": f.url,
                     "rows": []} for mid, f in latest.items()}
        by_filing = {f.id: mid for mid, f in latest.items()}
        rows = await self.session.execute(
            select(CongressHolding)
            .where(CongressHolding.filing_id.in_(list(by_filing)), _estimable(CongressHolding))
            .order_by(CongressHolding.id)
        )
        for h in rows.scalars():
            out[by_filing[h.filing_id]]["rows"].append(_holding_dict(h))
        return out

    async def last_disclosed(self, member_ids: Iterable[int]) -> Optional[str]:
        ids = [int(i) for i in member_ids]
        if not ids:
            return None
        value = (await self.session.execute(
            select(func.max(CongressTrade.disclosed_date)).where(CongressTrade.member_id.in_(ids))
        )).scalar_one_or_none()
        return _iso(value)

    async def unparseable_count(self, member_ids: Iterable[int], since: date) -> int:
        """Filings we couldn't read (scanned paper) for these members: shown as a warning."""
        ids = [int(i) for i in member_ids]
        if not ids:
            return 0
        return (await self.session.execute(
            select(func.count(CongressFiling.id)).where(
                CongressFiling.member_id.in_(ids), CongressFiling.status.in_(("unparseable", "failed")),
                CongressFiling.filed_date >= since,
            )
        )).scalar_one()

    # ── photos ──────────────────────────────────────────────────────────────

    async def photo_candidates(self) -> list[dict]:
        """Every member with a Bioguide id, with the state of their stored portrait."""
        rows = await self.session.execute(
            select(CongressMember.bioguide_id, CongressPhoto.status, CongressPhoto.fetched_at)
            .outerjoin(CongressPhoto, CongressPhoto.bioguide_id == CongressMember.bioguide_id)
            .where(CongressMember.bioguide_id.isnot(None))
            .distinct()
        )
        return [{"bioguide_id": b, "status": s, "fetched_at": f} for b, s, f in rows.all()]

    async def save_photo(self, bioguide_id: str, status: str, data: Optional[bytes]) -> None:
        row = await self.session.get(CongressPhoto, bioguide_id)
        now = datetime.now(timezone.utc)
        if row is None:
            self.session.add(CongressPhoto(bioguide_id=bioguide_id, status=status, data=data, fetched_at=now))
        else:
            row.status, row.data, row.fetched_at = status, data, now
        await self.session.flush()

    async def stored_photos(self, bioguide_ids: list[str]) -> set[str]:
        """Which of these members have a portrait stored and served."""
        ids = [b for b in bioguide_ids if b]
        if not ids:
            return set()
        rows = await self.session.execute(
            select(CongressPhoto.bioguide_id).where(CongressPhoto.bioguide_id.in_(ids), CongressPhoto.status == "ok"))
        return set(rows.scalars().all())

    async def photo(self, bioguide_id: str) -> Optional[bytes]:
        row = await self.session.get(CongressPhoto, bioguide_id)
        return row.data if row and row.status == "ok" else None
