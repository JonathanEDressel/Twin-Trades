"""Estimating a member's (or a group's) portfolio from their disclosed trades.

Disclosures give amount ranges, not exact amounts, and only show trades (not holdings),
so everything here is an estimate:
  * each trade counts as the midpoint of its range (an open-ended range counts as its floor);
  * buys add to a position, a full sale zeroes it, a partial sale subtracts its midpoint;
  * a bought call option counts as exposure to its stock (the premium's midpoint); selling,
    exercising or letting it expire ends that, and puts never add holdings (app/congress/Options.py);
  * only what is still held can be in the portfolio, but it is weighted by conviction:
    mostly by the buying decisions of the last 24 months (bigger and newer ones count a little
    more, calls count extra), partly by what is held now (`member_parts`);
  * a group averages its members' weights so one big trader can't dominate;
  * the result keeps the largest few, drops tiny ones and caps the biggest (`cap_and_floor`).
"""
import hashlib
import json
from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Tuple

from app.congress.Options import call_contracts, classify, exercises_calls, is_option, purchased_on

# Conviction weighting (member_parts / cap_and_floor). Explained to users by the method
# notes on the portfolio screen; keep the two in step.
# Fitted against a copy-trading app's "Pelosi tracker" weights, using her live House filings
# (Nov 2026: 37 trades and her 2025 annual report): every stock she bought into in the last two
# years gets a similar share, more for repeated decisions, nothing over 15%. Each buy counting
# about the same (rather than by its dollar size or its age) is what makes it fit; check a
# change against that data as well as the tests.
WINDOW_DAYS = 730           # buys in the last 24 months (the default look-back) count as recent
HALF_LIFE_DAYS = 2190       # older buys fade gently: one from 24 months ago counts ~79%
CALL_MULTIPLIER = 2.0       # a bought call controls more stock than its premium
EXERCISE_MULTIPLIER = CALL_MULTIPLIER   # an exercise whose call purchase is older than the data
AMOUNT_POWER = 0.25         # a buy counts as midpoint ** this: a $1-5M buy counts ~3x a $15-50K one
DECISION_DAYS = 60          # buys of one stock this close together are one decision
RECENT_SHARE = 0.8          # the rest of the weight comes from what is held now
MAX_WEIGHT = 0.15
MIN_WEIGHT = 0.03


def midpoint(low: Optional[float], high: Optional[float]) -> float:
    if low is None:
        return 0.0
    if high is None:
        return float(low)
    return (float(low) + float(high)) / 2


def _dedupe(trades: Iterable[dict]) -> List[dict]:
    """Amended filings repeat earlier rows; count each distinct trade once.

    Two identical-looking rows in the same filing are two real trades (same stock, day and
    range), so they're both kept. Across filings, a trade counts as many times as the filing
    that lists it most often does."""
    groups: Dict[tuple, Dict[object, List[dict]]] = {}
    for i, t in enumerate(trades):
        key = (t.get('member_id'), t.get('ticker'), t.get('tx_date'), t.get('tx_type'), t.get('amount_low'),
               t.get('amount_high'), t.get('owner'), (t.get('asset_name') or '').strip().lower(),
               (t.get('asset_type') or '').upper() == 'OP')
        # Without a filing id, each row stands alone, so repeats count once.
        filing = t.get('filing_id') if t.get('filing_id') is not None else ('row', i)
        groups.setdefault(key, {}).setdefault(filing, []).append(t)
    unique = []
    for by_filing in groups.values():
        unique.extend(max(by_filing.values(), key=len))
    return unique


def _owner(t: dict) -> str:
    return (t.get('owner') or 'self').strip().lower()


def net_positions(trades: Iterable[dict], baseline: Optional[dict] = None) -> Dict[str, float]:
    """Estimated dollars still held per ticker for one member.

    Each owner (the member, a spouse, a joint or a child's account) is a separate lot: a
    spouse selling all of their NVDA doesn't sell the member's own."""
    return {ticker: h['value'] for ticker, h in holdings_detail(trades, baseline).items()}


