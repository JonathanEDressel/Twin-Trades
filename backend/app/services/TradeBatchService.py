"""Preview a set of orders, then confirm it with a swipe (Phase 1.5 + 4.3).

preview_*  -> computes the exact orders, runs the safety checks, stores a
              TradeBatch with a single-use token (valid PREVIEW_SECONDS) and
              returns what the user will approve.
confirm    -> needs the token, a step-up token and the acknowledgement; writes
              the UserConfirmation and hands the batch to OrderGateway, which
              places exactly those orders.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.brokerages.Credentials import build_creds
from app.brokerages.Factory import BrokerageFactory
from app.helper.Logger import logger
from app.helper import AppSettings, OrderPlanning
from app.helper.ErrorHandler import AppError, BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.helper.Security import Security
from app.models.BrokerageModel import BrokerageConnection
from app.models.OrderModel import (
    BatchOrderStatus, ContributionKind, MembershipPosition, PortfolioContribution, TradeBatch, TradeBatchKind,
    TradeBatchOrder, TradeBatchStatus, UserConfirmation,
)
from app.models.PortfolioModel import Portfolio, UserPortfolio
from app.models.TradeModel import RebalanceEvent, RebalanceEventStatus, UserRebalanceDecision
from app.models.UserModel import User
from app.schemas.TradeBatch import (
    ACKNOWLEDGEMENT_TEXT, DISCLAIMER_VERSION, PreviewCheck, PreviewOrder, ReceiptOrder,
    TradePreviewResponse, TradeReceiptResponse, disclaimer_for,
)
from app.services.OrderGateway import OrderGateway, new_client_order_id, payload_hash

PREVIEW_SECONDS = 120
ZERO = Decimal("0")

REASON_TEXT = {
    "live_trading_off": "Live trading is off. Turn it on in Settings › Trading.",
    "sim_trading_off": "Simulated trading is off for your account.",
    "left_portfolio": "You stopped following this portfolio.",
    "account_closed": "This account is closed.",
    # Limits were removed in December 2026; kept so older blocked orders still read well.
    "over_per_order_limit": "Over your per-order limit.",
    "over_daily_limit": "Over your daily trading limit.",
    "not_enough_shares_in_copy": "This portfolio doesn't hold that many shares.",
    "not_enough_shares_at_broker": "Your brokerage account doesn't hold that many shares.",
    "not_enough_cash": "Not enough cash in the account.",
    "awaiting_settlement": "Waiting for sale proceeds to settle; it goes out as soon as they do.",
    "connection_unavailable": "That brokerage account is no longer connected.",
    "user_present_required": "This account only trades while you approve. Review the trades again.",
    "read_only_account": "That brokerage account is connected read-only. Enable trading for it in Settings › Brokerages.",
    "broker_error": "The brokerage didn't accept the order.",
    "deferred_window_ended": "Sale proceeds didn't settle in time.",
    "no_confirmation": "No confirmation was recorded.",
    "not_placed": "The app stopped before this order was sent. Nothing was placed.",
    "outcome_unknown": "We couldn't confirm whether this order went through. Check your brokerage.",
}


def _reason_text(code: str | None) -> str | None:
    if code is None:
        return None
    if code.startswith("check_failed"):
        return "The brokerage couldn't be reached to check this order."
    if code.startswith("broker_"):
        return REASON_TEXT["broker_error"]
    return REASON_TEXT.get(code, code)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _money(value: Decimal) -> str:
    return f"${value:,.2f}"


def _account_label(conn: BrokerageConnection) -> str:
    parts = [conn.brokerage_name or conn.brokerage_slug.title()]
    if conn.account_name:
        parts.append(conn.account_name)
    if conn.account_number_masked:
        parts.append(conn.account_number_masked)
    return " ".join(parts)


class _Leg:
    """One brokerage account's share of a batch."""

    def __init__(self, connection: BrokerageConnection, membership_id: int | None, plan: OrderPlanning.Plan):
        self.connection = connection
        self.membership_id = membership_id
        self.plan = plan


