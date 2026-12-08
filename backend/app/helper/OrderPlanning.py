"""Turning target weights into orders. Pure functions, Decimal throughout.

Follows the approach of plan_initial / plan_rebalance / allocate_buys in the
TwinTrades desktop app's CongressAllocation.py:

* only what this copy of the portfolio holds is ever sold;
* sells come first (positions no longer in the portfolio, and positions over
  target by more than the threshold), then buys with the proceeds;
* orders under the minimum are dropped and their money spread over the rest.

Weights are fractions that add up to 1 (e.g. Decimal("0.25") for 25%).
"""
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal

MIN_ORDER_DOLLARS = Decimal("1.00")
REBALANCE_THRESHOLD_PCT = Decimal("5")       # % of the copy's value
UNIT_STEP_FRACTIONAL = Decimal("0.000001")
CENT = Decimal("0.01")
ZERO = Decimal("0")


@dataclass
class PlannedOrder:
    ticker: str
    action: str                      # "buy" | "sell"
    est_price: Decimal
    est_amount: Decimal              # dollars, rounded to cents
    units: Decimal | None = None     # sells, and whole-share buys
    notional: Decimal | None = None  # fractional buys (dollars)


@dataclass
class Plan:
    orders: list[PlannedOrder] = field(default_factory=list)
    dropped: list[dict] = field(default_factory=list)   # {"ticker", "reason"}
    plan_value: Decimal = ZERO

    @property
    def sells(self) -> list[PlannedOrder]:
        return [o for o in self.orders if o.action == "sell"]

    @property
    def buys(self) -> list[PlannedOrder]:
        return [o for o in self.orders if o.action == "buy"]


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_DOWN)


def _floor_units(value: Decimal, fractional: bool) -> Decimal:
    step = UNIT_STEP_FRACTIONAL if fractional else Decimal("1")
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step


def weights_from_pcts(pcts: dict[str, Decimal]) -> dict[str, Decimal]:
    """Target percentages (summing to 100) as fractions; zero or negative entries dropped."""
    positive = {t.upper(): Decimal(str(p)) for t, p in pcts.items() if Decimal(str(p)) > 0}
    total = sum(positive.values(), ZERO)
    if total <= 0:
        return {}
    return {t: p / total for t, p in positive.items()}


def allocate_buys(targets: dict[str, Decimal], budget: Decimal, prices: dict[str, Decimal],
                  fractional: bool, min_order: Decimal = MIN_ORDER_DOLLARS) -> Plan:
    """Split `budget` across `targets` (ticker -> desired dollars)."""
    plan = Plan()
    wanted = {t: d for t, d in targets.items() if d > 0}
    for t in list(wanted):
        if not prices.get(t) or prices[t] <= 0:
            plan.dropped.append({"ticker": t, "reason": "No price available"})
            wanted.pop(t)
    total_wanted = sum(wanted.values(), ZERO)
    if total_wanted <= 0 or budget <= 0:
        return plan
    scale = min(Decimal("1"), budget / total_wanted)
    wanted = {t: d * scale for t, d in wanted.items()}

    if fractional:
        # Drop orders below the minimum and spread their money over the rest.
        while True:
            small = [t for t, d in wanted.items() if d < min_order]
            if not small or len(small) == len(wanted):
                break
            freed = sum((wanted.pop(t) for t in small), ZERO)
            plan.dropped += [{"ticker": t, "reason": f"Under the ${min_order} minimum order"} for t in small]
            rest = sum(wanted.values(), ZERO)
            wanted = {t: d + freed * d / rest for t, d in wanted.items()}
        for t, dollars in sorted(wanted.items(), key=lambda kv: -kv[1]):
            notional = _cents(dollars)
            if notional < min_order:
                plan.dropped.append({"ticker": t, "reason": f"Under the ${min_order} minimum order"})
                continue
            plan.orders.append(PlannedOrder(
                ticker=t, action="buy", est_price=prices[t], est_amount=notional, notional=notional,
            ))
        return plan

    # Whole shares: as many as fit, then spend what's left one share at a
    # time on whichever position gets closest to its target.
    quantities = {t: (wanted[t] / prices[t]).to_integral_value(rounding=ROUND_DOWN) for t in wanted}
    leftover = budget - sum((quantities[t] * prices[t] for t in wanted), ZERO)

    def improvement(t: str) -> Decimal:
        short = wanted[t] - quantities[t] * prices[t]
        return short - abs(short - prices[t])

    while True:
        candidates = [t for t in wanted if prices[t] <= leftover and improvement(t) > 0]
        if not candidates:
            break
        best = max(candidates, key=improvement)
        quantities[best] += 1
        leftover -= prices[best]
    for t, qty in sorted(quantities.items(), key=lambda kv: -(kv[1] * prices[kv[0]])):
        if qty <= 0:
            plan.dropped.append({"ticker": t, "reason": f"One share (${prices[t]}) costs more than its share of the money"})
            continue
        plan.orders.append(PlannedOrder(
            ticker=t, action="buy", est_price=prices[t], est_amount=_cents(qty * prices[t]), units=qty,
        ))
    return plan


