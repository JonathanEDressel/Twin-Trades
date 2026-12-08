"""Hypothetical returns of following a portfolio, against SPY. Pure functions.

Ported from the TwinTrades desktop app's CopyReturns.py and generalized: the caller
supplies `events` (days on which something new became known: a disclosure, a 13F filing,
an admin's holdings change) and `weights_for(day)`, the allocation a follower would have
had with what was known through that day. The rules are the original's:

  * what becomes known on a day is acted on at the next trading day's close, never earlier;
  * a new allocation replaces the old one only when its rounded weights change (or, with
    `weekly`, on the first trading day of a week, for groups whose estimate moves with
    almost every filing);
  * stocks without a price that day are left out and the rest renormalized; the share
    that could be priced is reported as `coverage`, and results under MIN_COVERAGE are
    flagged unreliable;
  * no fees, taxes, slippage or order minimums.

Prices are adjusted daily closes. These are hypothetical analytics, not money that moves,
so floats are fine here; everything stored is rounded.
"""
from bisect import bisect_right
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

from app.congress.Allocation import allocation_hash

BENCHMARK = "SPY"
MAX_STALE_DAYS = 7         # a close older than this doesn't count as that day's price
MIN_TRADING_DAYS = 20      # shorter histories aren't worth showing
MIN_COVERAGE = 0.8         # below this the figure says more about missing prices than the source
FULL_PERIOD_SLACK = 7      # a start this many days late still counts as the whole period
PERIODS = {"1w": 7, "1m": 30, "3m": 91, "6m": 182, "1y": 365}


class Prices:
    """Adjusted closes with a short forward fill. Build once and share across simulations."""

    def __init__(self, closes: Dict[str, Dict[str, float]]):
        self.days: Dict[str, List[str]] = {}
        self.values: Dict[str, List[float]] = {}
        for symbol, series in closes.items():
            days = sorted(d for d, v in series.items() if v and v > 0)
            self.days[symbol] = days
            self.values[symbol] = [float(series[d]) for d in days]

    def on(self, symbol: str, day: str, stale_ok: bool = False) -> Optional[float]:
        days = self.days.get(symbol)
        if not days:
            return None
        i = bisect_right(days, day) - 1
        if i < 0:
            return None
        if not stale_ok and (date.fromisoformat(day) - date.fromisoformat(days[i])).days > MAX_STALE_DAYS:
            return None
        return self.values[symbol][i]


def _days_between(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def simulate(events: List[str], weights_for: Callable[[str], Dict[str, float]], prices: Prices,
             start: date, end: date, weekly: bool = False, benchmark: str = BENCHMARK) -> Optional[dict]:
    """Grow $100 by following `weights_for` from `start` to `end`. None if there's too little to say."""
    calendar = [d for d in prices.days.get(benchmark, []) if start.isoformat() <= d <= end.isoformat()]
    if len(calendar) < MIN_TRADING_DAYS:
        return None
    events = sorted(set(e for e in events if e))
    units: Dict[str, float] = {}
    cash = 100.0
    current_hash = None
    began: Optional[str] = None
    applied_through = ""
    last_week = None
    coverage_days = coverage_sum = 0.0
    current_coverage = 0.0
    rebalances = 0
    last_price: Dict[str, float] = {}
    daily: List[tuple] = []      # (day, total)

    def value(day: str) -> float:
        total = cash
        for sym, qty in units.items():
            price = prices.on(sym, day, stale_ok=True)
            if price is None:
                price = last_price.get(sym, 0.0)
            last_price[sym] = price
            total += qty * price
        return total

    for day in calendar:
        # Whatever became known before today is acted on at today's close.
        k = bisect_right(events, (date.fromisoformat(day) - timedelta(days=1)).isoformat())
        newest = events[k - 1] if k else ""
        week = date.fromisoformat(day).isocalendar()[:2]
        new_week = week != last_week
        last_week = week
        if newest > applied_through and (not weekly or began is None or new_week):
            applied_through = newest
            weights = {s: w for s, w in (weights_for(newest) or {}).items() if w > 0}
            new_hash = allocation_hash(weights) if weights else None
            if not weights and units:
                # Everything was sold: the follower sells too and holds cash.
                cash, units, current_hash, current_coverage = value(day), {}, None, 1.0
                rebalances += 1
            elif weights and new_hash != current_hash:
                priced = {s: w for s, w in weights.items() if prices.on(s, day)}
                coverage = sum(priced.values()) / sum(weights.values())
                if priced:
                    total = value(day) if began else 100.0
                    scale = 1.0 / sum(priced.values())
                    units = {s: total * w * scale / prices.on(s, day) for s, w in priced.items()}
                    for s in units:
                        last_price[s] = prices.on(s, day)
                    cash = 0.0
                    current_hash = new_hash
                    current_coverage = coverage
                    rebalances += 1
                    if began is None:
                        began = day
        if began is None:
            continue
        daily.append((day, value(day)))
        coverage_days += 1
        coverage_sum += current_coverage

    if began is None or len(daily) < MIN_TRADING_DAYS:
        return None
    bench_start = prices.on(benchmark, began)
    series = []
    for i, (day, total) in enumerate(daily):
        if i == 0 or i == len(daily) - 1 or _days_between(series[-1]["day"], day) >= 7:
            bench = prices.on(benchmark, day, stale_ok=True)
            series.append({"day": day, "value": round(total, 4),
                           "benchmark": round(bench / bench_start * 100, 4) if bench and bench_start else None})
    final = daily[-1][1]
    bench_end = prices.on(benchmark, calendar[-1])
    coverage = coverage_sum / coverage_days if coverage_days else 0.0
    return {
        "start": began,
        "end": calendar[-1],
        "full_period": _days_between(start.isoformat(), began) <= FULL_PERIOD_SLACK,
        "return_pct": round((final / 100.0 - 1) * 100, 2),
        "benchmark_pct": round((bench_end / bench_start - 1) * 100, 2) if bench_start and bench_end else None,
        "coverage": round(coverage, 3),
        "reliable": coverage >= MIN_COVERAGE,
        "rebalances": rebalances,
        "periods": period_returns(daily),
        "series": series,
    }


def period_returns(daily: List[tuple]) -> Dict[str, Optional[float]]:
    """Return over the last week, month, ... (None when the history is shorter)."""
    out: Dict[str, Optional[float]] = {}
    if not daily:
        return {k: None for k in PERIODS}
    days = [d for d, _ in daily]
    end_day, end_value = daily[-1]
    for key, span in PERIODS.items():
        target = (date.fromisoformat(end_day) - timedelta(days=span)).isoformat()
        i = bisect_right(days, target) - 1
        if i < 0 or (i == 0 and days[0] > target):
            out[key] = None
            continue
        base = daily[i][1]
        out[key] = round((end_value / base - 1) * 100, 2) if base else None
    return out
