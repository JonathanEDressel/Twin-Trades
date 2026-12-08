"""What a follower would have known, day by day, for each kind of portfolio.

Each function returns (events, weights_for) for `Simulate.simulate`: the days something new
became known, and the allocation a follower would have had with what was known through a
given day. Pure functions.
"""
from bisect import bisect_right
from datetime import date
from typing import Callable, Dict, List, Optional, Tuple

from app.congress import Allocation

Schedule = Tuple[List[str], Callable[[str], Dict[str, float]]]


def months_before(day: date, months: int) -> date:
    month = day.month - months
    year = day.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return date(year, month, min(day.day, 28))


def congress(trades_by_member: Dict[int, List[dict]], lookback_months: int, max_positions: int,
             baselines: Optional[Dict[int, dict]] = None) -> Schedule:
    """The live estimate, rebuilt from the trades disclosed (and annual reports filed) by each day."""
    baselines = baselines or {}
    events = sorted({t["disclosed_date"] for ts in trades_by_member.values() for t in ts if t.get("disclosed_date")}
                    | {b["filed_date"] for mid, b in baselines.items() if mid in trades_by_member and b.get("filed_date")})

    def weights_for(known_through: str) -> Dict[str, float]:
        window = months_before(date.fromisoformat(known_through), lookback_months).isoformat()
        seen, usable = {}, {}
        for member_id, trades in trades_by_member.items():
            baseline = baselines.get(member_id)
            if baseline and (baseline.get("filed_date") or "9999") <= known_through and baseline["as_of"] >= window:
                usable[member_id] = baseline
            seen[member_id] = [t for t in trades if (t.get("disclosed_date") or "9999") <= known_through
                               and (t.get("tx_date") or "") >= window]
        return Allocation.conviction_weights(seen, max_positions, usable, today=date.fromisoformat(known_through))

    return events, weights_for


def changes(snapshots: List[Tuple[str, Dict[str, float]]]) -> Schedule:
    """A portfolio whose allocation changed on known days: [(day, weights)], e.g. an admin's
    holdings history or a fund's 13F filings by filing date."""
    ordered = sorted(snapshots, key=lambda s: s[0])
    days = [d for d, _ in ordered]

    def weights_for(known_through: str) -> Dict[str, float]:
        i = bisect_right(days, known_through) - 1
        return dict(ordered[i][1]) if i >= 0 else {}

    return days, weights_for


def holdings_history(current: Dict[str, float], history: List[dict], created: str) -> List[Tuple[str, Dict[str, float]]]:
    """Rebuild an admin-managed portfolio's allocation over time by undoing its recorded changes
    from the current holdings backwards. `history` rows: {day, ticker, change_type, target_pct,
    old_target_pct} (as portfolio_holding_history stores them). Returns [(day, weights)]."""
    state = {t: float(p) for t, p in current.items() if float(p) > 0}
    snapshots: List[Tuple[str, Dict[str, float]]] = []
    by_day: Dict[str, List[dict]] = {}
    for row in history:
        by_day.setdefault(row["day"], []).append(row)
    for day in sorted(by_day, reverse=True):
        snapshots.append((day, dict(state)))
        for row in by_day[day]:
            t = row["ticker"].upper()
            if row["change_type"] == "added":
                state.pop(t, None)
            elif row["change_type"] == "changed" and row.get("old_target_pct") is not None:
                state[t] = float(row["old_target_pct"])
            elif row["change_type"] == "removed":
                state[t] = float(row["target_pct"])
    if state and (not by_day or created < min(by_day)):
        snapshots.append((created, dict(state)))
    return [(d, Allocation.normalize(w)) for d, w in sorted(snapshots) if w]
