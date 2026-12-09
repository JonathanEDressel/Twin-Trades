"""Congress trackers (plan 2.1-2.3): storing filings, estimating allocations, and the
admin-reviewed draft -> publish -> follower-rebalance flow."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.controllers.CongressDbContext import CongressDbContext
from app.models.CongressModel import DraftStatus, PortfolioAllocationDraft
from app.models.PortfolioModel import Portfolio, PortfolioHolding, PortfolioSource, UserPortfolio
from app.models.TradeModel import RebalanceEvent
from app.models.UserModel import User, UserRole
from app.services.CongressService import CongressFetcher, TrackerService, pcts_from_weights
from tests.helpers import auth_headers

RECENT = (date.today() - timedelta(days=30)).isoformat()
DISCLOSED = (date.today() - timedelta(days=10)).isoformat()
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200


async def _user(session, role=UserRole.user, **kw) -> User:
    tag = uuid.uuid4().hex[:10]
    user = User(email=f"{tag}@twintrades.dev", username=f"u{tag}", password_hash="x", role=role,
                subscription_exempt=True, **kw)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


def _trade(ticker, tx_type="buy", low=15001, high=50000, tx_date=RECENT, **kw):
    return {"ticker": ticker, "tx_type": tx_type, "amount_low": low, "amount_high": high, "tx_date": tx_date,
            "disclosed_date": kw.pop("disclosed_date", DISCLOSED), "owner": "self",
            "asset_type": kw.pop("asset_type", "ST"), "asset_name": kw.pop("asset_name", f"{ticker} Inc"), **kw}


async def _member_with_trades(session, trades, chamber="house", **kw) -> int:
    db = CongressDbContext(session)
    key = uuid.uuid4().hex[:8].upper()
    member_id = await db.upsert_member({"member_key": key, "bioguide_id": kw.get("bioguide_id"),
                                        "name": kw.get("name", f"Member {key}"), "party": kw.get("party", "D"),
                                        "chamber": chamber, "state": "CA", "district": 12})
    await db.save_filing("house" if chamber == "house" else "senate", uuid.uuid4().hex[:12], member_id,
                         f"Member {key}", DISCLOSED, "https://example.test/f.pdf", "parsed", trades)
    await session.commit()
    return member_id


async def _create_tracker(session, admin, member_id, **kw):
    return await TrackerService(session).create_tracker(admin.id, "member", str(member_id), kw.get("name"),
                                                        None, kw.get("max_positions"))


# ── Percentages ─────────────────────────────────────────────────────────────

def test_percentages_always_add_up_to_exactly_100():
    for weights in ({"A": 1 / 3, "B": 1 / 3, "C": 1 / 3},
                    {"A": 0.15, "B": 0.15, "C": 0.15, "D": 0.15, "E": 0.15, "F": 0.125, "G": 0.125},
                    {"A": 0.5, "B": 0.5}, {"ONLY": 1.0}):
        pcts = pcts_from_weights(weights)
        assert sum(pcts.values()) == Decimal("100.00")
        assert all(p.as_tuple().exponent == -2 for p in pcts.values())


def test_percentages_ignore_zero_weights():
    assert pcts_from_weights({"A": 0.0, "B": 1.0}) == {"B": Decimal("100.00")}
    assert pcts_from_weights({}) == {}


# ── Storage ─────────────────────────────────────────────────────────────────

class TestStorage:

    async def test_filing_round_trip_and_replacement(self, session):
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT", asset_type="ST")])
        db = CongressDbContext(session)
        since = date.today() - timedelta(days=365)
        trades = await db.trades_for_members([member_id], since)
        assert {t["ticker"] for t in trades} == {"AAPL", "MSFT"}
        assert trades[0]["tx_date"] == RECENT and isinstance(trades[0]["amount_low"], float)

    async def test_only_stocks_etfs_and_options_shape_an_estimate(self, session):
        member_id = await _member_with_trades(session, [
            _trade("AAPL"), _trade("BTC", asset_type="CT"), _trade(None, asset_type="GS"), _trade("QQQ", asset_type="EF"),
        ])
        trades = await CongressDbContext(session).trades_for_members([member_id], date.today() - timedelta(days=365))
        assert {t["ticker"] for t in trades} == {"AAPL", "QQQ"}

    async def test_known_filings_are_not_fetched_again_until_the_parser_changes(self, session):
        db = CongressDbContext(session)
        src = f"test_{uuid.uuid4().hex[:6]}"
        await db.save_filing(src, "1", None, "A", DISCLOSED, None, "parsed", [_trade("AAPL")], parser_version=1)
        await db.save_filing(src, "2", None, "B", DISCLOSED, None, "empty", [], parser_version=1)
        await db.save_filing(src, "3", None, "C", DISCLOSED, None, "unparseable", [], parser_version=1)
        await session.commit()
        assert await db.known_source_ids(src, 1) == {"1", "2", "3"}
        assert await db.known_source_ids(src, 2) == {"1", "3"}                 # empty retried by a new parser
        assert await db.known_source_ids(src, 2, reparse_parsed=True) == {"3"}  # paper never

    async def test_upsert_keeps_known_fields(self, session):
        db = CongressDbContext(session)
        key = uuid.uuid4().hex
        mid = await db.upsert_member({"member_key": key, "name": "X", "party": "R", "chamber": "house", "state": "TX"})
        again = await db.upsert_member({"member_key": key, "name": "X Y", "party": None, "chamber": "house"})
        assert again == mid
        member = await db.get_member(mid)
        assert member["name"] == "X Y" and member["party"] == "R" and member["state"] == "TX"


# ── Fetching ────────────────────────────────────────────────────────────────

class FakeSource:
    name = f"house_fake_{uuid.uuid4().hex[:6]}"
    parser_version = 1

    def __init__(self, filings, trades_by_id):
        self.filings = filings
        self.trades_by_id = trades_by_id
        self.fetched = []

    def list_filings_since(self, start):
        return self.filings

    def filing_url(self, filing):
        return f"https://disclosures-clerk.house.gov/{filing['source_id']}.pdf"

    def fetch_trades(self, filing):
        self.fetched.append(filing["source_id"])
        return self.trades_by_id[filing["source_id"]]


class TestFetcher:

    async def _seed_legislators(self, session):
        db = CongressDbContext(session)
        await db.set_setting("congress_legislators_json", json.dumps([{
            "bioguide_id": "Z000999", "name": "Zed Test", "first": "Zed", "last": "Test", "party": "R",
            "chamber": "house", "state": "NJ", "district": 7, "title": None,
        }]))
        await db.set_setting("congress_legislators_at", datetime.now(timezone.utc).isoformat())
        await session.commit()

    async def test_new_filings_are_stored_once_and_matched_to_members(self, session):
        await self._seed_legislators(session)
        filing = {"source_id": uuid.uuid4().hex[:8], "year": 2026, "first": "Zed", "last": "Test",
                  "state_district": "NJ07", "filed_date": DISCLOSED, "electronic": True}
        source = FakeSource([filing], {filing["source_id"]: [_trade("NVDA"), _trade("NVDA", tx_date="1999-01-01")]})
        first = await CongressFetcher(session, sources=[source]).run(include_senate=False)
        assert first[source.name] == 1 and first["complete"]
        # A second run doesn't download it again.
        await CongressFetcher(session, sources=[source]).run(include_senate=False)
        assert source.fetched == [filing["source_id"]]
        member_id = await CongressDbContext(session).member_id_for_key("Z000999")
        trades = await CongressDbContext(session).trades_for_members([member_id], date(2000, 1, 1))
        # The row with an impossible date was dropped by sanitize_trade.
        assert [t["ticker"] for t in trades] == ["NVDA"]

    async def test_a_failing_filing_is_retried_and_reported(self, session):
        await self._seed_legislators(session)
        from app.congress.Common import SourceError

        class Flaky(FakeSource):
            name = f"house_flaky_{uuid.uuid4().hex[:6]}"

            def fetch_trades(self, filing):
                raise SourceError("House PTR returned 503")

        filing = {"source_id": "x1", "year": 2026, "first": "Zed", "last": "Test", "state_district": "NJ07",
                  "filed_date": DISCLOSED, "electronic": True}
        fetcher = CongressFetcher(session, sources=[Flaky([filing], {})])
        await fetcher.run(include_senate=False)
        assert fetcher.errors and "503" in fetcher.errors[0]
        assert await CongressDbContext(session).known_source_ids(Flaky.name, 1) == set()   # tried again next run


# ── Trackers and drafts ─────────────────────────────────────────────────────

class TestTrackers:

    async def test_a_new_tracker_is_private_with_a_draft_to_review(self, session):
        admin = await _user(session, UserRole.admin)
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT"), _trade("GOOG")])
        portfolio, draft = await _create_tracker(session, admin, member_id)
        assert portfolio.is_active is False and portfolio.source == PortfolioSource.congress
        assert draft.status == DraftStatus.draft
        assert sum(Decimal(h["target_pct"]) for h in draft.holdings) == Decimal("100.00")
        assert {h["ticker"] for h in draft.holdings} == {"AAPL", "MSFT", "GOOG"}
        # Nothing is live until published.
        held = (await session.execute(select(PortfolioHolding).where(PortfolioHolding.portfolio_id == portfolio.id))).all()
        assert held == []

    async def test_a_member_without_stock_trades_cannot_be_tracked(self, session):
        admin = await _user(session, UserRole.admin)
        member_id = await _member_with_trades(session, [_trade("BTC", asset_type="CT")])
        from app.helper.ErrorHandler import BadRequestError
        with pytest.raises(BadRequestError):
            await _create_tracker(session, admin, member_id)

    async def test_senate_members_stay_hidden_while_senate_is_off(self, session, monkeypatch):
        from app.helper.Config import settings
        from app.helper.ErrorHandler import NotFoundError
        monkeypatch.setattr(settings, "CONGRESS_SENATE_ENABLED", False)
        admin = await _user(session, UserRole.admin)
        member_id = await _member_with_trades(session, [_trade("AAPL")], chamber="senate")
        with pytest.raises(NotFoundError):
            await _create_tracker(session, admin, member_id)

    async def test_no_new_draft_until_the_allocation_really_changes(self, session):
        admin = await _user(session, UserRole.admin)
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT")])
        portfolio, draft = await _create_tracker(session, admin, member_id)
        service = TrackerService(session)
        assert await service.refresh(portfolio) is None                     # same estimate: still the open draft
        await service.publish(admin.id, draft.id)
        assert await service.refresh(portfolio) is None                     # published: nothing new
        # A new filing changes the estimate: a fresh draft.
        await CongressDbContext(session).save_filing("house", uuid.uuid4().hex[:10], member_id, "M", DISCLOSED, None,
                                                     "parsed", [_trade("NVDA", low=1000001, high=5000000)])
        await session.commit()
        new = await service.refresh(portfolio)
        assert new is not None and "NVDA" in {h["ticker"] for h in new.holdings}

    async def test_a_newer_estimate_supersedes_an_unreviewed_draft(self, session):
        admin = await _user(session, UserRole.admin)
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT")])
        portfolio, first = await _create_tracker(session, admin, member_id)
        await CongressDbContext(session).save_filing("house", uuid.uuid4().hex[:10], member_id, "M", DISCLOSED, None,
                                                     "parsed", [_trade("AMZN")])
        await session.commit()
        second = await TrackerService(session).refresh(portfolio)
        await session.commit()
        await session.refresh(first)
        assert second is not None and first.status == DraftStatus.discarded and first.reviewed_by_id is None

    async def test_an_admin_discarded_allocation_is_not_proposed_again(self, session):
        admin = await _user(session, UserRole.admin)
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT")])
        portfolio, draft = await _create_tracker(session, admin, member_id)
        await TrackerService(session).discard(admin.id, draft.id)
        assert await TrackerService(session).refresh(portfolio) is None

    async def test_publishing_replaces_holdings_and_asks_followers_to_review(self, session):
        admin = await _user(session, UserRole.admin)
        follower = await _user(session)
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT")])
        portfolio, draft = await _create_tracker(session, admin, member_id)
        await TrackerService(session).publish(admin.id, draft.id)
        session.add(UserPortfolio(user_id=follower.id, portfolio_id=portfolio.id))
        await session.commit()

        await CongressDbContext(session).save_filing("house", uuid.uuid4().hex[:10], member_id, "M", DISCLOSED, None,
                                                     "parsed", [_trade("NVDA")])
        await session.commit()
        update_draft = await TrackerService(session).refresh(portfolio)
        await session.commit()
        await TrackerService(session).publish(admin.id, update_draft.id)

        held = (await session.execute(
            select(PortfolioHolding.ticker, PortfolioHolding.target_pct).where(PortfolioHolding.portfolio_id == portfolio.id)
        )).all()
        assert {t for t, _ in held} == {"AAPL", "MSFT", "NVDA"}
        assert sum(p for _, p in held) == Decimal("100.00")
        await session.refresh(portfolio)
        assert portfolio.allocation_hash == update_draft.allocation_hash
        events = (await session.execute(select(RebalanceEvent).where(RebalanceEvent.portfolio_id == portfolio.id))).scalars().all()
        assert len(events) == 1    # the follower reviews and swipe-approves it; nothing trades on its own

    async def test_a_draft_can_only_be_reviewed_once(self, session):
        from app.helper.ErrorHandler import AppError
        admin = await _user(session, UserRole.admin)
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT")])
        _, draft = await _create_tracker(session, admin, member_id)
        await TrackerService(session).publish(admin.id, draft.id)
        with pytest.raises(AppError) as e:
            await TrackerService(session).publish(admin.id, draft.id)
        assert e.value.status_code == 409
        with pytest.raises(AppError):
            await TrackerService(session).discard(admin.id, draft.id)


# ── API ─────────────────────────────────────────────────────────────────────

class TestApi:

    async def test_admin_routes_need_an_admin(self, client, session):
        user = await _user(session)
        r = await client.get("/admin/congress/drafts", headers=await auth_headers(session, user))
        assert r.status_code == 403

    async def test_create_review_and_publish_over_the_api(self, client, session):
        admin = await _user(session, UserRole.admin)
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT")], bioguide_id="Q000111",
                                              name="Quinn Test")
        headers = await auth_headers(session, admin)
        r = await client.post("/admin/congress/trackers", headers=headers,
                              json={"source_type": "member", "source_key": str(member_id)})
        assert r.status_code == 201, r.text
        draft_id = r.json()["draft_id"]

        detail = (await client.get(f"/admin/congress/drafts/{draft_id}", headers=headers)).json()
        assert {row["change"] for row in detail["diff"]} == {"added"}
        assert detail["followers"] == 0 and detail["method"]["label"].startswith("Quinn Test")

        # Publishing changes what users can follow: it needs a fresh password check.
        r = await client.post(f"/admin/congress/drafts/{draft_id}/publish", headers=headers)
        assert r.status_code == 403 and r.json().get("code") == "STEP_UP_REQUIRED"
        r = await client.post(f"/admin/congress/drafts/{draft_id}/publish",
                              headers=await auth_headers(session, admin, step_up=True))
        assert r.status_code == 200, r.text

    async def test_tracker_payload_is_validated(self, client, session):
        admin = await _user(session, UserRole.admin)
        headers = await auth_headers(session, admin)
        for body in ({"source_type": "fund", "source_key": "1"},
                     {"source_type": "group", "source_key": "all; DROP TABLE"},
                     {"source_type": "member", "source_key": "1", "max_positions": 500},
                     {"source_type": "member", "source_key": "1", "extra": True}):
            r = await client.post("/admin/congress/trackers", headers=headers, json=body)
            assert r.status_code == 422, body

    async def test_portfolio_detail_explains_a_tracker(self, client, session):
        admin = await _user(session, UserRole.admin)
        user = await _user(session)
        member_id = await _member_with_trades(session, [_trade("AAPL"), _trade("MSFT")], bioguide_id="R000222",
                                              name="Robin Test", party="R")
        portfolio, draft = await _create_tracker(session, admin, member_id)
        await TrackerService(session).publish(admin.id, draft.id)
        headers = await auth_headers(session, user)
        # Still private: users can't see it until an admin makes it public.
        assert (await client.get(f"/portfolios/{portfolio.id}", headers=headers)).status_code == 404
        portfolio.is_active = True
        await session.commit()
        r = await client.get(f"/portfolios/{portfolio.id}", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["source"] == "congress"
        tracker = body["tracker"]
        # No portrait stored yet: no link (the app shows initials).
        assert tracker["party"] == "R" and tracker["photo_url"] is None
        await CongressDbContext(session).save_photo("R000222", "ok", JPEG)
        await session.commit()
        tracker = (await client.get(f"/portfolios/{portfolio.id}", headers=headers)).json()["tracker"]
        assert tracker["photo_url"] == "/congress/photos/R000222"
        assert "not investment advice" in tracker["disclaimer"] and "45 days" in tracker["data_limits"]

    async def test_portraits_are_served_only_for_valid_ids(self, client, session):
        await CongressDbContext(session).save_photo("P000333", "ok", JPEG)
        await session.commit()
        r = await client.get("/congress/photos/P000333")
        assert r.status_code == 200 and r.content == JPEG
        assert r.headers["content-type"] == "image/jpeg" and r.headers["x-content-type-options"] == "nosniff"
        assert (await client.get("/congress/photos/..%2F..%2Fetc")).status_code == 404
        assert (await client.get("/congress/photos/X000000")).status_code == 404