def plan_initial(weights: dict[str, Decimal], amount: Decimal, prices: dict[str, Decimal],
                 fractional: bool) -> Plan:
    """Orders to put `amount` into the portfolio from scratch."""
    plan = allocate_buys({t: amount * w for t, w in weights.items()}, amount, prices, fractional)
    plan.plan_value = amount
    return plan


def plan_rebalance(weights: dict[str, Decimal], holdings: dict[str, Decimal], prices: dict[str, Decimal],
                   fractional: bool, threshold_pct: Decimal = REBALANCE_THRESHOLD_PCT,
                   cash: Decimal = ZERO) -> Plan:
    """Orders to move this copy's holdings toward new weights. Never touches
    anything the copy doesn't hold; buys are funded only by its own sales."""
    plan = Plan()
    priced = {t: q for t, q in holdings.items() if q > 0 and prices.get(t)}
    value = sum((q * prices[t] for t, q in priced.items()), ZERO) + max(cash, ZERO)
    plan.plan_value = _cents(value)
    if value <= 0:
        return plan
    threshold = max(MIN_ORDER_DOLLARS, value * threshold_pct / 100)

    proceeds = ZERO
    for t, qty in sorted(holdings.items()):
        if qty <= 0:
            continue
        price = prices.get(t)
        if not price:
            plan.dropped.append({"ticker": t, "reason": "No price available"})
            continue
        current = qty * price
        target = value * weights.get(t, ZERO)
        if t not in weights:
            sell_qty = qty
        elif current - target > threshold:
            sell_qty = min(_floor_units((current - target) / price, fractional), qty)
        else:
            continue
        if sell_qty <= 0 or (sell_qty * price < MIN_ORDER_DOLLARS and sell_qty < qty):
            continue
        plan.orders.append(PlannedOrder(
            ticker=t, action="sell", est_price=price, est_amount=_cents(sell_qty * price), units=sell_qty,
        ))
        proceeds += sell_qty * price

    budget = max(cash, ZERO) + proceeds
    gaps = {}
    for t, w in weights.items():
        gap = value * w - priced.get(t, ZERO) * prices.get(t, ZERO)
        if gap > threshold:
            gaps[t] = gap
    buys = allocate_buys(gaps, min(budget, sum(gaps.values(), ZERO)), prices, fractional)
    plan.orders += buys.orders
    plan.dropped += buys.dropped
    return plan


def plan_full_sell(holdings: dict[str, Decimal], prices: dict[str, Decimal]) -> Plan:
    """Sell everything this copy holds."""
    plan = Plan()
    for t, qty in sorted(holdings.items()):
        if qty <= 0:
            continue
        price = prices.get(t) or ZERO
        plan.orders.append(PlannedOrder(
            ticker=t, action="sell", est_price=price, est_amount=_cents(qty * price), units=qty,
        ))
    plan.plan_value = sum((o.est_amount for o in plan.orders), ZERO)
    return plan


def copy_value(holdings: dict[str, Decimal], prices: dict[str, Decimal]) -> Decimal:
    """What this copy's shares are worth at `prices` (unpriced positions count as zero)."""
    return sum((q * prices[t] for t, q in holdings.items() if q > 0 and prices.get(t)), ZERO)


def plan_add(weights: dict[str, Decimal], holdings: dict[str, Decimal], prices: dict[str, Decimal],
             amount: Decimal, fractional: bool) -> Plan:
    """Buys that put `amount` more into this copy, filling the positions furthest under
    target first. Nothing is sold."""
    value = copy_value(holdings, prices)
    total = value + amount
    gaps = {}
    for t, w in weights.items():
        gap = total * w - holdings.get(t, ZERO) * prices.get(t, ZERO)
        if gap > 0:
            gaps[t] = gap
    plan = allocate_buys(gaps, amount, prices, fractional)
    plan.plan_value = _cents(total)
    return plan


def plan_withdraw(weights: dict[str, Decimal], holdings: dict[str, Decimal], prices: dict[str, Decimal],
                  amount: Decimal, fractional: bool) -> Plan:
    """Sells raising about `amount` from this copy's own shares, taken from the positions
    furthest over target first (anything no longer in the portfolio counts as all over).
    Never sells more units than the copy holds."""
    plan = Plan()
    value = copy_value(holdings, prices)
    plan.plan_value = _cents(value)
    if value <= 0 or amount <= 0:
        return plan
    remaining = value - min(amount, value)
    excess = {}
    for t, qty in holdings.items():
        if qty <= 0:
            continue
        if not prices.get(t):
            plan.dropped.append({"ticker": t, "reason": "No price available"})
            continue
        over = qty * prices[t] - remaining * weights.get(t, ZERO)
        if over > 0:
            excess[t] = over
    total_excess = sum(excess.values(), ZERO)
    if total_excess <= 0:
        return plan
    scale = min(Decimal("1"), amount / total_excess)
    for t, over in sorted(excess.items(), key=lambda kv: -kv[1]):
        price = prices[t]
        units = min(_floor_units(over * scale / price, fractional), holdings[t])
        if units <= 0 or units * price < MIN_ORDER_DOLLARS:
            continue
        plan.orders.append(PlannedOrder(
            ticker=t, action="sell", est_price=price, est_amount=_cents(units * price), units=units,
        ))
    return plan