class TradeBatchService:

    def __init__(self, session: AsyncSession):
        self.session = session

    # ── Previews ─────────────────────────────────────────────────────────────

    async def preview_initial_buy(self, user: User, portfolio_id: int, connection_id: int,
                                  amount: Decimal) -> TradePreviewResponse:
        portfolio = await self._active_portfolio(portfolio_id)
        from app.services.EntitlementService import EntitlementService
        await EntitlementService(self.session).assert_can_start(user, portfolio_id)
        minimum = await AppSettings.min_investment(self.session)
        if amount < minimum:
            raise AppError(400, f"The minimum to start a portfolio is {_money(minimum)}.", code="BELOW_MINIMUM")
        connection = await self._owned_connection(user.id, connection_id)
        duplicate = (await self.session.execute(
            select(UserPortfolio.id).where(
                UserPortfolio.user_id == user.id, UserPortfolio.portfolio_id == portfolio_id,
                UserPortfolio.brokerage_connection_id == connection_id, UserPortfolio.left_at.is_(None),
            )
        )).first()
        if duplicate:
            raise ConflictError("You already copy this portfolio in that brokerage account")

        from app.controllers.PortfolioDbContext import PortfolioDbContext
        holdings = await PortfolioDbContext(self.session).find_holdings(portfolio_id)
        weights = OrderPlanning.weights_from_pcts({h.ticker: h.target_pct for h in holdings})
        if not weights:
            raise BadRequestError("This portfolio has no holdings yet")
        adapter = BrokerageFactory.get(connection.brokerage_slug)
        creds = await build_creds(self.session, connection)
        prices = await self._prices(adapter, creds, list(weights))
        plan = OrderPlanning.plan_initial(weights, amount, prices, adapter.SUPPORTS_FRACTIONAL)
        legs = [_Leg(connection, None, plan)]
        return await self._store_preview(user, TradeBatchKind.initial_buy, portfolio, legs,
                                         brokerage_connection_id=connection_id, amount=amount)

    async def preview_add(self, user: User, portfolio_id: int, connection_id: int | None,
                          amount: Decimal) -> TradePreviewResponse:
        """Buys that put more money into one copy. Nothing is sold."""
        portfolio = await self._active_portfolio(portfolio_id)
        from app.services.EntitlementService import EntitlementService
        await EntitlementService(self.session).assert_within_limit(user)
        if amount < AppSettings.MIN_CHANGE:
            raise AppError(400, f"The smallest amount to add is {_money(AppSettings.MIN_CHANGE)}.", code="BELOW_MINIMUM")
        membership, connection = await self._copy(user.id, portfolio_id, connection_id)
        weights = await self._live_weights(portfolio_id)
        positions = await self._positions(membership.id)
        adapter = BrokerageFactory.get(connection.brokerage_slug)
        creds = await build_creds(self.session, connection)
        prices = await self._prices(adapter, creds, sorted(set(weights) | set(positions)))
        plan = OrderPlanning.plan_add(weights, positions, prices, amount, adapter.SUPPORTS_FRACTIONAL)
        return await self._store_preview(user, TradeBatchKind.add_funds, portfolio, [_Leg(connection, membership.id, plan)],
                                         brokerage_connection_id=connection.id, amount=amount,
                                         membership_id=membership.id)

    async def preview_withdraw(self, user: User, portfolio_id: int, connection_id: int | None,
                               amount: Decimal) -> TradePreviewResponse:
        """Sells raising about `amount` from one copy's own shares. The cash stays in the
        brokerage account; nothing is transferred out."""
        if amount < AppSettings.MIN_CHANGE:
            raise AppError(400, f"The smallest amount to withdraw is {_money(AppSettings.MIN_CHANGE)}.",
                           code="BELOW_MINIMUM")
        portfolio = await self._portfolio(portfolio_id)
        membership, connection = await self._copy(user.id, portfolio_id, connection_id)
        positions = await self._positions(membership.id)
        if not positions:
            raise BadRequestError("This copy doesn't hold any shares yet")
        weights = await self._live_weights(portfolio_id, required=False)
        adapter = BrokerageFactory.get(connection.brokerage_slug)
        creds = await build_creds(self.session, connection)
        prices = await self._prices(adapter, creds, sorted(set(weights) | set(positions)))
        value = OrderPlanning.copy_value(positions, prices)
        if amount >= value * Decimal("0.95"):
            raise AppError(400, f"This copy is worth about {_money(value)}. To take out (nearly) all of it, "
                                "use Sell all instead.", code="WITHDRAW_ALL")
        plan = OrderPlanning.plan_withdraw(weights, positions, prices, amount, adapter.SUPPORTS_FRACTIONAL)
        return await self._store_preview(user, TradeBatchKind.withdraw, portfolio, [_Leg(connection, membership.id, plan)],
                                         brokerage_connection_id=connection.id, amount=amount,
                                         membership_id=membership.id)

    async def preview_rebalance(self, user: User, event_id: int) -> TradePreviewResponse:
        from app.controllers.RebalanceDbContext import RebalanceDbContext
        rebalance_db = RebalanceDbContext(self.session)
        event = await rebalance_db.find_by_id(event_id)
        expires = event.expires_at if event else None
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if event is None or event.status != RebalanceEventStatus.pending_confirmation or expires < _now():
            raise NotFoundError("This update is no longer available")
        if await rebalance_db.find_user_decision(user.id, event_id):
            raise ConflictError("You've already responded to this update")
        memberships = await self._memberships(user.id, event.portfolio_id)
        if not memberships:
            raise NotFoundError("This update is no longer available")
        portfolio = await self._portfolio(event.portfolio_id)

        holdings = await rebalance_db.find_event_holdings(event_id)
        weights = OrderPlanning.weights_from_pcts({h.ticker: h.target_pct for h in holdings})
        legs: list[_Leg] = []
        fully_priced: list[bool] = []
        skipped = 0
        for membership in memberships:
            connection = await self._usable_connection(user.id, membership.brokerage_connection_id)
            if connection is None:
                skipped += 1      # never fall back to some other account
                continue
            positions = await self._positions(membership.id)
            adapter = BrokerageFactory.get(connection.brokerage_slug)
            creds = await build_creds(self.session, connection)
            needed = sorted(set(weights) | set(positions))
            prices = await self._prices(adapter, creds, needed)
            plan = OrderPlanning.plan_rebalance(weights, positions, prices, adapter.SUPPORTS_FRACTIONAL)
            legs.append(_Leg(connection, membership.id, plan))
            fully_priced.append(bool(positions) and all(prices.get(t) for t in needed))
        # "Already matches" only when it truly does: every copy holds shares, every price was
        # known and nothing was left out. A price outage must never close an update unseen.
        if legs and not skipped and all(fully_priced) and not any(
                leg.plan.orders or leg.plan.dropped or not leg.plan.plan_value for leg in legs):
            # Every copy already matches the new targets (within the rebalance threshold):
            # nothing to place, so the update is done for this user. Without this it would
            # stay "waiting for you" until it expired, with nothing to approve.
            await rebalance_db.insert_user_decision(user.id, event_id, "confirmed")
            await self.session.commit()
            return await self._store_preview(user, TradeBatchKind.rebalance, portfolio, legs,
                                             rebalance_event_id=event_id, extra_checks=[PreviewCheck(
                                                 ok=True, blocking=False, code="ALREADY_ALIGNED",
                                                 text="Your copy already matches the new targets, so there's "
                                                      "nothing to buy or sell. This update is done.")])
        extra = []
        if skipped:
            extra.append(PreviewCheck(
                ok=False, blocking=False, code="MEMBERSHIP_SKIPPED",
                text=f"{skipped} copy of this portfolio has no connected brokerage account and is left unchanged."
                if skipped == 1 else
                f"{skipped} copies of this portfolio have no connected brokerage account and are left unchanged.",
            ))
        return await self._store_preview(user, TradeBatchKind.rebalance, portfolio, legs,
                                         rebalance_event_id=event_id, extra_checks=extra)

    async def preview_full_sell(self, user: User, portfolio_id: int) -> TradePreviewResponse:
        memberships = await self._memberships(user.id, portfolio_id)
        if not memberships:
            raise NotFoundError("You don't copy this portfolio")
        portfolio = await self._portfolio(portfolio_id)
        legs: list[_Leg] = []
        for membership in memberships:
            connection = await self._usable_connection(user.id, membership.brokerage_connection_id)
            positions = await self._positions(membership.id)
            if connection is None or not positions:
                continue
            adapter = BrokerageFactory.get(connection.brokerage_slug)
            creds = await build_creds(self.session, connection)
            prices = await self._prices(adapter, creds, sorted(positions))
            legs.append(_Leg(connection, membership.id, OrderPlanning.plan_full_sell(positions, prices)))
        return await self._store_preview(user, TradeBatchKind.full_sell, portfolio, legs)

    # ── Confirmation ─────────────────────────────────────────────────────────

    async def confirm(self, user: User, session_id: str, step_up_jti: str, batch_token: str,
                      acknowledged: bool, ip_address: str | None, user_agent: str | None,
                      device_key: str | None = None, direct_code: str | None = None) -> TradeReceiptResponse:
        """Sign in to any user-present account first (nothing is claimed if that fails, so
        the same review can be retried with a code), then confirm and place."""
        from app.services.DirectLoginService import DirectLoginService, close_all
        if not acknowledged:
            raise BadRequestError("Please tick the acknowledgement to continue")
        conn_ids = (await self.session.execute(
            select(TradeBatchOrder.brokerage_connection_id).join(TradeBatch, TradeBatch.id == TradeBatchOrder.batch_id)
            .where(TradeBatch.token_hash == Security.hash_opaque_token(batch_token), TradeBatch.user_id == user.id,
                   TradeBatch.status == TradeBatchStatus.previewed)
            .distinct()
        )).scalars().all()
        connections = (await self.session.execute(
            select(BrokerageConnection).where(BrokerageConnection.id.in_(conn_ids), BrokerageConnection.user_id == user.id)
        )).scalars().all() if conn_ids else []
        sessions = await DirectLoginService(self.session).open_for(user.id, list(connections), device_key, direct_code)
        try:
            return await self._confirm(user, session_id, step_up_jti, batch_token, acknowledged, ip_address,
                                       user_agent, sessions)
        finally:
            await close_all(sessions)

    async def _confirm(self, user: User, session_id: str, step_up_jti: str, batch_token: str,
                       acknowledged: bool, ip_address: str | None, user_agent: str | None,
                       direct_sessions: dict) -> TradeReceiptResponse:
        if not acknowledged:
            raise BadRequestError("Please tick the acknowledgement to continue")

        # One confirmation at a time per user: makes the duplicate checks below race-free.
        await self.session.execute(select(User.id).where(User.id == user.id).with_for_update())

        batch = (await self.session.execute(
            select(TradeBatch).where(
                TradeBatch.token_hash == Security.hash_opaque_token(batch_token),
                TradeBatch.user_id == user.id,
            )
        )).scalar_one_or_none()
        if batch is None:
            raise NotFoundError("This review was not found. Review the trades again.")
        # The plan may have changed since the preview (or two previews raced for one slot).
        if batch.kind in (TradeBatchKind.initial_buy, TradeBatchKind.add_funds):
            from app.services.EntitlementService import EntitlementService
            entitlements = EntitlementService(self.session)
            if batch.kind == TradeBatchKind.initial_buy:
                await entitlements.assert_can_start(user, batch.portfolio_id)
            else:
                await entitlements.assert_within_limit(user)

        now = _now()
        claimed = await self.session.execute(
            update(TradeBatch)
            .where(
                TradeBatch.id == batch.id,
                TradeBatch.status == TradeBatchStatus.previewed,
                TradeBatch.expires_at > now,
            )
            .values(status=TradeBatchStatus.confirmed, confirmed_at=now,
                    execute_until=now + timedelta(days=3))
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            await self.session.rollback()
            raise AppError(409, "This review has expired or was already used. Review the trades again.",
                           code="BATCH_EXPIRED")

        orders = await self._orders(batch.id)
        if payload_hash(orders) != batch.payload_hash:
            await self.session.rollback()
            raise AppError(409, "The orders changed. Review the trades again.", code="BATCH_EXPIRED")

        if batch.kind == TradeBatchKind.rebalance:
            # A newer update (or the 72-hour window) may have closed this one since the preview.
            event = await self.session.get(RebalanceEvent, batch.rebalance_event_id) if batch.rebalance_event_id else None
            if event is None or event.status != RebalanceEventStatus.pending_confirmation:
                await self.session.rollback()
                raise AppError(409, "This update was replaced by a newer one. Review the trades again.",
                               code="BATCH_EXPIRED")

        try:
            if batch.kind == TradeBatchKind.rebalance:
                self.session.add(UserRebalanceDecision(
                    user_id=user.id, event_id=batch.rebalance_event_id, decision="confirmed", decided_at=now,
                ))
            elif batch.kind == TradeBatchKind.initial_buy:
                membership = await self._create_membership(user.id, batch)
                membership.allocated_amount = batch.amount
                for order in orders:
                    order.membership_id = membership.id
                self._contribution(user.id, membership.id, batch, ContributionKind.start)
            elif batch.kind in (TradeBatchKind.add_funds, TradeBatchKind.withdraw):
                membership = await self.session.get(UserPortfolio, batch.membership_id) if batch.membership_id else None
                if membership is None or membership.left_at is not None:
                    await self.session.rollback()
                    raise AppError(409, "This copy of the portfolio was closed. Review the trades again.",
                                   code="BATCH_EXPIRED")
                current = Decimal(membership.allocated_amount) if membership.allocated_amount is not None else None
                if batch.kind == TradeBatchKind.add_funds:
                    membership.allocated_amount = (current or ZERO) + batch.amount
                    self._contribution(user.id, membership.id, batch, ContributionKind.add)
                else:
                    membership.allocated_amount = max(ZERO, current - batch.amount) if current is not None else None
                    self._contribution(user.id, membership.id, batch, ContributionKind.withdraw)
            self.session.add(UserConfirmation(
                user_id=user.id,
                batch_id=batch.id,
                confirmed_at=now,
                payload_hash=batch.payload_hash,
                step_up_jti=step_up_jti,
                session_id=session_id,
                disclaimer_version=DISCLAIMER_VERSION,
                ip_address=(ip_address or "")[:45] or None,
                user_agent=(user_agent or "")[:500] or None,
            ))
            await self.session.flush()
        except IntegrityError:
            kind = batch.kind
            await self.session.rollback()
            if kind == TradeBatchKind.initial_buy:
                raise ConflictError("You already copy this portfolio in that brokerage account")
            raise ConflictError("You've already responded to this update")
        await self.session.commit()

        gateway = OrderGateway(self.session, direct_sessions)
        batch = await gateway.execute(batch.id)
        await self._retry_waiting(user.id, batch.id, gateway, direct_sessions)
        return await self.receipt(user.id, batch.id)

    async def _retry_waiting(self, user_id: int, current_batch_id: int, gateway: OrderGateway,
                             direct_sessions: dict) -> None:
        """Buys in a user-present account (Robinhood, Fidelity) that were waiting for sale
        proceeds can only go out while the user is here: try them now, with this session."""
        if not direct_sessions:
            return
        batch_ids = (await self.session.execute(
            select(TradeBatchOrder.batch_id).distinct()
            .join(TradeBatch, TradeBatch.id == TradeBatchOrder.batch_id)
            .where(TradeBatch.user_id == user_id, TradeBatch.status == TradeBatchStatus.partial,
                   TradeBatch.id != current_batch_id,
                   TradeBatchOrder.status == BatchOrderStatus.deferred,
                   TradeBatchOrder.brokerage_connection_id.in_(list(direct_sessions)))
        )).scalars().all()
        for batch_id in batch_ids:
            try:
                await gateway.retry_deferred(batch_id)
            except Exception as exc:  # noqa: BLE001 - the new batch already went out; best effort
                await self.session.rollback()
                logger.warning("present_retry_failed", batch_id=batch_id, error=type(exc).__name__)

    async def receipt(self, user_id: int, batch_id: int) -> TradeReceiptResponse:
        batch = (await self.session.execute(
            select(TradeBatch).where(TradeBatch.id == batch_id, TradeBatch.user_id == user_id)
            # The confirm claims the batch with a bulk UPDATE; re-read it rather than a stale copy.
            .execution_options(populate_existing=True)
        )).scalar_one_or_none()
        if batch is None:
            raise NotFoundError("Not found")
        orders = await self._orders(batch.id)
        placed = sum(1 for o in orders if o.status in (BatchOrderStatus.submitted, BatchOrderStatus.filled))
        waiting = sum(1 for o in orders if o.status == BatchOrderStatus.deferred)
        not_placed = len(orders) - placed - waiting
        parts = [f"{placed} of {len(orders)} orders sent to your brokerage."]
        if waiting:
            present = any(
                BrokerageFactory.get(slug).USER_PRESENT
                for slug in (await self.session.execute(
                    select(BrokerageConnection.brokerage_slug).where(BrokerageConnection.id.in_(
                        [o.brokerage_connection_id for o in orders
                         if o.status == BatchOrderStatus.deferred and o.brokerage_connection_id]))
                )).scalars()
            )
            parts.append(
                f"{waiting} waiting for sale proceeds to settle; they go out the next time you approve "
                f"trades in that account (within 3 days)." if present else
                f"{waiting} waiting for sale proceeds to settle; they'll be placed automatically.")
        if not_placed:
            parts.append(f"{not_placed} not placed.")
        return TradeReceiptResponse(
            batch_id=batch.id,
            kind=batch.kind.value,
            status=batch.status.value,
            confirmed_at=batch.confirmed_at,
            orders=[
                ReceiptOrder(
                    ticker=o.ticker, action=o.action, units=o.units, notional=o.notional,
                    est_amount=o.est_amount, status=o.status.value, reason=_reason_text(o.block_reason),
                )
                for o in orders
            ],
            message=" ".join(parts),
        )

    # ── Preview storage and checks ───────────────────────────────────────────

    async def _store_preview(self, user: User, kind: TradeBatchKind, portfolio: Portfolio, legs: list[_Leg],
                             rebalance_event_id: int | None = None, brokerage_connection_id: int | None = None,
                             amount: Decimal | None = None, membership_id: int | None = None,
                             extra_checks: list[PreviewCheck] | None = None) -> TradePreviewResponse:
        batch_orders: list[TradeBatchOrder] = []
        preview_orders: list[PreviewOrder] = []
        dropped: list[dict] = []
        seq = 0
        # Sells before buys across every account.
        for action in ("sell", "buy"):
            for leg in legs:
                for planned in (o for o in leg.plan.orders if o.action == action):
                    seq += 1
                    batch_orders.append(TradeBatchOrder(
                        seq=seq,
                        membership_id=leg.membership_id,
                        brokerage_connection_id=leg.connection.id,
                        ticker=planned.ticker,
                        action=planned.action,
                        units=planned.units,
                        notional=planned.notional,
                        est_price=planned.est_price,
                        est_amount=planned.est_amount,
                        status=BatchOrderStatus.planned,
                        client_order_id=new_client_order_id(),
                    ))
                    preview_orders.append(PreviewOrder(
                        ticker=planned.ticker, action=planned.action, units=planned.units,
                        notional=planned.notional, est_price=planned.est_price,
                        est_amount=planned.est_amount, account_label=_account_label(leg.connection),
                    ))
        for leg in legs:
            dropped += leg.plan.dropped

        aligned = any(c.code == "ALREADY_ALIGNED" for c in extra_checks or [])
        checks = list(extra_checks or []) + await self._checks(user, legs, batch_orders, dropped, aligned)
        blocked = any(not c.ok and c.blocking for c in checks)

        token = None
        if batch_orders and not blocked:
            token = Security.new_opaque_token()
            batch = TradeBatch(
                user_id=user.id,
                kind=kind,
                status=TradeBatchStatus.previewed,
                portfolio_id=portfolio.id,
                rebalance_event_id=rebalance_event_id,
                brokerage_connection_id=brokerage_connection_id,
                membership_id=membership_id,
                amount=amount,
                token_hash=Security.hash_opaque_token(token),
                payload_hash=payload_hash(batch_orders),
                expires_at=_now() + timedelta(seconds=PREVIEW_SECONDS),
            )
            self.session.add(batch)
            await self.session.flush()
            for order in batch_orders:
                order.batch_id = batch.id
                self.session.add(order)
            await self.session.commit()

        total_buy = sum((o.est_amount for o in batch_orders if o.action == "buy"), ZERO)
        total_sell = sum((o.est_amount for o in batch_orders if o.action == "sell"), ZERO)
        return TradePreviewResponse(
            kind=kind.value,
            portfolio_id=portfolio.id,
            portfolio_name=portfolio.name,
            batch_token=token,
            expires_in=PREVIEW_SECONDS if token else 0,
            orders=preview_orders,
            checks=checks,
            dropped=dropped,
            total_buy=total_buy,
            total_sell=total_sell,
            disclaimer=disclaimer_for(len(batch_orders)),
            acknowledgement=ACKNOWLEDGEMENT_TEXT,
            disclaimer_version=DISCLAIMER_VERSION,
            needs_device_key=any(BrokerageFactory.get(leg.connection.brokerage_slug).USER_PRESENT for leg in legs),
        )

    async def _checks(self, user: User, legs: list[_Leg], orders: list[TradeBatchOrder],
                      dropped: list[dict], aligned: bool = False) -> list[PreviewCheck]:
        """The same rules OrderGateway enforces at placement, shown up front."""
        checks: list[PreviewCheck] = []
        if not orders:
            if not aligned:
                checks.append(PreviewCheck(ok=False, code="NOTHING_TO_TRADE",
                                           text="Nothing to buy or sell right now. If you just approved orders "
                                                "for this copy, they may still be going through: see Activity."))
            return checks

        if any(leg.connection.can_trade is False for leg in legs if leg.plan.orders):
            checks.append(PreviewCheck(ok=False, code="READ_ONLY_ACCOUNT", text=REASON_TEXT["read_only_account"]))

        if not user.sim_trading_enabled and any(
            BrokerageFactory.get(leg.connection.brokerage_slug).IS_SIMULATED for leg in legs if leg.plan.orders
        ):
            checks.append(PreviewCheck(ok=False, code="SIM_TRADING_OFF", text=REASON_TEXT["sim_trading_off"]))

        live_accounts = [leg for leg in legs if BrokerageFactory.get(leg.connection.brokerage_slug).IS_LIVE]
        if live_accounts and not user.live_trading_enabled:
            checks.append(PreviewCheck(ok=False, code="LIVE_TRADING_OFF", text=REASON_TEXT["live_trading_off"]))

        for leg in legs:
            adapter = BrokerageFactory.get(leg.connection.brokerage_slug)
            creds = await build_creds(self.session, leg.connection)
            label = _account_label(leg.connection)
            buys = sum((o.est_amount for o in leg.plan.buys), ZERO)
            sells = sum((o.est_amount for o in leg.plan.sells), ZERO)
            if adapter.USER_PRESENT:
                # No session until the user approves: holdings and cash are checked then.
                checks.append(PreviewCheck(ok=True, blocking=False, code="CHECKED_AT_APPROVAL",
                                           text=f"{label}'s shares and cash are checked when you approve"))
                continue
            if leg.plan.sells:
                positions = await adapter.get_positions(creds)
                held = {p["ticker"].upper(): Decimal(str(p["quantity"])) for p in positions}
                short = [o.ticker for o in leg.plan.sells if o.units > held.get(o.ticker.upper(), ZERO)]
                checks.append(PreviewCheck(
                    ok=not short, code="SHARES_HELD",
                    text=f"{label} holds the shares to sell" if not short
                    else f"{label} doesn't hold enough {', '.join(short)} (short selling isn't allowed)",
                ))
            if buys > 0:
                power = await adapter.get_buying_power(creds)
                reserved = await self._reserved_cash(leg.connection.id)
                if power is not None and reserved > 0:
                    # Cash already promised to confirmed orders waiting in this account.
                    power = max(ZERO, power - reserved)
                if power is None:
                    checks.append(PreviewCheck(ok=True, blocking=False, code="CASH_UNKNOWN",
                                               text=f"{label} didn't report its cash; the broker checks it"))
                elif buys <= power:
                    checks.append(PreviewCheck(ok=True, code="CASH",
                                               text=f"Enough cash in {label} ({_money(power)} available)"))
                elif buys <= power + sells:
                    checks.append(PreviewCheck(
                        ok=False, blocking=False, code="CASH_AFTER_SALES",
                        text=f"Some buys in {label} wait for sale proceeds to settle (usually 1 business day)",
                    ))
                else:
                    checks.append(PreviewCheck(ok=False, code="CASH",
                                               text=f"Not enough cash in {label} ({_money(power)} available)"))
        if dropped:
            names = ", ".join(sorted({d["ticker"] for d in dropped}))
            checks.append(PreviewCheck(ok=False, blocking=False, code="DROPPED",
                                       text=f"Left out: {names} (see details)"))
        return checks

    # ── Lookups ──────────────────────────────────────────────────────────────

    async def _prices(self, adapter, creds, tickers: list[str]) -> dict[str, Decimal]:
        tickers = [t.upper() for t in tickers]
        prices = {k.upper(): v for k, v in (await adapter.get_quotes(creds, tickers)).items()}
        missing = [t for t in tickers if t not in prices]
        if missing and not adapter.USER_PRESENT:
            # Fall back to the price the broker reports on positions it holds.
            for p in await adapter.get_positions(creds):
                t = p["ticker"].upper()
                if t in missing and p.get("price"):
                    prices[t] = Decimal(str(p["price"]))
        return prices

    def _contribution(self, user_id: int, membership_id: int, batch: TradeBatch, kind: ContributionKind) -> None:
        if batch.amount is not None:
            self.session.add(PortfolioContribution(membership_id=membership_id, user_id=user_id, kind=kind,
                                                   amount=batch.amount, batch_id=batch.id))

    async def _live_weights(self, portfolio_id: int, required: bool = True) -> dict[str, Decimal]:
        from app.controllers.PortfolioDbContext import PortfolioDbContext
        holdings = await PortfolioDbContext(self.session).find_holdings(portfolio_id)
        weights = OrderPlanning.weights_from_pcts({h.ticker: h.target_pct for h in holdings})
        if required and not weights:
            raise BadRequestError("This portfolio has no holdings yet")
        return weights

    async def _copy(self, user_id: int, portfolio_id: int,
                    connection_id: int | None) -> tuple[UserPortfolio, BrokerageConnection]:
        """The user's copy of the portfolio in one brokerage account."""
        memberships = await self._memberships(user_id, portfolio_id)
        if connection_id is not None:
            memberships = [m for m in memberships if m.brokerage_connection_id == connection_id]
        if not memberships:
            raise NotFoundError("You don't copy this portfolio" + (" in that account" if connection_id else ""))
        if len(memberships) > 1:
            raise BadRequestError("Choose which brokerage account's copy to change")
        connection = await self._usable_connection(user_id, memberships[0].brokerage_connection_id)
        if connection is None:
            raise NotFoundError(REASON_TEXT["connection_unavailable"])
        return memberships[0], connection

    async def _reserved_cash(self, connection_id: int) -> Decimal:
        """Buys confirmed for this account but not placed yet (waiting on settlement)."""
        return Decimal((await self.session.execute(
            select(func.coalesce(func.sum(TradeBatchOrder.est_amount), 0))
            .join(TradeBatch, TradeBatch.id == TradeBatchOrder.batch_id)
            .where(TradeBatchOrder.brokerage_connection_id == connection_id, TradeBatchOrder.action == "buy",
                   TradeBatchOrder.status.in_((BatchOrderStatus.planned, BatchOrderStatus.deferred)),
                   TradeBatch.status.in_((TradeBatchStatus.confirmed, TradeBatchStatus.executing,
                                          TradeBatchStatus.partial)))
        )).scalar_one() or 0)

    async def _positions(self, membership_id: int) -> dict[str, Decimal]:
        """What this copy holds and isn't already selling (see open_sell_units)."""
        from app.services.OrderGateway import open_sell_units
        rows = (await self.session.execute(
            select(MembershipPosition).where(MembershipPosition.membership_id == membership_id)
        )).scalars()
        selling = await open_sell_units(self.session, membership_id)
        held = {r.ticker.upper(): Decimal(r.units) - selling.get(r.ticker.upper(), ZERO)
                for r in rows if r.units}
        return {t: u for t, u in held.items() if u > 0}

    async def _memberships(self, user_id: int, portfolio_id: int) -> list[UserPortfolio]:
        return list((await self.session.execute(
            select(UserPortfolio).where(
                UserPortfolio.user_id == user_id, UserPortfolio.portfolio_id == portfolio_id,
                UserPortfolio.left_at.is_(None),
            )
        )).scalars().all())

    async def _usable_connection(self, user_id: int, connection_id: int | None) -> BrokerageConnection | None:
        if connection_id is None:
            return None
        return (await self.session.execute(
            select(BrokerageConnection).where(
                BrokerageConnection.id == connection_id,
                BrokerageConnection.user_id == user_id,
                BrokerageConnection.is_active.is_(True),
                BrokerageConnection.revoked_at.is_(None),
            )
        )).scalar_one_or_none()

    async def _owned_connection(self, user_id: int, connection_id: int) -> BrokerageConnection:
        connection = await self._usable_connection(user_id, connection_id)
        if connection is None:
            raise NotFoundError("Brokerage account not found")
        return connection

    async def _portfolio(self, portfolio_id: int) -> Portfolio:
        portfolio = (await self.session.execute(
            select(Portfolio).where(Portfolio.id == portfolio_id)
        )).scalar_one_or_none()
        if portfolio is None:
            raise NotFoundError("Portfolio not found")
        return portfolio

    async def _active_portfolio(self, portfolio_id: int) -> Portfolio:
        portfolio = await self._portfolio(portfolio_id)
        if not portfolio.is_active:
            raise NotFoundError("Portfolio not found")
        return portfolio

    async def _create_membership(self, user_id: int, batch: TradeBatch) -> UserPortfolio:
        existing = (await self.session.execute(
            select(UserPortfolio).where(
                UserPortfolio.user_id == user_id, UserPortfolio.portfolio_id == batch.portfolio_id,
                UserPortfolio.brokerage_connection_id == batch.brokerage_connection_id,
                UserPortfolio.left_at.is_(None),
            )
        )).scalar_one_or_none()
        if existing is not None:
            raise IntegrityError("duplicate membership", None, None)
        membership = UserPortfolio(
            user_id=user_id, portfolio_id=batch.portfolio_id,
            brokerage_connection_id=batch.brokerage_connection_id,
        )
        self.session.add(membership)
        await self.session.flush()
        return membership

    async def _orders(self, batch_id: int) -> list[TradeBatchOrder]:
        return list((await self.session.execute(
            select(TradeBatchOrder).where(TradeBatchOrder.batch_id == batch_id).order_by(TradeBatchOrder.seq)
        )).scalars().all())
