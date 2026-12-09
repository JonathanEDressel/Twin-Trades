"""Seed 10 demo tracker portfolios for local testing (development only).

    poetry run python -m scripts.seed_demo_portfolios          # add (skips names that exist)
    poetry run python -m scripts.seed_demo_portfolios --performance # backtest them vs SPY
    poetry run python -m scripts.seed_demo_portfolios --remove # delete them again

The holdings are rough approximations of each source's publicly reported positions,
typed in by hand so the app has something to show. They are NOT the output of the
tracker pipeline and are labelled "Demo data" in every description. To get real
allocations, turn on CONGRESS_FETCH_ENABLED / SEC13F_FETCH_ENABLED and publish the
drafts from Admin → Trackers; a draft for one of these portfolios replaces its demo
holdings through the normal review flow.

--performance runs the normal performance engine (PerformanceService) but, for the demo
portfolios only, simulates holding today's demo weights for the whole past year (basis
holdings_history). That is a backtest with hindsight, fine for trying the screens and
nothing more. Prices come from the configured provider (Yahoo outside production).

Refuses to run when ENV=production.
"""
import argparse
import asyncio
import sys
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import delete, select

from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.models.CongressModel import CongressMember
from app.models.PortfolioModel import Portfolio, PortfolioHolding, PortfolioSource
from app.models.UserModel import User

DEMO = "Demo data for local testing: an approximation of publicly reported holdings, not live tracker output."

# Current House members (public Bioguide records). Their photos come from the app's
# bioguide proxy; the other portfolios use Wikimedia Commons images (free licences,
# credit needed before any public release) as icon_url.
MEMBERS = [
    {"bioguide_id": "P000197", "name": "Nancy Pelosi", "party": "D", "chamber": "house", "state": "CA", "district": 11},
    {"bioguide_id": "G000583", "name": "Josh Gottheimer", "party": "D", "chamber": "house", "state": "NJ", "district": 5},
    {"bioguide_id": "K000389", "name": "Ro Khanna", "party": "D", "chamber": "house", "state": "CA", "district": 17},
]

