"""What an option trade was, read from the filer's description.

House PTRs tag options [OP] and describe them in a "Description" sub-row, e.g.
  "Purchased 100 call options with a strike price of $100 and an expiration date of 6/17/27."
  "Exercised 50 call options purchased 1/14/25 (5,000 shares) at a strike price of $20 ..."
Senate reports type them "Stock Option" and put the detail in the asset name or comment.

Estimates count a bought call as exposure to the underlying stock (helper/CongressAllocation.py);
puts, and options whose kind can't be read, never add holdings. Standard library only, so the
estimate can run outside the app (scripts/release.py hero).
"""
import re
from typing import Optional

_CALL_RE = re.compile(r'\bcalls?\b', re.I)
_PUT_RE = re.compile(r'\bputs?\b', re.I)
_CONTRACTS_RE = re.compile(r'(\d[\d,]*)\s+(?:call|put)s?\b', re.I)
_STRIKE_RE = re.compile(r'strike(?:\s+price)?(?:\s+of)?\s*\$\s?([\d,]+(?:\.\d+)?)', re.I)
_EXPIRY_RE = re.compile(r'expiration\s+date\s+of\s*(\d{1,2}/\d{1,2}/\d{2,4})', re.I)
_EXERCISE_RE = re.compile(r'\bexercis', re.I)
_EXPIRED_RE = re.compile(r'\b(?:expired|lapsed)\b', re.I)
# "Exercised 50 call options purchased 1/14/25": which earlier purchase was exercised.
_PURCHASED_RE = re.compile(r'purchased\s+(?:on\s+)?(\d{1,2})/(\d{1,2})/(\d{2,4})', re.I)

ACTIONS = {'buy': 'buy', 'sell_partial': 'sell_partial', 'sell_full': 'sell_full'}


def _text(trade: dict) -> str:
    return ' '.join(p for p in (trade.get('description'), trade.get('asset_name')) if p)


def _number(text: Optional[str]) -> Optional[float]:
    try:
        return float(text.replace(',', '')) if text else None
    except ValueError:
        return None


def purchased_on(trade: dict) -> Optional[str]:
    """The purchase date an exercise refers to, as YYYY-MM-DD, or None."""
    m = _PURCHASED_RE.search(_text(trade))
    if not m:
        return None
    month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    year = year + 2000 if year < 100 else year
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return f'{year:04d}-{month:02d}-{day:02d}'


def classify(trade: dict) -> dict:
    """{'kind': 'call'|'put'|None, 'action': 'buy'|'sell_partial'|'sell_full'|'exercise'|'expire'|'other',
    'contracts', 'strike', 'expiry'} for an option trade row."""
    text = _text(trade)
    call, put = bool(_CALL_RE.search(text)), bool(_PUT_RE.search(text))
    kind = 'call' if call and not put else 'put' if put and not call else None
    if _EXERCISE_RE.search(text):
        action = 'exercise'
    elif _EXPIRED_RE.search(text):
        action = 'expire'
    else:
        action = ACTIONS.get(trade.get('tx_type') or '', 'other')
    contracts = _CONTRACTS_RE.search(text)
    strike = _STRIKE_RE.search(text)
    expiry = _EXPIRY_RE.search(text)
    return {
        'kind': kind,
        'action': action,
        'contracts': _number(contracts.group(1)) if contracts else None,
        'strike': _number(strike.group(1)) if strike else None,
        'expiry': expiry.group(1) if expiry else None,
    }


def call_contracts(row: dict) -> Optional[float]:
    """All the calls a holding describes ("50 call options ... and 20 call options ..."), or None."""
    counts = [_number(n) for n in re.findall(r'(\d[\d,]*)\s+calls?\b', _text(row), re.I)]
    counts = [c for c in counts if c]
    return sum(counts) if counts else None


def is_option(trade: dict) -> bool:
    return (trade.get('asset_type') or '').upper() == 'OP'


def exercises_calls(trade: dict) -> bool:
    """A stock row that came from exercising calls ("Exercised 50 call options purchased ...").
    The shares it adds replace those calls, so the calls stop counting."""
    description = trade.get('description') or ''
    return not is_option(trade) and bool(_EXERCISE_RE.search(description) and _CALL_RE.search(description))