def holdings_detail(trades: Iterable[dict], baseline: Optional[dict] = None) -> Dict[str, dict]:
    """What one member still holds, per ticker, with how long they've held it.

    `net_positions` is built from this, so the two always agree on what is held. It also
    tracks `held_since`: the first buy after the position was last empty. A full sale, or
    partial sales that use the whole estimate up, start the clock again. Each owner's lot is
    tracked on its own and the open lots are added up per ticker.

    Call options are a separate lot per owner, made of one part per purchase. A bought call
    adds its midpoint; a sale reduces the oldest parts first; exercising (the option row, or a
    stock row "Exercised 50 call options purchased 1/14/25 ...") closes the part bought that day
    (all of them when no date is given), and expiry closes them all. The shares an exercise
    brings arrive as their own stock row. Puts, and options whose kind can't be read, are
    skipped. `via_options` is the part of a position held through calls.

    `baseline` is the member's latest annual report ({'as_of', 'rows'}, CongressDbContext.baselines):
    every lot starts at the midpoint of the value it reported on `as_of`, and only trades after
    that date apply. Its calls are one undated part per owner; an exercise of calls bought before
    `as_of` takes that share of them (by contract count when both are given, otherwise all).
    """
    def new_lot() -> dict:
        return {'value': 0.0, 'held_since': None, 'trades': 0, 'buys': 0, 'sells': 0,
                'last_tx_date': None, 'last_tx_type': None, 'asset_name': '', 'parts': []}

    def recount(calls: dict) -> None:
        calls['parts'] = [p for p in calls['parts'] if p[1] > 0]
        calls['value'] = sum(p[1] for p in calls['parts'])
        if calls['value'] <= 0:
            calls['held_since'] = None

    def close_calls(calls: dict, bought: Optional[str], contracts: Optional[float]) -> None:
        matched = [p for p in calls['parts'] if bought and p[0] == bought]
        if matched:
            for p in matched:
                p[1] = 0.0
        elif bought is None:
            for p in calls['parts']:
                p[1] = 0.0
        else:
            # Bought before the annual report: those calls are inside its undated part.
            for p in calls['parts']:
                if p[0] is None:
                    share = min(1.0, contracts / p[2]) if contracts and p[2] else 1.0
                    p[1] *= (1 - share)
                    if contracts and p[2]:
                        p[2] = max(0.0, p[2] - contracts)
                    break
        recount(calls)

    book: Dict[tuple, dict] = {}
    as_of = (baseline or {}).get('as_of')
    for row in (baseline or {}).get('rows') or []:
        ticker = row.get('ticker')
        value = midpoint(row.get('value_low'), row.get('value_high'))
        if not ticker or value <= 0:
            continue
        if is_option(row):
            if classify({**row, 'tx_type': 'buy'})['kind'] != 'call':
                continue
            h = book.setdefault((ticker, _owner(row), 'call'), new_lot())
            h['parts'].append([None, value, call_contracts(row)])
            recount(h)
        else:
            h = book.setdefault((ticker, _owner(row), 'stock'), new_lot())
            h['value'] += value
        if row.get('asset_name'):
            h['asset_name'] = row['asset_name']
    if as_of:
        trades = [t for t in trades if (t.get('tx_date') or '') > as_of]

    for t in sorted(_dedupe(trades), key=lambda t: (t.get('tx_date') or '', t.get('row_no') or 0)):
        ticker = t.get('ticker')
        if not ticker:
            continue
        owner = _owner(t)
        amount = midpoint(t.get('amount_low'), t.get('amount_high'))
        if is_option(t):
            option = classify(t)
            if option['kind'] != 'call':
                continue
            h = book.setdefault((ticker, owner, 'call'), new_lot())
            action = option['action']
            was_empty = h['value'] <= 0
            if action == 'buy':
                h['parts'].append([t.get('tx_date'), amount, option['contracts']])
            elif action == 'sell_partial':
                left = amount
                for part in h['parts']:
                    taken = min(part[1], left)
                    part[1] -= taken
                    left -= taken
            elif action in ('sell_full', 'expire'):
                for part in h['parts']:
                    part[1] = 0.0
            elif action == 'exercise':
                close_calls(h, purchased_on(t), option['contracts'])
            recount(h)
            if action == 'buy':
                tx_type = 'buy'
            elif action in ('sell_partial', 'exercise'):
                tx_type = 'sell_partial'
            elif action in ('sell_full', 'expire'):
                tx_type = 'sell_full'
            else:
                tx_type = 'other'
        else:
            if exercises_calls(t) and (ticker, owner, 'call') in book:
                close_calls(book[(ticker, owner, 'call')], purchased_on(t), classify(t)['contracts'])
            h = book.setdefault((ticker, owner, 'stock'), new_lot())
            tx_type = t['tx_type']
            was_empty = h['value'] <= 0
            if tx_type == 'buy':
                h['value'] += amount
            elif tx_type == 'sell_full':
                h['value'] = 0.0
            elif tx_type == 'sell_partial':
                h['value'] = max(0.0, h['value'] - amount)
        h['trades'] += 1
        h['last_tx_date'], h['last_tx_type'] = t.get('tx_date'), t['tx_type']
        if t.get('asset_name'):
            h['asset_name'] = t['asset_name']
        if tx_type == 'buy':
            h['buys'] += 1
            if was_empty:
                h['held_since'] = t.get('tx_date')
        elif tx_type in ('sell_full', 'sell_partial'):
            h['sells'] += 1
        if h['value'] <= 0:
            h['held_since'] = None
    # One entry per ticker: open lots added up, held since the earliest of them.
    out: Dict[str, dict] = {}
    for (ticker, _, lot_kind), h in sorted(book.items(), key=lambda kv: kv[1]['last_tx_date'] or ''):
        if ticker not in out:
            out[ticker] = {k: v for k, v in h.items() if k != 'parts'}
            out[ticker].update(value=0.0, held_since=None, trades=0, buys=0, sells=0, via_options=0.0)
        o = out[ticker]
        o['trades'] += h['trades']
        o['buys'] += h['buys']
        o['sells'] += h['sells']
        o['last_tx_date'], o['last_tx_type'] = h['last_tx_date'], h['last_tx_type']
        if lot_kind == 'stock' or not o['asset_name']:
            o['asset_name'] = h['asset_name'] or o['asset_name']
        if h['value'] > 0:
            o['value'] += h['value']
            if lot_kind == 'call':
                o['via_options'] += h['value']
            if h['held_since'] and (not o['held_since'] or h['held_since'] < o['held_since']):
                o['held_since'] = h['held_since']
    return {k: v for k, v in out.items() if v['value'] > 0}