PORTFOLIOS = [
    # Politicians
    {"name": "Nancy Pelosi", "source": "congress", "type": "member", "member": "P000197",
     "about": "Trades disclosed by Rep. Nancy Pelosi (D-CA), mostly made by her husband. Big-tech heavy.",
     "holdings": {"NVDA": 20, "AAPL": 15, "MSFT": 15, "GOOGL": 12, "AMZN": 10, "AVGO": 10, "CRM": 6, "PANW": 6, "VST": 3, "TEM": 3}},
    {"name": "Josh Gottheimer", "source": "congress", "type": "member", "member": "G000583",
     "about": "Trades disclosed by Rep. Josh Gottheimer (D-NJ), one of the most active traders in the House.",
     "holdings": {"MSFT": 25, "AAPL": 10, "GOOGL": 10, "AMZN": 10, "META": 10, "JPM": 10, "NVDA": 10, "V": 5, "HD": 5, "COST": 5}},
    {"name": "Ro Khanna", "source": "congress", "type": "member", "member": "K000389",
     "about": "Trades disclosed by Rep. Ro Khanna (D-CA), who files hundreds of small trades a year.",
     "holdings": {"AAPL": 12, "MSFT": 12, "NVDA": 10, "GOOGL": 10, "AMZN": 10, "JPM": 8, "UNH": 8, "LLY": 8, "COST": 7, "PG": 7, "V": 8}},
    {"name": "Congress Democrats",
     "image": "https://thumb.wikimedia.org/wikipedia/commons/thumb/6/65/Democratic_Party_%28United_States%29_logo_%28traditional%29.svg/330px-Democratic_Party_%28United_States%29_logo_%28traditional%29.svg.png", "source": "congress", "type": "group", "key": "party:D",
     "about": "Combined trades disclosed by Democratic members of Congress.",
     "holdings": {"NVDA": 15, "MSFT": 14, "AAPL": 12, "AMZN": 10, "GOOGL": 10, "AVGO": 8, "CRM": 7, "META": 8, "COST": 8, "NFLX": 8}},
    {"name": "Congress Republicans",
     "image": "https://thumb.wikimedia.org/wikipedia/commons/thumb/0/03/Republican_Party_%28United_States%29_logo_%28traditional%29.svg/330px-Republican_Party_%28United_States%29_logo_%28traditional%29.svg.png", "source": "congress", "type": "group", "key": "party:R",
     "about": "Combined trades disclosed by Republican members of Congress.",
     "holdings": {"MSFT": 12, "NVDA": 12, "JPM": 10, "XOM": 10, "AMZN": 10, "UNH": 8, "CVX": 8, "LMT": 8, "GOOGL": 10, "WMT": 12}},
    # Famous investors (13F filers; CIKs match Sec13fService presets)
    {"name": "Warren Buffett",
     "image": "https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d4/Warren_Buffett_at_the_2015_SelectUSA_Investment_Summit_%28cropped%29.jpg/330px-Warren_Buffett_at_the_2015_SelectUSA_Investment_Summit_%28cropped%29.jpg", "source": "sec13f", "type": "fund", "key": "1067983",
     "about": "Berkshire Hathaway's 13F: Buffett's long-term, concentrated value holdings.",
     "holdings": {"AAPL": 25, "AXP": 18, "BAC": 12, "KO": 11, "CVX": 8, "OXY": 5, "MCO": 5, "CB": 5, "KHC": 4, "GOOGL": 4, "UNH": 3}},
    {"name": "Bill Ackman",
     "image": "https://upload.wikimedia.org/wikipedia/commons/0/07/Valeant_Pharmaceuticals%27_Business_Model_%28headshot%29.jpg", "source": "sec13f", "type": "fund", "key": "1336528",
     "about": "Pershing Square's 13F: a handful of high-conviction positions.",
     "holdings": {"UBER": 20, "BN": 18, "HHH": 12, "GOOGL": 12, "QSR": 10, "AMZN": 9, "HLT": 8, "CMG": 6, "HTZ": 5}},
    {"name": "Cathie Wood",
     "image": "https://thumb.wikimedia.org/wikipedia/commons/thumb/4/44/Cathie_Wood_ARK_Invest_Photo.jpg/330px-Cathie_Wood_ARK_Invest_Photo.jpg", "source": "sec13f", "type": "fund", "key": "1697748",
     "about": "ARK Investment Management's 13F: disruptive-innovation growth stocks.",
     "holdings": {"TSLA": 15, "COIN": 12, "ROKU": 10, "HOOD": 10, "PLTR": 10, "SHOP": 10, "TEM": 9, "CRSP": 8, "RBLX": 8, "AMD": 8}},
    {"name": "David Tepper",
     "image": "https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3d/David_Tepper_01.jpg/330px-David_Tepper_01.jpg", "source": "sec13f", "type": "fund", "key": "1656456",
     "about": "Appaloosa's 13F: big tech plus contrarian China bets.",
     "holdings": {"BABA": 15, "AMZN": 12, "META": 12, "GOOGL": 10, "NVDA": 10, "MSFT": 8, "UBER": 8, "PDD": 8, "AMD": 6, "MU": 6, "JD": 5}},
    {"name": "Ray Dalio", "source": "sec13f", "type": "fund", "key": "1350694",
     "image": "https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1f/Web_Summit_2018_-_Forum_-_Day_2%2C_November_7_HM1_7481_%2844858045925%29.jpg/330px-Web_Summit_2018_-_Forum_-_Day_2%2C_November_7_HM1_7481_%2844858045925%29.jpg",
     "about": "Bridgewater Associates' 13F: Dalio's firm, broad and diversified across the market.",
     "holdings": {"SPY": 20, "GOOGL": 10, "NVDA": 10, "MSFT": 8, "AMZN": 8, "META": 8, "CRM": 6, "PG": 6, "JNJ": 6, "KO": 6, "PEP": 6, "COST": 6}},
]


