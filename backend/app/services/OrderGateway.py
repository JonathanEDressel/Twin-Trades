"""The one place orders are sent to a brokerage.

Nothing else in the app may call an adapter's ``place_order`` (a test enforces
this). The gateway only acts on a batch that

* the user confirmed (a UserConfirmation row exists for it), and
* still matches what the user saw (payload hash),

and it places exactly the previewed orders, never recomputed ones. Every
order is re-checked at the moment of placing (live-trading switch, per-order
and daily limits, shares owned, buying power), written as ``submitting``
before the broker call, and recorded in the hash-chained audit log.
"""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.brokerages.Credentials import build_creds
from app.brokerages.Factory import BrokerageFactory
from app.helper.Logger import logger
from app.models.BrokerageModel import BrokerageConnection
from app.models.OrderModel import (
    BatchOrderStatus, MembershipPosition, TradeBatch, TradeBatchKind, TradeBatchOrder, TradeBatchStatus,
    UserConfirmation,
)
from app.models.PortfolioModel import UserPortfolio
from app.models.TradeModel import Trade, TradeAction, TradeStatus
from app.models.UserModel import User
from app.services import AuditChain

ZERO = Decimal("0")
# A buy that can't be paid for yet, in a batch that also sells on the same
# account, waits for the sale proceeds instead of failing. Retried by the
# ReconcileOrders job until this long after the confirmation.
DEFERRED_BUY_WINDOW = timedelta(days=3)
_PLACED = {BatchOrderStatus.submitted, BatchOrderStatus.filled}
_FILLED_WORDS = {"filled", "executed", "complete", "completed"}
_DEAD_WORDS = {"cancelled", "canceled", "rejected", "failed", "expired"}