def normalize(values: Dict[str, float]) -> Dict[str, float]:
    total = sum(v for v in values.values() if v > 0)
    if total <= 0:
        return {}
    return {k: v / total for k, v in values.items() if v > 0}


def cap_and_floor(weights: Dict[str, float], max_positions: int, max_weight: float = MAX_WEIGHT,
                  min_weight: float = MIN_WEIGHT) -> Dict[str, float]:
    """Keep the largest positions, drop tiny ones, and cap the biggest.

    What a capped position loses is spread over the others in proportion to their weight, until
    none is over the cap. With few positions the cap loosens (`effective_cap`), so a two-stock
    portfolio isn't forced to 50/50."""
    top = normalize(dict(sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[:max(1, max_positions)]))
    out = normalize({k: v for k, v in top.items() if v >= min_weight}) or top
    if not out:
        return {}
    cap = effective_cap(len(out), max_weight)
    for _ in range(len(out)):
        over = [k for k, v in out.items() if v > cap + 1e-12]
        if not over:
            break
        excess = sum(out[k] - cap for k in over)
        for k in over:
            out[k] = cap
        room = {k: v for k, v in out.items() if v < cap - 1e-12}
        total = sum(room.values())
        if total <= 0:
            break
        for k, v in room.items():
            out[k] = v + excess * v / total
    return out