async def add() -> None:
    async with SessionFactory() as session:
        admin = (await session.execute(
            select(User).where(User.role == "ultimate_admin", User.deleted_at.is_(None)).order_by(User.id).limit(1)
        )).scalar_one_or_none()

        member_ids: dict[str, int] = {}
        for m in MEMBERS:
            row = (await session.execute(
                select(CongressMember).where(CongressMember.member_key == m["bioguide_id"])
            )).scalar_one_or_none()
            if row is None:
                row = CongressMember(member_key=m["bioguide_id"], **m)
                session.add(row)
                await session.flush()
            member_ids[m["bioguide_id"]] = row.id

        added = 0
        for p in PORTFOLIOS:
            assert sum(p["holdings"].values()) == 100, p["name"]
            exists = (await session.execute(select(Portfolio.id).where(Portfolio.name == p["name"]))).first()
            if exists:
                print(f"skip   {p['name']} (already there)")
                continue
            portfolio = Portfolio(
                name=p["name"],
                description=f"{p['about']} {DEMO}",
                icon_url=p.get("image"),
                is_active=True,
                created_by_id=admin.id if admin else None,
                source=PortfolioSource(p["source"]),
                source_type=p["type"],
                source_key=str(member_ids[p["member"]]) if p.get("member") else p["key"],
            )
            session.add(portfolio)
            await session.flush()
            for ticker, pct in p["holdings"].items():
                session.add(PortfolioHolding(portfolio_id=portfolio.id, ticker=ticker, target_pct=Decimal(pct)))
            added += 1
            print(f"added  {p['name']} ({len(p['holdings'])} holdings)")
        await session.commit()
        print(f"{added} portfolio(s) added")

        # The demo members' official portraits (normally downloaded by the congress fetch job).
        import base64
        from app.congress import Photos
        from app.congress.Common import PoliteSession, SourceError
        from app.controllers.CongressDbContext import CongressDbContext
        db, http = CongressDbContext(session), PoliteSession()
        for m in MEMBERS:
            if await db.photo(m["bioguide_id"]):
                continue
            try:
                status, data = await asyncio.to_thread(Photos.fetch_photo, http, m["bioguide_id"])
            except SourceError as e:
                print(f"photo  {m['name']}: download failed ({type(e).__name__})")
                continue
            await db.save_photo(m["bioguide_id"], status, base64.b64decode(data) if data else None)
            await session.commit()
            print(f"photo  {m['name']}: {status}")


async def remove() -> None:
    names = [p["name"] for p in PORTFOLIOS]
    async with SessionFactory() as session:
        result = await session.execute(
            delete(Portfolio).where(Portfolio.name.in_(names), Portfolio.description.contains(DEMO))
        )
        await session.commit()
        print(f"{result.rowcount} demo portfolio(s) removed")


async def performance() -> None:
    from app.performance import Sources
    from app.services.PerformanceService import PERIOD_DAYS, PerformanceService, _Plan

    class DemoPerformance(PerformanceService):
        async def plan(self, portfolio, today):
            if DEMO not in (portfolio.description or ""):
                return await super().plan(portfolio, today)
            holdings = (await self.session.execute(
                select(PortfolioHolding).where(PortfolioHolding.portfolio_id == portfolio.id)
            )).scalars().all()
            weights = {h.ticker.upper(): float(h.target_pct) for h in holdings}
            start = (today - timedelta(days=PERIOD_DAYS + 1)).isoformat()
            events, weights_for = Sources.changes([(start, weights)])
            return _Plan(portfolio, events, weights_for, set(weights), False, "holdings_history")

    async with SessionFactory() as session:
        summary = await DemoPerformance(session).run()
    print(summary)


def main() -> None:
    if settings.ENV == "production":
        sys.exit("Refusing to seed demo portfolios in production.")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--remove", action="store_true", help="delete the demo portfolios")
    parser.add_argument("--performance", action="store_true", help="backtest the demo portfolios against SPY")
    args = parser.parse_args()
    asyncio.run(remove() if args.remove else performance() if args.performance else add())


if __name__ == "__main__":
    main()