class OrderBlocked(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def payload_hash(orders: list) -> str:
    """Canonical hash of what the user is shown and confirms."""
    import hashlib
    import json

    def text(value):
        return None if value is None else str(Decimal(value).normalize())

    canonical = [
        [o.seq, o.brokerage_connection_id, o.ticker, o.action, text(o.units), text(o.notional), text(o.est_amount)]
        for o in sorted(orders, key=lambda o: o.seq)
    ]
    return hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class _Account:
    """Per-connection state while a batch runs."""

    def __init__(self, connection, adapter, creds):
        self.connection = connection
        self.adapter = adapter
        self.creds = creds
        self.buying_power: Decimal | None = None
        self.broker_units: dict[str, Decimal] | None = None
        self.has_sells = False


async def cancel_open_orders(session: AsyncSession, user_id: int, portfolio_id: int | None = None,
                             reason: str = "left_portfolio", membership_id: int | None = None) -> None:
    """Stop what is still waiting for this user (in one portfolio, or everywhere): previewed
    batches are cancelled and buys deferred for sale proceeds won't be retried. Used when
    a user leaves or is removed from a portfolio, and when an account is deleted. Doesn't
    commit."""
    batches = select(TradeBatch.id).where(TradeBatch.user_id == user_id)
    if portfolio_id is not None:
        batches = batches.where(TradeBatch.portfolio_id == portfolio_id)
    previewed = (await session.execute(batches.where(TradeBatch.status == TradeBatchStatus.previewed))).scalars().all()
    if previewed:
        await session.execute(
            update(TradeBatch).where(TradeBatch.id.in_(previewed))
            .values(status=TradeBatchStatus.cancelled).execution_options(synchronize_session=False)
        )
    # Deferred buys: every one in the portfolio, or only one copy's when a copy is closing
    # (the user's other accounts keep theirs).
    deferred = [TradeBatchOrder.batch_id.in_(batches), TradeBatchOrder.status == BatchOrderStatus.deferred]
    if membership_id is not None:
        deferred.append(TradeBatchOrder.membership_id == membership_id)
    waiting = (await session.execute(
        select(TradeBatchOrder.batch_id).distinct().where(*deferred)
    )).scalars().all()
    if waiting:
        await session.execute(
            update(TradeBatchOrder)
            .where(TradeBatchOrder.batch_id.in_(waiting), *deferred[1:])
            .values(status=BatchOrderStatus.cancelled, block_reason=reason)
            .execution_options(synchronize_session=False)
        )
        # Give those batches their final status, so the retry job stops looking at them.
        gateway = OrderGateway(session)
        for batch_id in waiting:
            batch = await session.get(TradeBatch, batch_id, populate_existing=True)
            if batch is not None and batch.status == TradeBatchStatus.partial:
                await gateway._finish(batch)
    if portfolio_id is None:
        # The account is closing: its copies end too (no more update notices, and they
        # no longer count toward a portfolio's followers or money invested).
        await session.execute(
            update(UserPortfolio)
            .where(UserPortfolio.user_id == user_id, UserPortfolio.left_at.is_(None))
            .values(left_at=_now())
            .execution_options(synchronize_session=False)
        )


async def open_sell_units(session: AsyncSession, membership_id: int | None,
                          exclude_batch_id: int | None = None) -> dict[str, Decimal]:
    """Units of this copy already on their way out: sells sent to the broker but not
    filled yet, and confirmed sells not sent yet. The position book only drops when a
    fill is recorded, so without this the same shares could be sold twice (a direct
    broker's fill is only seen the next time the user is present)."""
    if membership_id is None:
        return {}
    rows = (await session.execute(
        select(TradeBatchOrder.ticker, func.coalesce(func.sum(TradeBatchOrder.units), 0))
        .join(TradeBatch, TradeBatch.id == TradeBatchOrder.batch_id)
        .where(
            TradeBatchOrder.membership_id == membership_id,
            TradeBatchOrder.action == "sell",
            TradeBatch.id != (exclude_batch_id or -1),
            (TradeBatchOrder.status.in_((BatchOrderStatus.submitting, BatchOrderStatus.submitted)))
            | (TradeBatchOrder.status.in_((BatchOrderStatus.planned, BatchOrderStatus.deferred))
               & TradeBatch.status.in_((TradeBatchStatus.confirmed, TradeBatchStatus.executing,
                                        TradeBatchStatus.partial))),
        )
        .group_by(TradeBatchOrder.ticker)
    )).all()
    return {t.upper(): Decimal(u or 0) for t, u in rows if u}


class OrderGateway:

    def __init__(self, session: AsyncSession, direct_sessions: dict | None = None):
        self.session = session
        # Signed-in sessions for user-present accounts (Fidelity), opened by
        # TradeBatchService.confirm while the user approves. Absent otherwise.
        self.direct_sessions = direct_sessions or {}
        self._unavailable: dict[int, str] = {}

    # ── Entry points ─────────────────────────────────────────────────────────

    async def execute(self, batch_id: int) -> TradeBatch:
        """Place a freshly confirmed batch. Runs at most once per batch."""
        claimed = await self.session.execute(
            update(TradeBatch)
            .where(TradeBatch.id == batch_id, TradeBatch.status == TradeBatchStatus.confirmed)
            .values(status=TradeBatchStatus.executing)
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        batch = await self._load_batch(batch_id)
        if claimed.rowcount != 1:
            return batch
        orders = [o for o in await self._orders(batch_id) if o.status == BatchOrderStatus.planned]
        return await self._run(batch, orders)

    async def retry_deferred(self, batch_id: int) -> TradeBatch:
        """Try deferred buys again (sale proceeds may have settled)."""
        batch = await self._load_batch(batch_id)
        if batch.status != TradeBatchStatus.partial:
            return batch
        orders = [o for o in await self._orders(batch_id) if o.status == BatchOrderStatus.deferred]
        if not orders:
            return batch
        if _aware(batch.execute_until) is None or _aware(batch.execute_until) < _now():
            for order in orders:
                order.status = BatchOrderStatus.failed
                order.block_reason = "deferred_window_ended"
                await self._audit(batch, order, "failed", detail="deferred_window_ended")
            await self._finish(batch)
            await self.session.commit()
            return batch
        return await self._run(batch, orders, retry=True)

    # ── Core ─────────────────────────────────────────────────────────────────

    async def _run(self, batch: TradeBatch, orders: list[TradeBatchOrder], retry: bool = False) -> TradeBatch:
        confirmation = await self._confirmation(batch)
        all_orders = await self._orders(batch.id)
        if confirmation is None or confirmation.payload_hash != batch.payload_hash \
                or payload_hash(all_orders) != batch.payload_hash:
            # Should be impossible: confirm() writes both together. Refuse loudly.
            logger.error("order_gateway_refused_unconfirmed_batch", batch_id=batch.id)
            for order in orders:
                order.status = BatchOrderStatus.blocked
                order.block_reason = "no_confirmation"
            batch.status = TradeBatchStatus.failed
            await self.session.commit()
            return batch

        user = (await self.session.execute(select(User).where(User.id == batch.user_id))).scalar_one()
        accounts: dict[int, _Account] = {}

        for order in sorted(orders, key=lambda o: o.seq):
            account = await self._account(accounts, batch, order)
            if account is None:
                reason = self._unavailable.get(order.brokerage_connection_id, "connection_unavailable")
                if retry and reason == "user_present_required":
                    continue   # stays deferred: retried the next time the user approves in this account
                await self._block(batch, order, confirmation, reason)
                continue
            try:
                try:
                    await self._check(user, batch, order, account)
                except OrderBlocked:
                    raise
                except Exception as exc:  # broker unreachable while checking: don't guess
                    raise OrderBlocked(f"check_failed:{type(exc).__name__}")
            except OrderBlocked as blocked:
                if blocked.reason == "awaiting_settlement":
                    if order.status != BatchOrderStatus.deferred:   # audit once, not on every retry
                        order.status = BatchOrderStatus.deferred
                        order.block_reason = blocked.reason
                        await self._audit(batch, order, "deferred", confirmation, detail=blocked.reason)
                    await self.session.commit()
                else:
                    await self._block(batch, order, confirmation, blocked.reason)
                continue
            if await self._place(batch, order, account, confirmation):
                if order.action == "buy" and account.buying_power is not None:
                    account.buying_power -= order.est_amount

        await self._reconcile_present(accounts)
        await self._finish(batch)
        await self.session.commit()
        return batch

    async def _check(self, user: User, batch: TradeBatch, order: TradeBatchOrder,
                     account: _Account) -> None:
        """Placement-time checks. Raise OrderBlocked(reason) to refuse."""
        if account.connection.can_trade is False:
            raise OrderBlocked("read_only_account")
        if not user.is_active or user.deleted_at is not None:
            raise OrderBlocked("account_closed")
        if order.action == "buy" and order.membership_id:
            membership = await self.session.get(UserPortfolio, order.membership_id)
            if membership is not None and membership.left_at is not None:
                raise OrderBlocked("left_portfolio")
        if account.adapter.IS_SIMULATED and not user.sim_trading_enabled:
            raise OrderBlocked("sim_trading_off")
        if account.adapter.IS_LIVE and not user.live_trading_enabled:
            raise OrderBlocked("live_trading_off")

        if order.action == "sell":
            held = await self._membership_units(order.membership_id, order.ticker)
            held -= (await open_sell_units(self.session, order.membership_id, exclude_batch_id=batch.id)).get(
                order.ticker.upper(), ZERO)
            if order.units is None or order.units > held:
                raise OrderBlocked("not_enough_shares_in_copy")
            if account.broker_units is None:
                positions = await account.adapter.get_positions(account.creds)
                account.broker_units = {p["ticker"].upper(): Decimal(str(p["quantity"])) for p in positions}
            if order.units > account.broker_units.get(order.ticker.upper(), ZERO):
                raise OrderBlocked("not_enough_shares_at_broker")   # never short
            return

        if account.buying_power is None:
            account.buying_power = await account.adapter.get_buying_power(account.creds)
        if account.buying_power is not None and order.est_amount > account.buying_power:
            if account.has_sells:
                raise OrderBlocked("awaiting_settlement")
            raise OrderBlocked("not_enough_cash")

    async def _place(self, batch: TradeBatch, order: TradeBatchOrder, account: _Account,
                     confirmation: UserConfirmation) -> bool:
        # 1. Record the attempt before talking to the broker, so a crash can
        #    never leave an order at the broker with no trace here.
        trade = Trade(
            user_id=batch.user_id,
            rebalance_event_id=batch.rebalance_event_id,
            brokerage_connection_id=order.brokerage_connection_id,
            ticker=order.ticker,
            action=TradeAction(order.action),
            quantity=order.notional if order.notional is not None else order.units,
            status=TradeStatus.submitting,
            client_order_id=order.client_order_id,
            batch_id=batch.id,
        )
        self.session.add(trade)
        await self.session.flush()
        order.trade_id = trade.id
        order.status = BatchOrderStatus.submitting
        await self.session.commit()

        # 2. Send exactly the confirmed order.
        try:
            if order.notional is not None:
                result = await account.adapter.place_order(
                    account.creds, order.ticker, order.action, notional=Decimal(order.notional)
                )
            else:
                result = await account.adapter.place_order(
                    account.creds, order.ticker, order.action, quantity=Decimal(order.units)
                )
        except Exception as exc:
            trade.status = TradeStatus.failed
            trade.error_message = type(exc).__name__
            order.status = BatchOrderStatus.failed
            order.block_reason = "broker_error"
            await self._audit(batch, order, "failed", confirmation, detail=f"broker_error:{type(exc).__name__}")
            await self.session.commit()
            logger.warning("order_failed", batch_id=batch.id, order_id=order.id, error=type(exc).__name__)
            return False

        # 3. Record what the broker said. "filled" only when the broker says so.
        trade.broker_order_id = result.get("broker_order_id") or None
        status_word = str(result.get("status") or "").lower()
        if status_word in _FILLED_WORDS:
            await self._apply_fill(trade, order, result.get("filled_units"), result.get("filled_price"))
        else:
            trade.status = TradeStatus.submitted
            order.status = BatchOrderStatus.submitted
        trade.executed_at = _now()
        if order.action == "sell":
            account.has_sells = True
        await self._audit(batch, order, "placed", confirmation, broker_order_id=trade.broker_order_id)
        await self.session.commit()
        return True

    async def _apply_fill(self, trade: Trade, order: TradeBatchOrder, filled_units, filled_price) -> None:
        price = Decimal(str(filled_price)) if filled_price else (Decimal(order.est_price) if order.est_price else None)
        units = Decimal(str(filled_units)) if filled_units else None
        if units is None:
            if order.units is not None:
                units = Decimal(order.units)
            elif order.notional is not None and price:
                units = (Decimal(order.notional) / price).quantize(Decimal("0.000001"))
        trade.status = TradeStatus.filled
        trade.price = price
        trade.filled_units = units
        order.status = BatchOrderStatus.filled
        if order.membership_id and units:
            await self._adjust_position(order.membership_id, order.ticker, order.action, units,
                                        (units * price) if price else ZERO)

    async def _adjust_position(self, membership_id: int, ticker: str, action: str, units: Decimal, amount: Decimal):
        position = (await self.session.execute(
            select(MembershipPosition)
            .where(MembershipPosition.membership_id == membership_id, MembershipPosition.ticker == ticker)
            .with_for_update()
        )).scalar_one_or_none()
        if position is None:
            position = MembershipPosition(membership_id=membership_id, ticker=ticker, units=ZERO, cost_basis=ZERO)
            self.session.add(position)
        held = Decimal(position.units or 0)
        if action == "buy":
            position.units = held + units
            position.cost_basis = Decimal(position.cost_basis or 0) + amount.quantize(Decimal("0.01"))
        else:
            remaining = max(held - units, ZERO)
            if held > 0:
                position.cost_basis = (Decimal(position.cost_basis or 0) * remaining / held).quantize(Decimal("0.01"))
            position.units = remaining
        await self.session.flush()

    async def _finish(self, batch: TradeBatch) -> None:
        """Set the batch's status from its orders. Safe to run again as fills come in."""
        orders = await self._orders(batch.id)
        before = batch.status
        placed = [o for o in orders if o.status in _PLACED]
        waiting = [o for o in orders if o.status in (BatchOrderStatus.deferred, BatchOrderStatus.planned)]
        if orders and len(placed) == len(orders):
            batch.status = TradeBatchStatus.completed
            batch.completed_at = batch.completed_at or _now()
        elif waiting or placed:
            batch.status = TradeBatchStatus.partial
        else:
            batch.status = TradeBatchStatus.failed
        if batch.status == TradeBatchStatus.failed and before != TradeBatchStatus.failed:
            await self._undo_amounts(batch, orders)
        # Selling a whole copy ends the membership once every sale has filled (not just
        # been accepted: a sale the broker later cancels leaves shares in the copy).
        if batch.kind == TradeBatchKind.full_sell and orders and all(o.status == BatchOrderStatus.filled for o in orders):
            membership_ids = {o.membership_id for o in orders if o.membership_id}
            if membership_ids:
                await self.session.execute(
                    update(UserPortfolio)
                    .where(UserPortfolio.id.in_(membership_ids), UserPortfolio.left_at.is_(None))
                    .values(left_at=_now())
                    .execution_options(synchronize_session=False)
                )

    async def _undo_amounts(self, batch: TradeBatch, orders: list[TradeBatchOrder]) -> None:
        """Nothing in the batch went through: take back the money recorded at confirmation.
        A start that bought nothing closes the copy, so it isn't shown as money put in
        and the user can start again in that account."""
        if batch.amount is None:
            return
        membership_id = batch.membership_id or next((o.membership_id for o in orders if o.membership_id), None)
        membership = await self.session.get(UserPortfolio, membership_id) if membership_id else None
        if membership is None:
            return
        amount = Decimal(batch.amount)
        current = Decimal(membership.allocated_amount) if membership.allocated_amount is not None else None
        if batch.kind == TradeBatchKind.initial_buy:
            holds = (await self.session.execute(
                select(func.coalesce(func.sum(MembershipPosition.units), 0))
                .where(MembershipPosition.membership_id == membership.id)
            )).scalar_one()
            if not holds and membership.left_at is None:
                membership.left_at = _now()
            membership.allocated_amount = ZERO
        elif batch.kind == TradeBatchKind.add_funds and current is not None:
            membership.allocated_amount = max(ZERO, current - amount)
        elif batch.kind == TradeBatchKind.withdraw and current is not None:
            membership.allocated_amount = current + amount

    # ── Reconciliation (called by the ReconcileOrders job) ─────────────────

    async def _reconcile_present(self, accounts: dict) -> None:
        """While a user-present session is open, bring that account's submitted trades
        up to date: there's no other chance to ask (no session is kept)."""
        for conn_id, account in accounts.items():
            if account is None or not account.adapter.USER_PRESENT:
                continue
            # Ids, not rows: a rollback after one failure expires every loaded row.
            trade_ids = (await self.session.execute(
                select(Trade.id).where(Trade.brokerage_connection_id == conn_id, Trade.status == TradeStatus.submitted,
                                       Trade.broker_order_id.is_not(None)).limit(200)
            )).scalars().all()
            for trade_id in trade_ids:
                try:
                    trade = await self.session.get(Trade, trade_id, populate_existing=True)
                    if trade is not None and trade.status == TradeStatus.submitted:
                        await self.reconcile_trade(trade)
                except Exception as exc:  # noqa: BLE001 - best effort
                    await self.session.rollback()
                    logger.warning("present_reconcile_failed", trade_id=trade_id, error=type(exc).__name__)

    async def reconcile_trade(self, trade: Trade) -> None:
        """Bring one submitted trade up to date with the broker."""
        order = (await self.session.execute(
            select(TradeBatchOrder).where(TradeBatchOrder.trade_id == trade.id)
        )).scalar_one_or_none()
        connection = (await self.session.execute(
            select(BrokerageConnection).where(BrokerageConnection.id == trade.brokerage_connection_id)
        )).scalar_one_or_none()
        if connection is None or not trade.broker_order_id:
            return
        adapter = BrokerageFactory.get(connection.brokerage_slug)
        creds = await build_creds(self.session, connection, direct=self.direct_sessions.get(connection.id))
        info = await adapter.get_order(creds, trade.broker_order_id)
        if not info:
            return
        word = str(info.get("status") or "").lower()
        if word in _FILLED_WORDS | _DEAD_WORDS:
            # Claim the change so a fill is never recorded twice.
            claimed = await self.session.execute(
                update(Trade)
                .where(Trade.id == trade.id, Trade.status == TradeStatus.submitted)
                .values(status=TradeStatus.filled if word in _FILLED_WORDS else TradeStatus.failed)
                .execution_options(synchronize_session=False)
            )
            if claimed.rowcount != 1:
                await self.session.rollback()
                return
        if word in _FILLED_WORDS:
            if order is not None:
                await self._apply_fill(trade, order, info.get("filled_units"), info.get("filled_price"))
            else:
                trade.status = TradeStatus.filled
                trade.price = info.get("filled_price")
                trade.filled_units = info.get("filled_units")
        elif word in _DEAD_WORDS:
            trade.status = TradeStatus.cancelled if word.startswith("cancel") else TradeStatus.failed
            trade.error_message = f"broker_{word}"
            # A day order can fill in part before it's cancelled or expires: those shares exist.
            part = Decimal(str(info.get("filled_units") or 0))
            if part > 0:
                price = Decimal(str(info["filled_price"])) if info.get("filled_price") else (
                    Decimal(order.est_price) if order is not None and order.est_price else None)
                trade.filled_units = part
                trade.price = price
                if order is not None and order.membership_id:
                    await self._adjust_position(order.membership_id, order.ticker, order.action, part,
                                                (part * price) if price else ZERO)
            if order is not None:
                order.status = BatchOrderStatus.failed
                order.block_reason = f"broker_{word}"
        else:
            return
        if order is not None:
            batch = await self._load_batch(order.batch_id)
            await self._audit(batch, order, "reconciled", detail=word, broker_order_id=trade.broker_order_id)
            if batch.status in (TradeBatchStatus.completed, TradeBatchStatus.partial, TradeBatchStatus.failed):
                await self._finish(batch)
        await self.session.commit()

    # ── Helpers ──────────────────────────────────────────────────────────────

    async def _block(self, batch, order, confirmation, reason: str) -> None:
        order.status = BatchOrderStatus.blocked
        order.block_reason = reason
        await self._audit(batch, order, "blocked", confirmation, detail=reason)
        await self.session.commit()

    async def _audit(self, batch, order, event: str, confirmation=None, detail=None, broker_order_id=None):
        if confirmation is None:
            confirmation = await self._confirmation(batch)
        amount = order.notional if order.notional is not None else order.units
        await AuditChain.append(
            self.session,
            user_id=batch.user_id,
            batch_id=batch.id,
            batch_order_id=order.id,
            brokerage_connection_id=order.brokerage_connection_id,
            confirmed_at=_aware(confirmation.confirmed_at) if confirmation else None,
            event=event,
            ticker=order.ticker,
            action=order.action,
            amount=None if amount is None else str(Decimal(amount).normalize()),
            broker_order_id=broker_order_id,
            detail=detail,
        )

    async def _account(self, accounts: dict, batch: TradeBatch, order: TradeBatchOrder) -> _Account | None:
        conn_id = order.brokerage_connection_id
        if conn_id in accounts:
            return accounts[conn_id]
        connection = (await self.session.execute(
            select(BrokerageConnection).where(
                BrokerageConnection.id == conn_id,
                BrokerageConnection.user_id == batch.user_id,
                BrokerageConnection.is_active.is_(True),
                BrokerageConnection.revoked_at.is_(None),
            )
        )).scalar_one_or_none()
        if connection is None:
            accounts[conn_id] = None
            return None
        adapter = BrokerageFactory.get(connection.brokerage_slug)
        direct = self.direct_sessions.get(conn_id)
        if adapter.USER_PRESENT and direct is None:
            # No stored session by design: these orders go out only while the user approves.
            self._unavailable[conn_id] = "user_present_required"
            accounts[conn_id] = None
            return None
        account = _Account(connection, adapter, await build_creds(self.session, connection, direct=direct))
        # Sells from earlier in this batch (or an earlier run of it) fund later buys.
        account.has_sells = any(
            o.action == "sell" and o.brokerage_connection_id == conn_id and o.status in _PLACED
            for o in await self._orders(batch.id)
        )
        accounts[conn_id] = account
        return account

    async def _membership_units(self, membership_id: int | None, ticker: str) -> Decimal:
        if membership_id is None:
            return ZERO
        units = (await self.session.execute(
            select(MembershipPosition.units).where(
                MembershipPosition.membership_id == membership_id, MembershipPosition.ticker == ticker,
            )
        )).scalar_one_or_none()
        return Decimal(units or 0)

    async def _confirmation(self, batch: TradeBatch) -> UserConfirmation | None:
        return (await self.session.execute(
            select(UserConfirmation).where(
                UserConfirmation.batch_id == batch.id, UserConfirmation.user_id == batch.user_id,
            )
        )).scalar_one_or_none()

    async def _load_batch(self, batch_id: int) -> TradeBatch:
        return (await self.session.execute(select(TradeBatch).where(TradeBatch.id == batch_id))).scalar_one()

    async def _orders(self, batch_id: int) -> list[TradeBatchOrder]:
        return list((await self.session.execute(
            select(TradeBatchOrder).where(TradeBatchOrder.batch_id == batch_id).order_by(TradeBatchOrder.seq)
        )).scalars().all())


def new_client_order_id() -> str:
    return str(uuid.uuid4())
