"""Seed 10 demo tracker portfolios for local testing (development only).

    poetry run python -m scripts.seed_demo_portfolios          # add (skips names that exist)
    poetry run python -m scripts.seed_demo_portfolios --remove # delete them again

The holdings are rough approximations of each source's publicly reported positions,
typed in by hand so the app has something to show. They are NOT the output of the
tracker pipeline and are labelled "Demo data" in every description. To get real
allocations, turn on CONGRESS_FETCH_ENABLED / SEC13F_FETCH_ENABLED and publish the
drafts from Admin → Trackers; a draft for one of these portfolios replaces its demo
holdings through the normal review flow.

Refuses to run when ENV=production.
"""
import argparse
import asyncio
import sys
from decimal import Decimal

from sqlalchemy import delete, select

from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.models.CongressModel import CongressMember
from app.models.PortfolioModel import Portfolio, PortfolioHolding, PortfolioSource
from app.models.UserModel import User

DEMO = "Demo data for local testing: an approximation of publicly reported holdings, not live tracker output."

# Current House members (public Bioguide records).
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
    {"name": "Congress Democrats", "source": "congress", "type": "group", "key": "party:D",
     "about": "Combined trades disclosed by Democratic members of Congress.",
     "holdings": {"NVDA": 15, "MSFT": 14, "AAPL": 12, "AMZN": 10, "GOOGL": 10, "AVGO": 8, "CRM": 7, "META": 8, "COST": 8, "NFLX": 8}},
    {"name": "Congress Republicans", "source": "congress", "type": "group", "key": "party:R",
     "about": "Combined trades disclosed by Republican members of Congress.",
     "holdings": {"MSFT": 12, "NVDA": 12, "JPM": 10, "XOM": 10, "AMZN": 10, "UNH": 8, "CVX": 8, "LMT": 8, "GOOGL": 10, "WMT": 12}},
    # Famous investors (13F filers; CIKs match Sec13fService presets)
    {"name": "Warren Buffett", "source": "sec13f", "type": "fund", "key": "1067983",
     "about": "Berkshire Hathaway's 13F: Buffett's long-term, concentrated value holdings.",
     "holdings": {"AAPL": 25, "AXP": 18, "BAC": 12, "KO": 11, "CVX": 8, "OXY": 5, "MCO": 5, "CB": 5, "KHC": 4, "GOOGL": 4, "UNH": 3}},
    {"name": "Bill Ackman", "source": "sec13f", "type": "fund", "key": "1336528",
     "about": "Pershing Square's 13F: a handful of high-conviction positions.",
     "holdings": {"UBER": 20, "BN": 18, "HHH": 12, "GOOGL": 12, "QSR": 10, "AMZN": 9, "HLT": 8, "CMG": 6, "HTZ": 5}},
    {"name": "Cathie Wood", "source": "sec13f", "type": "fund", "key": "1697748",
     "about": "ARK Investment Management's 13F: disruptive-innovation growth stocks.",
     "holdings": {"TSLA": 15, "COIN": 12, "ROKU": 10, "HOOD": 10, "PLTR": 10, "SHOP": 10, "TEM": 9, "CRSP": 8, "RBLX": 8, "AMD": 8}},
    {"name": "David Tepper", "source": "sec13f", "type": "fund", "key": "1656456",
     "about": "Appaloosa's 13F: big tech plus contrarian China bets.",
     "holdings": {"BABA": 15, "AMZN": 12, "META": 12, "GOOGL": 10, "NVDA": 10, "MSFT": 8, "UBER": 8, "PDD": 8, "AMD": 6, "MU": 6, "JD": 5}},
    {"name": "Stanley Druckenmiller", "source": "sec13f", "type": "fund", "key": "1536411",
     "about": "Duquesne Family Office's 13F: macro-driven picks that change often.",
     "holdings": {"NTRA": 15, "INSM": 12, "TEVA": 12, "WWD": 10, "CPNG": 10, "AMZN": 10, "MSFT": 8, "GOOGL": 8, "MELI": 8, "GE": 7}},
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


async def remove() -> None:
    names = [p["name"] for p in PORTFOLIOS]
    async with SessionFactory() as session:
        result = await session.execute(
            delete(Portfolio).where(Portfolio.name.in_(names), Portfolio.description.contains(DEMO))
        )
        await session.commit()
        print(f"{result.rowcount} demo portfolio(s) removed")


def main() -> None:
    if settings.ENV == "production":
        sys.exit("Refusing to seed demo portfolios in production.")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--remove", action="store_true", help="delete the demo portfolios")
    args = parser.parse_args()
    asyncio.run(remove() if args.remove else add())


if __name__ == "__main__":
    main()
