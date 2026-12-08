"""13F fund trackers (plan 2.5): storing filings, mapping CUSIPs, estimating weights, and
the same admin-reviewed draft -> publish flow as congress trackers."""
import random
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.congress.Common import SourceError
from app.models.CongressModel import DraftStatus, PortfolioAllocationDraft
from app.models.PortfolioModel import Portfolio, PortfolioHolding, PortfolioSource
from app.models.Sec13fModel import Sec13fFiling, SecurityIdentifier
from app.models.UserModel import User, UserRole
from app.services.CongressService import TrackerService
from app.services.Sec13fService import Sec13fFetcher, Sec13fService
from tests.helpers import auth_headers

PERIOD = (date.today() - timedelta(days=70)).isoformat()
FILED = (date.today() - timedelta(days=25)).isoformat()


async def _admin(session) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=f"{tag}@twintrades.dev", username=f"a{tag}", password_hash="x", role=UserRole.admin,
                subscription_exempt=True)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


def _row(cusip, value, title="COM", put_call=None, share_type="SH", issuer=None):
    return {"cusip": cusip, "issuer": issuer or f"ISSUER {cusip}", "title_class": title, "value": str(value),
            "shares": "100", "share_type": share_type, "put_call": put_call}


def _cik() -> int:
    return random.randint(10_000_000, 99_999_999)


def _cusip(n: int) -> str:
    """A unique, check-digit-valid CUSIP per test run."""
    from app.sec13f.Parse import valid_cusip
    base = f"{random.randint(0, 99_999_999):08d}"
    for d in range(10):
        if valid_cusip(base + str(d)):
            return base + str(d)
    raise AssertionError


class FakeEdgar:
    def __init__(self, name, filings, docs):
        self.name, self.filings, self.docs = name, filings, docs
        self.fetched = []

    def submissions(self, cik):
        return {"name": self.name, "filings": self.filings}

    def filing(self, cik, accession):
        self.fetched.append(accession)
        doc = self.docs[accession]
        if isinstance(doc, Exception):
            raise doc
        return doc


class FakeFigi:
    def __init__(self, mapping):
        self.mapping, self.asked = mapping, []

    def map_cusips(self, cusips):
        self.asked.append(list(cusips))
        return {c: ({"ticker": self.mapping[c], "name": "", "security_type": "Common Stock"}
                    if self.mapping.get(c) else None) for c in cusips}


def _filing(acc, form="13F-HR", period=PERIOD, filed=FILED):
    return {"accession": acc, "form": form, "filed_date": filed, "period": period}


def _cover(amendment=None, report_type="13F HOLDINGS REPORT"):
    return {"name": "X", "period": PERIOD, "report_type": report_type,
            "is_amendment": amendment is not None, "amendment_type": amendment}


def _acc() -> str:
    return f"{random.randint(0, 9_999_999_999):010d}-26-{random.randint(0, 999_999):06d}"


async def _fund(session, rows, mapping, name="Example Capital LP"):
    """A fund with one parsed filing and its CUSIPs mapped. Returns (cik, edgar, figi)."""
    cik, acc = _cik(), _acc()
    edgar = FakeEdgar(name, [_filing(acc)], {acc: {"cover": _cover(), "rows": rows}})
    figi = FakeFigi(mapping)
    await Sec13fFetcher(session, lambda: edgar, lambda: figi).run([cik])
    return cik, edgar, figi


async def _tracker(session, admin, cik, edgar, max_positions=None) -> Portfolio:
    fetcher = Sec13fFetcher(session, lambda: edgar, lambda: FakeFigi({}))
    return await Sec13fService(session).create_tracker(admin.id, cik, None, None, max_positions, fetcher=fetcher)


