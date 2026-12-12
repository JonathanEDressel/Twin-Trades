"""Seed test users with subscriptions, linked accounts, portfolio copies and order history
so the admin screens have something to show (development only).

    poetry run python -m scripts.seed_test_users           # add (skips if they exist)
    poetry run python -m scripts.seed_test_users --remove  # delete them and everything they own

Every test user has an @example.com email (reserved, never delivered) and a username
starting with "test_".
They all sign in with the password printed at the end. Linked Robinhood and Fidelity
accounts are placeholders with no stored login: they show up in the admin screens but
can't trade (linking for real goes through the app). Nothing is written to the
hash-chained brokerage audit log.

Needs the demo portfolios (scripts.seed_demo_portfolios) for the portfolio copies.
Refuses to run when ENV=production.
"""
import argparse
import asyncio
import hashlib
import random
import secrets
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import delete, or_, select

from app.helper.Config import settings
from app.helper.Database import SessionFactory
from app.helper.Plans import PRODUCTS
from app.helper.Security import Security
from app.models.AdminModel import ChangeLog, ErrorLog
from app.models.BrokerageModel import BrokerageConnection
from app.models.OrderModel import (
    BatchOrderStatus, ContributionKind, MembershipPosition, PortfolioContribution, TradeBatch,
    TradeBatchKind, TradeBatchOrder, TradeBatchStatus, UserConfirmation,
)
from app.models.PortfolioModel import Portfolio, PortfolioHolding, UserPortfolio
from app.models.SubscriptionModel import Subscription, SubscriptionStatus
from app.models.TradeModel import Trade, TradeAction, TradeStatus
from app.models.UserModel import User, UserRole
from app.schemas.TradeBatch import DISCLAIMER_VERSION

DOMAIN = "example.com"          # reserved (RFC 2606): mail to it goes nowhere
OLD_DOMAINS = ("twintrades.test",)   # earlier seeds; .test fails email validation at sign-in
PASSWORD = "TestUser!2026"
ERROR_TAG = "[test data] "
_P = "com.twintrades.app"
BROKER_NAMES = {"simulated": "Simulated", "robinhood": "Robinhood", "fidelity": "Fidelity"}

# Rough prices for the demo portfolios' tickers (test data only).
PRICES = {
    "AAPL": 232, "MSFT": 425, "NVDA": 138, "GOOGL": 172, "AMZN": 205, "AVGO": 168, "CRM": 330, "PANW": 182,
    "VST": 150, "TEM": 55, "META": 590, "JPM": 240, "V": 312, "HD": 410, "COST": 920, "UNH": 560, "LLY": 790,
    "PG": 170, "NFLX": 880, "BRK.B": 470, "KO": 63, "BAC": 46, "AXP": 300, "OXY": 50, "CVX": 155, "KHC": 30,
}

# username, display name, role, active, exempt, sim, product (monthly | annual | lifetime | None), sub status,
# joined days ago, connections [(slug, last4, can_trade, revoked)], copies [(portfolio, amount)]
USERS = [
    ("test_maya", "Maya Chen", "user", True, False, True, "monthly", "active", 120,
     [("simulated", "4821", True, False)], [("Nancy Pelosi", 2500), ("Warren Buffett", 1500)]),
    ("test_jordan", "Jordan Patel", "user", True, False, False, "monthly", "active", 95,
     [("robinhood", "1934", True, False)], [("Josh Gottheimer", 800)]),
    ("test_sam", "Sam Rivera", "user", True, False, False, "monthly", "active", 80,
     [("fidelity", "7710", True, False), ("robinhood", "5521", None, False)],
     [("Ro Khanna", 5000), ("Congress Democrats", 3000), ("Cathie Wood", 1200)]),
    ("test_alex", "Alex Kim", "user", True, False, False, "annual", "active", 200,
     [("fidelity", "0042", True, False)], [("Bill Ackman", 10000)]),
    ("test_riley", "Riley Brooks", "user", True, False, True, "annual", "grace_period", 150,
     [("simulated", "3307", True, False)], [("Nancy Pelosi", 1000)]),
    ("test_casey", "Casey Morgan", "user", True, False, False, "annual", "cancelled", 60,
     [("robinhood", "8890", True, True)], []),
    ("test_taylor", "Taylor Nguyen", "user", True, False, False, "monthly", "expired", 300,
     [], []),
    ("test_drew", "Drew Thompson", "user", True, False, False, "lifetime", "active", 400,
     [("robinhood", "2268", True, False)], [("Congress Republicans", 2000)]),
    ("test_quinn", "Quinn Foster", "user", False, False, False, None, None, 45,
     [("fidelity", "6613", False, True)], []),
    ("test_morgan", "Morgan Lee", "user", True, True, False, None, None, 30,
     [], []),
    ("test_avery", "Avery Diaz", "user", True, False, False, None, None, 3,
     [], []),
    ("test_ops", "Ops Admin", "admin", True, True, True, None, None, 180,
     [("simulated", "9001", True, False)], [("Warren Buffett", 500)]),
]

