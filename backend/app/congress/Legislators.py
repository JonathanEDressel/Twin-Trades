"""Current members of Congress with party, chamber and state, from the public-domain
unitedstates/congress-legislators dataset. Disclosures don't carry party, so this is
what makes the Democrat / Republican / chamber blends possible."""
import re
import unicodedata
from datetime import date
from typing import Dict, List, Optional

from app.congress.Common import PoliteSession, SourceError

LEGISLATORS_URL = 'https://unitedstates.github.io/congress-legislators/legislators-current.json'

PARTIES = {'Democrat': 'D', 'Republican': 'R', 'Independent': 'I'}


def fold(text: str) -> str:
    """Lowercase ASCII letters only, for name matching ('Sánchez-Ruiz Jr.' -> 'sanchezruizjr')."""
    text = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z]', '', text.lower())


def current_title(person: dict, today: Optional[str] = None) -> Optional[str]:
    """A leadership post held now ('Senate Majority Leader'), if any."""
    today = today or date.today().isoformat()
    current = [r for r in person.get('leadership_roles') or []
               if r.get('title') and (r.get('start') or '') <= today and (not r.get('end') or r['end'] >= today)]
    return current[-1]['title'] if current else None


def parse_legislators(data: list) -> List[dict]:
    members = []
    for person in data:
        terms = person.get('terms') or []
        if not terms:
            continue
        term = terms[-1]
        name = person.get('name') or {}
        members.append({
            'bioguide_id': (person.get('id') or {}).get('bioguide'),
            'first': name.get('first') or '',
            'last': name.get('last') or '',
            'nickname': name.get('nickname') or '',
            'name': name.get('official_full') or f"{name.get('first', '')} {name.get('last', '')}".strip(),
            'party': PARTIES.get(term.get('party'), 'I' if term.get('party') else None),
            'chamber': 'senate' if term.get('type') == 'sen' else 'house',
            'state': term.get('state'),
            'district': term.get('district'),
            'title': current_title(person),
        })
    return [m for m in members if m['bioguide_id']]


def fetch_legislators(session: Optional[PoliteSession] = None) -> List[dict]:
    http = session or PoliteSession()
    response = http.get(LEGISLATORS_URL, max_bytes=20 * 1024 * 1024)
    if response.status_code != 200:
        raise SourceError(f"Legislators list returned {response.status_code}")
    try:
        return parse_legislators(response.json())
    except ValueError:
        raise SourceError("Legislators list isn't valid JSON")


class Matcher:
    """Finds the legislator behind a filing."""

    def __init__(self, legislators: List[dict]):
        self.by_seat: Dict[tuple, dict] = {}
        self.by_state: Dict[tuple, List[dict]] = {}
        for m in legislators:
            if m['chamber'] == 'house' and m['district'] is not None:
                self.by_seat[(m['state'], int(m['district']))] = m
            self.by_state.setdefault((m['chamber'], m['state']), []).append(m)

    def house(self, state_district: str, first: str, last: str) -> Optional[dict]:
        m = re.match(r'^([A-Z]{2})(\d{1,2})?$', (state_district or '').strip())
        if not m:
            return None
        state = m.group(1)
        candidate = self.by_seat.get((state, int(m.group(2)))) if m.group(2) else None
        if candidate and fold(candidate['last']) in fold(last) + fold(first):
            return candidate
        return self._by_name('house', state, first, last)

    def senate(self, state: Optional[str], first: str, last: str) -> Optional[dict]:
        if state:
            found = self._by_name('senate', state, first, last)
            if found:
                return found
        # The Senate search results don't always include the state; names are unique enough.
        matches = [m for (chamber, _), people in self.by_state.items() if chamber == 'senate'
                   for m in people if self._name_matches(m, first, last)]
        return matches[0] if len(matches) == 1 else None

    def _by_name(self, chamber: str, state: str, first: str, last: str) -> Optional[dict]:
        matches = [m for m in self.by_state.get((chamber, state), []) if self._name_matches(m, first, last)]
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _name_matches(member: dict, first: str, last: str) -> bool:
        member_last = fold(member['last'])
        filed_last = fold(re.sub(r'\b(Jr|Sr|II|III|IV)\b\.?', '', last or ''))
        if not member_last or not filed_last:
            return False
        if member_last != filed_last and member_last not in filed_last and filed_last not in member_last:
            return False
        filed_first = fold((first or '').split()[0] if first else '')
        if not filed_first:
            return True
        firsts = {fold(member['first']), fold(member['nickname'])} - {''}
        return any(f.startswith(filed_first[:3]) or filed_first.startswith(f[:3]) for f in firsts)