class TestFetch:

    async def test_recent_quarters_are_stored_once(self, session, monkeypatch):
        from app.helper.Config import settings
        monkeypatch.setattr(settings, "SEC13F_HISTORY_QUARTERS", 2)
        a, b = _cusip(1), _cusip(2)
        oldest, older, acc = _acc(), _acc(), _acc()
        edgar = FakeEdgar("Fund LP", [_filing(oldest, period="2025-09-30", filed="2025-11-14"),
                                      _filing(older, period="2025-12-31", filed="2026-02-14"), _filing(acc)],
                          {acc: {"cover": _cover(), "rows": [_row(a, 100), _row(b, 50)]},
                           older: {"cover": _cover(), "rows": [_row(a, 100)]}})
        figi = FakeFigi({a: "AAA", b: "BBB"})
        cik = _cik()
        summary = await Sec13fFetcher(session, lambda: edgar, lambda: figi).run([cik])
        assert summary["filings"] == 2 and summary["mapped"] == 2
        assert edgar.fetched == [acc, older]                # newest first; beyond the window skipped
        await Sec13fFetcher(session, lambda: edgar, lambda: figi).run([cik])
        assert edgar.fetched == [acc, older]                # and nothing is fetched twice
        assert len(figi.asked) == 1                         # mapped CUSIPs aren't asked again

    async def test_a_failing_filing_is_recorded_and_the_rest_continue(self, session):
        bad, good = _acc(), _acc()
        c = _cusip(1)
        edgar = FakeEdgar("Fund LP", [_filing(bad, form="13F-HR/A"), _filing(good)],
                          {bad: SourceError("The filing has no information table"),
                           good: {"cover": _cover(), "rows": [_row(c, 10)]}})
        summary = await Sec13fFetcher(session, lambda: edgar, lambda: FakeFigi({c: "CCC"})).run([_cik()])
        assert summary["filings"] == 1 and summary["failed"] == 1
        failed = (await session.execute(select(Sec13fFiling).where(Sec13fFiling.accession == bad))).scalar_one()
        assert failed.status == "failed" and "information table" in failed.error

    async def test_notices_have_no_holdings(self, session):
        acc = _acc()
        edgar = FakeEdgar("Fund LP", [_filing(acc)], {acc: {"cover": _cover(report_type="13F NOTICE"), "rows": []}})
        await Sec13fFetcher(session, lambda: edgar, lambda: FakeFigi({})).run([_cik()])
        filing = (await session.execute(select(Sec13fFiling).where(Sec13fFiling.accession == acc))).scalar_one()
        assert filing.status == "notice" and filing.row_count == 0

    async def test_a_bad_user_agent_is_reported_not_raised(self, session):
        def no_agent():
            raise SourceError("SEC_USER_AGENT must name the requester and include a contact email")
        summary = await Sec13fFetcher(session, no_agent, lambda: FakeFigi({})).run([_cik()])
        assert summary["filers"] == 0
        assert "SEC_USER_AGENT" in (await Sec13fService(session).status())["last_error"]


class TestEstimate:

    async def test_value_weights_from_common_stock_only(self, session):
        a, b, c, opt, note = (_cusip(i) for i in range(5))
        rows = [_row(a, 600), _row(a, 100), _row(b, 300), _row(c, 100),
                _row(opt, 500, put_call="Call"), _row(note, 400, title="NOTE 2.5%", share_type="PRN")]
        cik, edgar, _ = await _fund(session, rows, {a: "AAA", b: "BBB", c: "CCC", opt: "OPT", note: "NTE"})
        est = await Sec13fService(session).estimate(cik, max_positions=10)
        weights = {w["ticker"]: w["weight"] for w in est["weights"]}
        assert set(weights) == {"AAA", "BBB", "CCC"}
        assert weights["AAA"] > weights["BBB"] > weights["CCC"]
        assert pytest.approx(sum(weights.values())) == 1.0
        codes = {w["code"] for w in est["warnings"]}
        assert "NON_EQUITY" in codes and "UNMAPPED" not in codes
        assert est["draft_method"]["period"] == PERIOD and est["draft_method"]["avg_lag_days"] == 45

    async def test_unmapped_cusips_become_warnings(self, session):
        a, b = _cusip(1), _cusip(2)
        cik, _, _ = await _fund(session, [_row(a, 900), _row(b, 100, issuer="MYSTERY HOLDINGS")], {a: "AAA"})
        est = await Sec13fService(session).estimate(cik)
        assert [w["ticker"] for w in est["weights"]] == ["AAA"]
        unmapped = next(w for w in est["warnings"] if w["code"] == "UNMAPPED")
        assert "MYSTERY HOLDINGS" in unmapped["text"] and "10.0%" in unmapped["text"]

    async def test_largest_positions_kept_and_capped(self, session):
        cusips = [_cusip(i) for i in range(8)]
        rows = [_row(c, v) for c, v in zip(cusips, [5000, 900, 800, 700, 600, 500, 400, 300])]
        cik, _, _ = await _fund(session, rows, {c: f"T{i}" for i, c in enumerate(cusips)})
        est = await Sec13fService(session).estimate(cik, max_positions=5)
        weights = {w["ticker"]: w["weight"] for w in est["weights"]}
        assert len(weights) == 5 and "T7" not in weights
        assert weights["T0"] == pytest.approx(0.30)    # 5 positions: cap loosens to 30% (25% max otherwise)
        assert any(w["code"] == "LEFT_OUT" for w in est["warnings"])

    async def test_a_restatement_replaces_the_original_holdings(self, session):
        a, b = _cusip(1), _cusip(2)
        orig, amend = _acc(), _acc()
        later = (date.today() - timedelta(days=5)).isoformat()
        edgar = FakeEdgar("Fund LP", [_filing(orig), _filing(amend, form="13F-HR/A", filed=later)],
                          {orig: {"cover": _cover(), "rows": [_row(a, 100)]},
                           amend: {"cover": _cover("RESTATEMENT"), "rows": [_row(b, 100)]}})
        cik = _cik()
        await Sec13fFetcher(session, lambda: edgar, lambda: FakeFigi({a: "AAA", b: "BBB"})).run([cik])
        est = await Sec13fService(session).estimate(cik)
        assert [w["ticker"] for w in est["weights"]] == ["BBB"]
        assert any(w["code"] == "AMENDED" for w in est["warnings"])