# Extra order batches with problems: (username, kind, status, reason, days ago)
PROBLEM_BATCHES = [
    ("test_jordan", TradeBatchKind.add_funds, TradeBatchStatus.failed, "live_trading_off", 1),
    ("test_sam", TradeBatchKind.rebalance, TradeBatchStatus.partial, "not_enough_cash", 2),
    ("test_sam", TradeBatchKind.add_funds, TradeBatchStatus.failed, "user_present_required", 4),
    ("test_alex", TradeBatchKind.rebalance, TradeBatchStatus.partial, "broker_error", 5),
    ("test_drew", TradeBatchKind.withdraw, TradeBatchStatus.failed, "not_enough_shares_at_broker", 6),
    ("test_maya", TradeBatchKind.add_funds, TradeBatchStatus.expired, None, 0),
    ("test_riley", TradeBatchKind.rebalance, TradeBatchStatus.cancelled, None, 3),
]

ERRORS = [
    ("/trades/confirm", "POST", 500, "TimeoutError"),
    ("/brokerages/direct/fidelity/link", "POST", 502, "BrokerUnavailable"),
    ("/portfolios/marketplace", "GET", 500, "OperationalError"),
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hex() -> str:
    return hashlib.sha256(secrets.token_bytes(32)).hexdigest()


def _price(ticker: str) -> Decimal:
    return Decimal(str(PRICES.get(ticker, 100)))


async def _test_user_ids(session) -> list[int]:
    domains = (DOMAIN, *OLD_DOMAINS)
    rows = await session.execute(select(User.id).where(
        User.username.like("test!_%", escape="!"),
        or_(*(User.email.like(f"%@{d}") for d in domains)),
    ))
    return [r[0] for r in rows]


def _batch(user, kind, status, when, conn, membership=None, portfolio=None, amount=None) -> TradeBatch:
    return TradeBatch(
        user_id=user.id, kind=kind, status=status,
        portfolio_id=portfolio.id if portfolio else None,
        membership_id=membership.id if membership else None,
        brokerage_connection_id=conn.id if conn else None,
        amount=Decimal(amount) if amount is not None else None,
        token_hash=_hex(), payload_hash=_hex(),
        expires_at=when + timedelta(seconds=120),
        confirmed_at=None if status in (TradeBatchStatus.expired, TradeBatchStatus.cancelled) else when + timedelta(seconds=40),
        completed_at=when + timedelta(minutes=1) if status in (
            TradeBatchStatus.completed, TradeBatchStatus.partial, TradeBatchStatus.failed) else None,
        created_at=when,
    )


async def _confirm(session, user, batch):
    if batch.confirmed_at is None:
        return
    session.add(UserConfirmation(
        user_id=user.id, batch_id=batch.id, confirmed_at=batch.confirmed_at, payload_hash=batch.payload_hash,
        step_up_jti=uuid.uuid4().hex, session_id=uuid.uuid4().hex, disclaimer_version=DISCLAIMER_VERSION,
        ip_address="127.0.0.1", user_agent="seed_test_users",
    ))


async def _order(session, user, batch, seq, ticker, action, amount, status, conn, membership=None,
                 reason=None, when=None) -> TradeBatchOrder:
    price = _price(ticker)
    amount = Decimal(amount).quantize(Decimal("0.01"))
    units = (amount / price).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)
    order = TradeBatchOrder(
        batch_id=batch.id, seq=seq, membership_id=membership.id if membership else None,
        brokerage_connection_id=conn.id if conn else None, ticker=ticker, action=action,
        units=units if action == "sell" else None, notional=amount if action == "buy" else None,
        est_price=price, est_amount=amount, status=status, client_order_id=str(uuid.uuid4()),
        block_reason=reason,
    )
    session.add(order)
    await session.flush()
    if status in (BatchOrderStatus.filled, BatchOrderStatus.submitted, BatchOrderStatus.failed):
        trade = Trade(
            user_id=user.id, brokerage_connection_id=conn.id if conn else None, ticker=ticker,
            action=TradeAction(action), quantity=units.quantize(Decimal("0.01")) or Decimal("0.01"),
            price=price if status == BatchOrderStatus.filled else None,
            status={BatchOrderStatus.filled: TradeStatus.filled, BatchOrderStatus.submitted: TradeStatus.submitted,
                    BatchOrderStatus.failed: TradeStatus.failed}[status],
            broker_order_id=f"TEST-{uuid.uuid4().hex[:10].upper()}" if status != BatchOrderStatus.failed else None,
            client_order_id=order.client_order_id, batch_id=batch.id,
            filled_units=units if status == BatchOrderStatus.filled else None,
            error_message=reason if status == BatchOrderStatus.failed else None,
            executed_at=when, created_at=when or _now(),
        )
        session.add(trade)
        await session.flush()
        order.trade_id = trade.id
    return order