def effective_cap(positions: int, max_weight: float = MAX_WEIGHT) -> float:
    """The largest weight one position may have: `max_weight`, or 1.5 times an equal share when
    there are too few positions for that (2 stocks: 75%; 5: 30%; 10 or more: 15%)."""
    return min(1.0, max(max_weight, 1.5 / positions)) if positions else max_weight


def blend(member_weights: List[Dict[str, float]]) -> Dict[str, float]:
    members = [w for w in member_weights if w]
    if not members:
        return {}
    combined: Dict[str, float] = defaultdict(float)
    for weights in members:
        for ticker, weight in weights.items():
            combined[ticker] += weight / len(members)
    return dict(combined)


def _day(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat((value or '')[:10])
    except ValueError:
        return None


def decay(age_days: float) -> float:
    """How much a buy `age_days` before the anchor still counts (1 = fully)."""
    return 0.5 ** (max(0.0, age_days) / HALF_LIFE_DAYS)


def anchor_date(trades_by_member: Dict[int, List[dict]], baselines: Optional[Dict[int, dict]] = None,
                today: Optional[date] = None) -> date:
    """The day recent buys are measured back from: the latest disclosure the estimate uses (a
    trade's filing, or an annual report's), not today. So the weights only move when something
    new is filed, rather than a little every day (which would flag every copy as changed)."""
    today = today or date.today()
    days = [_day(t.get('disclosed_date') or t.get('tx_date')) for trades in trades_by_member.values() for t in trades]
    days += [_day((baselines or {})[mid].get('filed_date') or (baselines or {})[mid].get('as_of'))
             for mid in trades_by_member if (baselines or {}).get(mid)]
    days = [d for d in days if d]
    return min(max(days), today) if days else today


def _recent_pull(trades: Iterable[dict], tickers, anchor: date) -> Dict[str, dict]:
    """Per ticker: the pull of its recent buys ({'recent', 'recent_buys', 'last_buy'}).

    Kept per lot (owner, and shares vs. calls) like holdings_detail. A buy in the window adds
    sqrt(midpoint) x decay (x CALL_MULTIPLIER for a call), a partial sale takes that much off
    (never below zero), and a full sale or expiry empties the lot, so a stock sold out and
    bought again counts only the new buys. Exercising calls turns them into shares: their pull
    moves to the share lot, and the shares the exercise brings add nothing more. An exercise
    whose call purchase is older than the data counts as a buy of those shares."""
    start = anchor - timedelta(days=WINDOW_DAYS)
    # Each lot keeps its buys as [day, pull] so they can be grouped into decisions at the end.
    lots: Dict[tuple, List[list]] = {}

    def move(src, dst):
        if src in lots:
            lots.setdefault(dst, []).extend(lots.pop(src))

    for t in sorted(_dedupe(trades), key=lambda t: (t.get('tx_date') or '', t.get('row_no') or 0)):
        ticker = t.get('ticker')
        if ticker not in tickers:
            continue
        owner = _owner(t)
        stock, calls = (ticker, owner, 'stock'), (ticker, owner, 'call')
        if is_option(t):
            option = classify(t)
            if option['kind'] != 'call':
                continue
            key, action, multiplier = calls, option['action'], CALL_MULTIPLIER
            if action == 'exercise':
                move(calls, stock)
                continue
        else:
            key, action, multiplier = stock, t.get('tx_type'), 1.0
            if exercises_calls(t):
                if any(p > 0 for _, p in lots.get(calls, [])):
                    move(calls, stock)
                    continue
                multiplier = EXERCISE_MULTIPLIER
        if action in ('sell_full', 'expire'):
            lots.pop(key, None)
            continue
        if action not in ('buy', 'sell_partial'):
            continue
        day = _day(t.get('tx_date'))
        if not day or day < start or day > anchor:
            continue
        # A $1-5M buy counts more than a $1-15K one, but not 300 times more.
        pull = max(midpoint(t.get('amount_low'), t.get('amount_high')), 0.0) ** AMOUNT_POWER * multiplier * decay((anchor - day).days)
        buys = lots.setdefault(key, [])
        if action == 'buy':
            buys.append([day, pull])
        else:
            # A partial sale takes its pull off the lot's buys, in proportion.
            total = sum(p for _, p in buys)
            keep = max(0.0, total - pull) / total if total else 0.0
            for b in buys:
                b[1] *= keep
    by_ticker: Dict[str, List[list]] = defaultdict(list)
    for (ticker, _, _), buys in lots.items():
        by_ticker[ticker].extend(b for b in buys if b[1] > 0)
    out: Dict[str, dict] = {}
    for ticker, buys in by_ticker.items():
        # Buys of one stock within DECISION_DAYS of each other (shares and calls on the same days,
        # or a position built up over a few weeks) are one decision, worth its largest buy.
        decisions: List[list] = []
        for day, pull in sorted(buys, key=lambda b: b[0]):
            if decisions and (day - decisions[-1][0]).days <= DECISION_DAYS:
                decisions[-1][1] = max(decisions[-1][1], pull)
            else:
                decisions.append([day, pull])
        out[ticker] = {'recent': sum(p for _, p in decisions), 'recent_buys': len(decisions),
                       'last_buy': max(b[0] for b in buys).isoformat() if buys else None}
    return out


def member_scores(trades: List[dict], detail: Dict[str, dict], anchor: date) -> Dict[str, dict]:
    """Per still-held ticker: `recent` (the pull of recent buys, less recent partial sales),
    `holding` (estimated dollars held now), `recent_buys` and `last_buy`."""
    recent = _recent_pull(trades, detail, anchor)
    empty = {'recent': 0.0, 'recent_buys': 0, 'last_buy': None}
    return {t: {**recent.get(t, empty), 'holding': h['value']} for t, h in detail.items()}


def member_parts(scores: Dict[str, dict]) -> Tuple[Dict[str, float], Dict[str, float]]:
    """One member's weights in two parts, (from recent buys, from holdings), that add up to 1:
    RECENT_SHARE from recent buys and the rest from holdings. With no recent buys (or nothing
    held by value), the other part is all of it."""
    recent = normalize({t: s['recent'] for t, s in scores.items()})
    holding = normalize({t: s['holding'] for t, s in scores.items()})
    share = RECENT_SHARE if recent and holding else (1.0 if recent else 0.0)
    return ({t: v * share for t, v in recent.items()}, {t: v * (1 - share) for t, v in holding.items()})


def combine(parts: List[Tuple[Dict[str, float], Dict[str, float]]]) -> Tuple[Dict[str, float], Dict[str, float]]:
    """Average members' parts, each member counting equally."""
    members = [p for p in parts if p[0] or p[1]]
    recent: Dict[str, float] = defaultdict(float)
    holding: Dict[str, float] = defaultdict(float)
    for r, h in members:
        for t, v in r.items():
            recent[t] += v / len(members)
        for t, v in h.items():
            holding[t] += v / len(members)
    return dict(recent), dict(holding)


def raw_weights(recent: Dict[str, float], holding: Dict[str, float]) -> Dict[str, float]:
    return {t: recent.get(t, 0.0) + holding.get(t, 0.0) for t in set(recent) | set(holding)}


def conviction_weights(trades_by_member: Dict[int, List[dict]], max_positions: int,
                       baselines: Optional[Dict[int, dict]] = None, today: Optional[date] = None) -> Dict[str, float]:
    """Just the final weights (what simulated returns follow); `estimate` adds the explanation."""
    baselines = baselines or {}
    anchor = anchor_date(trades_by_member, baselines, today)
    parts = [member_parts(member_scores(trades, holdings_detail(trades, baselines.get(mid)), anchor))
             for mid, trades in trades_by_member.items()]
    return cap_and_floor(raw_weights(*combine(parts)), max_positions)


def _buy_months(trades: Iterable[dict], anchor: date) -> List[dict]:
    """Bought dollars per month over the window (stocks and calls), and how much a buy that
    month counts, for the explanation's timeline."""
    months = []
    y, m = anchor.year, anchor.month
    for _ in range(round(WINDOW_DAYS / 30)):
        months.append(f'{y:04d}-{m:02d}')
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    months.reverse()
    dollars = dict.fromkeys(months, 0.0)
    for t in trades:
        key = (t.get('tx_date') or '')[:7]
        if key not in dollars:
            continue
        if is_option(t):
            option = classify(t)
            if option['kind'] != 'call' or option['action'] != 'buy':
                continue
        elif t.get('tx_type') != 'buy':
            continue
        dollars[key] += midpoint(t.get('amount_low'), t.get('amount_high'))
    out = []
    for key in months:
        mid = date(int(key[:4]), int(key[5:]), 15)
        out.append({'month': key, 'dollars': round(dollars[key], 2), 'decay': round(decay((anchor - mid).days), 4)})
    return out


def estimate(trades_by_member: Dict[int, List[dict]], max_positions: int, today: Optional[date] = None,
             baselines: Optional[Dict[int, dict]] = None) -> dict:
    """Estimated weights for one member or a group, with what they were based on and how they
    were worked out (`method`, for the "How this is calculated" dialog). `baselines`: each
    member's latest annual report (CongressDbContext.baselines); see holdings_detail."""
    baselines = baselines or {}
    anchor = anchor_date(trades_by_member, baselines, today)
    details = {mid: holdings_detail(trades, baselines.get(mid)) for mid, trades in trades_by_member.items()}
    scores = {mid: member_scores(trades_by_member[mid], d, anchor) for mid, d in details.items()}
    parts = {mid: member_parts(s) for mid, s in scores.items()}
    per_member = {mid: raw_weights(*p) for mid, p in parts.items()}
    recent_part, holding_part = combine(list(parts.values()))
    raw = raw_weights(recent_part, holding_part)
    weights = cap_and_floor(raw, max_positions)
    held = defaultdict(float)
    via_options = defaultdict(float)
    names: Dict[str, str] = {}
    for d in details.values():
        for ticker, h in d.items():
            held[ticker] += h['value']
            via_options[ticker] += h.get('via_options', 0.0)
            names.setdefault(ticker, h.get('asset_name') or '')
    # The trades the estimate used: with an annual report, only those after it.
    all_trades = [t for mid, trades in trades_by_member.items() for t in _dedupe(trades) if t.get('ticker')
                  and (not baselines.get(mid) or (t.get('tx_date') or '') > baselines[mid]['as_of'])]
    lags = []
    for t in all_trades:
        try:
            lags.append(max(0, (date.fromisoformat(t['disclosed_date']) - date.fromisoformat(t['tx_date'])).days))
        except (TypeError, ValueError):
            continue
    by_ticker = defaultdict(list)
    for t in all_trades:
        by_ticker[t['ticker']].append(t)
    rows = []
    for ticker, weight in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0])):
        trades = by_ticker.get(ticker, [])
        # How much of the final weight came from recent buys vs. holdings (in the same ratio
        # as before the limits), so the two add up to the weight.
        from_recent = recent_part.get(ticker, 0.0) / raw[ticker] if raw.get(ticker) else 0.0
        member_scores_for = [s[ticker] for s in scores.values() if ticker in s]
        rows.append({
            'ticker': ticker,
            'weight': round(weight, 6),
            'asset_name': next((t.get('asset_name') for t in reversed(trades) if t.get('asset_name')), names.get(ticker, '')),
            'trades': len(trades),
            'buys': sum(1 for t in trades if t['tx_type'] == 'buy'),
            'last_traded': max((t.get('tx_date') or '' for t in trades), default=None) or None,
            'holders': sum(1 for w in per_member.values() if ticker in w),
            # The share of this position estimated from call options rather than shares.
            'via_options_pct': round(via_options[ticker] / held[ticker], 4) if held[ticker] else 0.0,
            'recent_part': round(weight * from_recent, 6),
            'holding_part': round(weight * (1 - from_recent), 6),
            'raw_weight': round(raw.get(ticker, 0.0), 6),
            # Cut down to the cap (raw weights only ever go up otherwise, as smaller ones drop out).
            'capped': raw.get(ticker, 0.0) > weight + 1e-6,
            'recent_buys': sum(s['recent_buys'] for s in member_scores_for),
            'last_buy': max((s['last_buy'] for s in member_scores_for if s['last_buy']), default=None),
        })
    # Bought in the window but no longer held by anyone: dropped.
    start = (anchor - timedelta(days=WINDOW_DAYS)).isoformat()
    bought = {t['ticker'] for t in all_trades if t.get('tx_type') == 'buy' and (t.get('tx_date') or '') >= start}
    deduped = [t for trades in trades_by_member.values() for t in _dedupe(trades) if t.get('ticker')]
    method = {
        'name': 'conviction',
        'anchor': anchor.isoformat(),
        'window_months': round(WINDOW_DAYS / 30),
        'half_life_days': HALF_LIFE_DAYS,
        'call_multiplier': CALL_MULTIPLIER,
        'decision_days': DECISION_DAYS,
        'recent_share': RECENT_SHARE,
        'cap': round(effective_cap(len(weights)), 4),
        'max_cap': MAX_WEIGHT,
        'floor': MIN_WEIGHT,
        'max_positions': max_positions,
        # The share of the final portfolio that came from recent buys (less than RECENT_SHARE
        # when some members bought nothing recently, more when they hold nothing by value).
        'recent_total': round(sum(r['recent_part'] for r in rows), 4),
        'buy_months': _buy_months(deduped, anchor),
        'left_out': [{'ticker': t, 'raw_weight': round(w, 6)}
                     for t, w in sorted(raw.items(), key=lambda kv: (-kv[1], kv[0])) if t not in weights][:5],
        'left_out_count': sum(1 for t in raw if t not in weights),
        'sold_out': sorted(bought - set(raw)),
    }
    return {
        'method': method,
        'weights': rows,
        'members_used': sum(1 for w in per_member.values() if w),
        'trade_count': len(all_trades),
        'option_trades': sum(1 for t in all_trades if is_option(t)),
        'last_disclosed': max((t.get('disclosed_date') or '' for t in all_trades), default=None) or None,
        'avg_lag_days': round(sum(lags) / len(lags)) if lags else None,
        # The annual reports the estimate started from: one member's, or how many in a group.
        'baselines_used': sum(1 for mid in trades_by_member if baselines.get(mid)),
        'baseline': ({k: v for k, v in baselines[next(iter(trades_by_member))].items() if k != 'rows'}
                     if len(trades_by_member) == 1 and baselines.get(next(iter(trades_by_member))) else None),
    }


def allocation_hash(weights: Dict[str, float]) -> str:
    """Changes only when the rounded allocation changes, so tiny shifts don't trigger trades."""
    rounded = {k: round(v, 3) for k, v in sorted(weights.items())}
    return hashlib.sha256(json.dumps(rounded).encode()).hexdigest()[:16]