class TestFlow:

    async def test_new_fund_tracker_is_private_and_drafts_after_the_fetch(self, session):
        admin = await _admin(session)
        a, b = _cusip(1), _cusip(2)
        cik, acc = _cik(), _acc()
        edgar = FakeEdgar("Example Capital LP", [_filing(acc)],
                          {acc: {"cover": _cover(), "rows": [_row(a, 700), _row(b, 300)]}})
        portfolio = await _tracker(session, admin, cik, edgar)
        assert portfolio.is_active is False and portfolio.source == PortfolioSource.sec13f
        assert portfolio.name == "Example Capital LP Tracker" and portfolio.source_key == str(cik)

        await Sec13fFetcher(session, lambda: edgar, lambda: FakeFigi({a: "AAA", b: "BBB"})).run([cik])
        assert await TrackerService(session).refresh_all(PortfolioSource.sec13f) >= 1
        draft = (await session.execute(select(PortfolioAllocationDraft).where(
            PortfolioAllocationDraft.portfolio_id == portfolio.id))).scalar_one()
        assert {h["ticker"]: h["target_pct"] for h in draft.holdings} == {"AAA": "70.00", "BBB": "30.00"}
        assert draft.method["kind"] == "fund" and draft.method["cik"] == cik

        await TrackerService(session).publish(admin.id, draft.id)
        holdings = (await session.execute(select(PortfolioHolding).where(
            PortfolioHolding.portfolio_id == portfolio.id))).scalars().all()
        assert sum(Decimal(str(h.target_pct)) for h in holdings) == Decimal("100")
        # Nothing new until the filing changes.
        assert await TrackerService(session).refresh(portfolio) is None

        info = await TrackerService(session).info(portfolio)
        assert info.kind == "fund" and info.period == PERIOD and "13F" in info.disclaimer
        assert "not an investment recommendation" in info.disclaimer

    async def test_unknown_cik_is_refused(self, session):
        admin = await _admin(session)
        edgar = FakeEdgar("Nobody", [], {})
        with pytest.raises(Exception) as e:
            await _tracker(session, admin, _cik(), edgar)
        assert "no 13F filings" in str(e.value)

    async def test_api_needs_an_admin_and_validates(self, client, session):
        user = User(email=f"{uuid.uuid4().hex[:8]}@twintrades.dev", username=f"u{uuid.uuid4().hex[:8]}",
                    password_hash="x", role=UserRole.user)
        session.add(user)
        await session.commit()
        assert (await client.get("/admin/sec13f/status", headers=await auth_headers(session, user))).status_code == 403
        headers = await auth_headers(session, await _admin(session))
        status = (await client.get("/admin/sec13f/status", headers=headers)).json()
        assert status["fetch_enabled"] is False and status["configured"] is False
        presets = (await client.get("/admin/sec13f/presets", headers=headers)).json()
        assert any(p["cik"] == 1067983 for p in presets)
        for body in ({"cik": 0}, {"cik": "abc"}, {"cik": 1067983, "max_positions": 2}, {"cik": 1, "extra": 1}):
            assert (await client.post("/admin/sec13f/trackers", headers=headers, json=body)).status_code == 422
        # Without SEC_USER_AGENT nothing is requested from EDGAR.
        r = await client.post("/admin/sec13f/trackers", headers=headers, json={"cik": 1067983})
        assert r.status_code == 400 and "SEC_USER_AGENT" in r.json()["error"]