async def seed() -> None:
    async with SessionFactory() as session:
        if await _test_user_ids(session):
            print("Test users already exist. Run with --remove first to re-create them.")
            return
        portfolios = {p.name: p for p in (await session.execute(select(Portfolio))).scalars()}
        holdings: dict[int, list[PortfolioHolding]] = {}
        for h in (await session.execute(select(PortfolioHolding))).scalars():
            holdings.setdefault(h.portfolio_id, []).append(h)
        admin = (await session.execute(
            select(User).where(User.role == UserRole.ultimate_admin, User.deleted_at.is_(None)).limit(1)
        )).scalar_one_or_none()

        password_hash = Security.hash_password(PASSWORD)
        rng = random.Random(7)
        users: dict[str, User] = {}
        conns: dict[str, list[BrokerageConnection]] = {}
        copies: dict[str, list[tuple[UserPortfolio, Portfolio]]] = {}
        missing: set[str] = set()

        for (username, display, role, active, exempt, sim, product, status, days,
             connections, user_copies) in USERS:
            joined = _now() - timedelta(days=days, hours=rng.randint(0, 20))
            user = User(
                email=f"{username.removeprefix('test_')}@{DOMAIN}", username=username, display_name=display,
                password_hash=password_hash, role=UserRole(role), is_active=active, subscription_exempt=exempt,
                sim_trading_enabled=sim, live_trading_enabled=bool(user_copies) and not sim,
                created_at=joined, updated_at=joined,
            )
            session.add(user)
            await session.flush()
            users[username] = user

            if product:
                p = PRODUCTS[f"{_P}.{product}"]
                period = {"monthly": 30, "annual": 365}.get(p.plan.value)
                expires = None if period is None else (
                    _now() - timedelta(days=5) if status == "expired" else _now() + timedelta(days=rng.randint(3, period))
                )
                session.add(Subscription(
                    user_id=user.id, plan=p.plan, status=SubscriptionStatus(status),
                    apple_transaction_id=f"TEST-{uuid.uuid4().hex}", apple_original_transaction_id=f"TEST-{uuid.uuid4().hex}",
                    amount_paid=p.price, product_id=p.product_id, portfolio_slots=p.slots, expires_at=expires,
                    cancelled_at=_now() - timedelta(days=2) if status == "cancelled" else None,
                    created_at=joined + timedelta(hours=1),
                ))

            conns[username] = []
            for slug, last4, can_trade, revoked in connections:
                linked = joined + timedelta(days=rng.randint(0, max(1, days // 3)))
                conn = BrokerageConnection(
                    user_id=user.id, brokerage_slug=slug, account_id=_hex()[:32],
                    brokerage_name=BROKER_NAMES[slug], account_name="Test account",
                    account_number_masked=last4, can_trade=can_trade, is_active=not revoked,
                    revoked_at=_now() - timedelta(days=rng.randint(1, 10)) if revoked else None,
                    created_at=linked, updated_at=linked,
                )
                session.add(conn)
                await session.flush()
                conns[username].append(conn)

            copies[username] = []
            live_conns = [c for c in conns[username] if c.revoked_at is None]
            for name, amount in user_copies:
                portfolio = portfolios.get(name)
                if portfolio is None or not live_conns:
                    missing.add(name)
                    continue
                conn = live_conns[len(copies[username]) % len(live_conns)]
                started = max(conn.created_at, _now() - timedelta(days=rng.randint(2, 40)))
                membership = UserPortfolio(user_id=user.id, portfolio_id=portfolio.id, brokerage_connection_id=conn.id,
                                           joined_at=started, allocated_amount=Decimal(amount))
                session.add(membership)
                await session.flush()
                copies[username].append((membership, portfolio))

                batch = _batch(user, TradeBatchKind.initial_buy, TradeBatchStatus.completed, started, conn,
                               membership, portfolio, amount)
                session.add(batch)
                await session.flush()
                await _confirm(session, user, batch)
                session.add(PortfolioContribution(membership_id=membership.id, user_id=user.id,
                                                  kind=ContributionKind.start, amount=Decimal(amount),
                                                  batch_id=batch.id, created_at=started))
                for seq, h in enumerate(holdings.get(portfolio.id, [])):
                    dollars = Decimal(amount) * Decimal(h.target_pct) / 100
                    order = await _order(session, user, batch, seq, h.ticker, "buy", dollars, BatchOrderStatus.filled,
                                         conn, membership, when=started + timedelta(minutes=1))
                    session.add(MembershipPosition(membership_id=membership.id, ticker=h.ticker,
                                                   units=(order.est_amount / order.est_price).quantize(Decimal("0.000001"), rounding=ROUND_DOWN),
                                                   cost_basis=order.est_amount))

        for username, kind, status, reason, days in PROBLEM_BATCHES:
            user = users[username]
            when = _now() - timedelta(days=days, hours=rng.randint(1, 10))
            membership, portfolio = copies[username][0] if copies[username] else (None, None)
            conn = next((c for c in conns[username] if c.revoked_at is None), None)
            amount = 500 if kind in (TradeBatchKind.add_funds, TradeBatchKind.withdraw) else None
            batch = _batch(user, kind, status, when, conn, membership, portfolio, amount)
            session.add(batch)
            await session.flush()
            await _confirm(session, user, batch)
            tickers = [h.ticker for h in holdings.get(portfolio.id, [])][:3] if portfolio else ["AAPL", "MSFT"]
            action = "sell" if kind == TradeBatchKind.withdraw else "buy"
            for seq, ticker in enumerate(tickers):
                if status in (TradeBatchStatus.expired, TradeBatchStatus.cancelled):
                    order_status, why = BatchOrderStatus.cancelled if status == TradeBatchStatus.cancelled else BatchOrderStatus.planned, None
                elif status == TradeBatchStatus.partial and seq == 0:
                    order_status, why = BatchOrderStatus.filled, None
                elif reason == "broker_error":
                    order_status, why = BatchOrderStatus.failed, reason
                else:
                    order_status, why = BatchOrderStatus.blocked, reason
                await _order(session, user, batch, seq, ticker, action, rng.randint(80, 400), order_status, conn,
                             membership, why, when + timedelta(minutes=1))

        if admin is not None:
            for username, detail in (("test_quinn", "is_active=False"), ("test_morgan", "subscription_exempt=True"),
                                     ("test_maya", "sim_trading_enabled=True"), ("test_ops", "role: user -> admin")):
                session.add(ChangeLog(actor_id=admin.id, entity_type="user", entity_id=users[username].id,
                                      action="update", detail=detail,
                                      created_at=_now() - timedelta(days=rng.randint(0, 6), hours=rng.randint(0, 20))))
        for i, (path, method, code, kind) in enumerate(ERRORS):
            session.add(ErrorLog(path=path, method=method, status_code=code, message=f"{ERROR_TAG}{kind}",
                                 created_at=_now() - timedelta(hours=3 + i * 17)))

        await session.commit()
        print(f"Added {len(users)} test users (password: {PASSWORD}).")
        if missing:
            print("Skipped copies of portfolios that don't exist yet:", ", ".join(sorted(missing)),
                  "(run scripts.seed_demo_portfolios first)")


async def remove() -> None:
    async with SessionFactory() as session:
        ids = await _test_user_ids(session)
        if ids:
            await session.execute(delete(ChangeLog).where(ChangeLog.entity_type == "user", ChangeLog.entity_id.in_(ids)))
            await session.execute(delete(User).where(User.id.in_(ids)))   # cascades to what they own
        await session.execute(delete(ErrorLog).where(ErrorLog.message.like(f"{ERROR_TAG}%")))
        await session.commit()
        print(f"Removed {len(ids)} test users.")


LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "mysql", "db"}


def main() -> None:
    # It creates an admin (test_ops) with a known password, so only ever on a local
    # development database: not in "test" or an unset environment, not on a remote host.
    if settings.ENV != "development":
        sys.exit(f"Refusing to seed test users: ENV is {settings.ENV!r}, not 'development'.")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--remove", action="store_true", help="delete the test users and what they own")
    parser.add_argument("--i-know", action="store_true",
                        help="allow a database that isn't on this machine (it gets a known-password admin)")
    args = parser.parse_args()
    if settings.DB_HOST.strip().lower() not in LOCAL_DB_HOSTS and not args.i_know and not args.remove:
        sys.exit(f"Refusing to seed test users on {settings.DB_HOST!r}: not a local database. "
                 "Pass --i-know if this really is a private development database.")
    asyncio.run(remove() if args.remove else seed())


if __name__ == "__main__":
    main()
