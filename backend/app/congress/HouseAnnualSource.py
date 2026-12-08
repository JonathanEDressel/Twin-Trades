"""House annual financial disclosure reports: what a member held at the end of a year.

PTRs only show trades, so an estimate built from them can't see anything bought before the
look-back window. The annual report's Schedule A lists every asset with a value range as of
December 31. An estimate starts from the latest one and applies only the trades after it
(helper/CongressAllocation.py).

The yearly index (the same ZIP as for PTRs) lists annual reports as FilingType 'O' (and 'A'
for amended ones). Electronic reports have a text layer; scanned paper ones don't.
"""
import re
from typing import List, Optional, Tuple

from app.congress.Common import MAX_PDF_BYTES, PoliteSession, SourceError, clean_ticker, parse_date
from app.congress.HouseSource import _HEADER_RE, _LABEL_RE, pdf_text

ANNUAL_URL = 'https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{year}/{doc_id}.pdf'
ANNUAL_TYPES = ('O', 'A')    # original annual report, amendment

# Asset values in Schedule A use the STOCK Act bands plus $1 - $1,000.
VALUE_BANDS = {
    (1, 1000), (1001, 15000), (15001, 50000), (50001, 100000), (100001, 250000), (250001, 500000),
    (500001, 1000000), (1000001, 5000000), (5000001, 25000000), (25000001, 50000000),
}
_MONEY = r'\$[\d,]+'
_VALUE = rf'(?:None|Undetermined|(?:Spouse/DC\s+)?Over\s+{_MONEY}|{_MONEY}(?:[ \t]*-\s*{_MONEY})?)'
# One Schedule A row, from its type tag: "[ST] SP $5,000,001 -\n$25,000,000".
_ROW_RE = re.compile(rf'\[(?P<type>[A-Z0-9]{{2,4}})\][ \t]*\n?[ \t]*(?:(?P<owner>SP|JT|DC)[ \t]+)?(?P<value>{_VALUE})')
_SCHEDULE_RE = re.compile(r'^S {2,}(?P<letter>[A-Z]):', re.M)
_COLUMN_HEADER_RE = re.compile(r'^(?:Asset Owner Value of Asset|\$1,000\?$|\* For the complete|Filing ID #)')
_INCOME_RE = re.compile(rf'\bNone\b|{_MONEY}|Over\s+{_MONEY}')
_TICKER_AT_END_RE = re.compile(r'\(([A-Za-z0-9.\-/ ]{1,12})\)\s*$')
_FILING_YEAR_RE = re.compile(r'Filing Year:\s*(\d{4})')
WRAP_WIDTH = 100
# At a page break a row's owner and value cells can stay before the break while its asset name
# moves after it: "Account # 3 ⇒ JT None Capital Gains $2,501 -" / (page header) /
# "Akamai Technologies, Inc. (AKAM) [ST] $5,000". What follows the tag is then the tail of the
# income column, and the row's real cells are on that earlier line.
_PUSHED_RE = re.compile(rf'^(?P<prefix>.*?)\s*(?P<owner>SP|JT|DC)\s+(?P<value>None|Undetermined|{_MONEY}\s*-\s*{_MONEY}|{_MONEY}\s*-?)(?=\s|$)', re.M)
# Annual reports list every asset; a big portfolio runs to dozens of pages (PTRs are capped at 50).
MAX_ANNUAL_PAGES = 300


def parse_value(text: str) -> Tuple[Optional[float], Optional[float]]:
    """A Schedule A value range -> (low, high); open-ended 'Over' -> (low, None); None/unknown -> (None, None)."""
    text = ' '.join(text.split())
    m = re.fullmatch(rf'({_MONEY})\s*-\s*({_MONEY})', text)
    if m:
        low, high = (int(re.sub(r'[^\d]', '', g)) for g in m.groups())
        return (float(low), float(high)) if (low, high) in VALUE_BANDS else (None, None)
    m = re.fullmatch(rf'(?:Spouse/DC\s+)?Over\s+({_MONEY})', text)
    if m:
        return float(int(re.sub(r'[^\d]', '', m.group(1))) + 1), None
    return None, None


def _schedule_a(text: str) -> str:
    """The text of Schedule A (assets), without page and column headers."""
    starts = {m.group('letter'): m for m in _SCHEDULE_RE.finditer(text)}
    if 'A' not in starts:
        return ''
    start = text.index('\n', starts['A'].end()) + 1 if '\n' in text[starts['A'].end():] else starts['A'].end()
    later = [m.start() for letter, m in starts.items() if m.start() > starts['A'].start()]
    end = min(later) if later else len(text)
    lines = [line for line in text[start:end].split('\n')
             if line.strip() and not _COLUMN_HEADER_RE.match(line.strip()) and not _HEADER_RE.match(line.strip())]
    return '\n'.join(lines)


def _split_tail(lines: List[str]) -> Tuple[Optional[str], List[str]]:
    """The lines between two rows: the earlier row's income columns and labelled sub-rows, then
    the next asset's name. Returns (the earlier row's description, the next asset's lines)."""
    lines = [line.strip() for line in lines if line.strip()]
    description: Optional[List[str]] = None
    wrapping = False
    tail_end = -1
    for i, line in enumerate(lines):
        if _LABEL_RE.match(line):
            tail_end = i
            if line[:1] == 'D' and ':' in line:
                description = [line.split(':', 1)[1].strip()]
                wrapping = _wraps(line)
            else:
                wrapping = False          # Location and other sub-rows are one line
            continue
        if wrapping and description is not None:
            # A description runs on only from a full line that hasn't finished its sentence.
            description.append(line)
            tail_end = i
            wrapping = _wraps(line)
            continue
        wrapping = False
        if _INCOME_RE.search(line):
            tail_end = i
    text = ' '.join(description) if description else None
    return text, lines[tail_end + 1:]


def _wraps(line: str) -> bool:
    """A description line that continues on the next one: it fills the column (about 130
    characters in the text layer) and doesn't end its sentence. A short one ("San Francisco, CA")
    ends there, and the next line is the next asset."""
    return len(line) >= WRAP_WIDTH and not line.rstrip().endswith('.')


def parse_annual_text(text: str) -> dict:
    """{'year': reporting year or None, 'holdings': [{owner, asset_name, ticker, asset_type, value_low,
    value_high, description}]} from the text layer of a House annual report."""
    text = text.replace('\r', '').replace('\x00', ' ')
    year = _FILING_YEAR_RE.search(text)
    section = _schedule_a(text)
    matches = list(_ROW_RE.finditer(section))
    holdings: List[dict] = []
    prev_end = 0
    for m in matches:
        segment = section[prev_end:m.start()]
        description, asset_lines = _split_tail(segment.split('\n'))
        if holdings and description:
            holdings[-1]['description'] = description
        prev_end = m.end()
        owner, value = m.group('owner'), m.group('value')
        prefix = ''
        if value.startswith('$') and '-' not in value:
            pushed = list(_PUSHED_RE.finditer(segment))
            if pushed:
                owner, value, prefix = pushed[-1].group('owner'), pushed[-1].group('value'), pushed[-1].group('prefix')
                asset_lines = [line for line in asset_lines if pushed[-1].group(0).strip() not in line]
        asset = ' '.join([prefix.strip()] + [line.strip() for line in asset_lines]).strip()
        ticker_match = _TICKER_AT_END_RE.search(asset)
        ticker = clean_ticker(ticker_match.group(1).replace(' ', '')) if ticker_match else None
        if ticker_match:
            asset = asset[:ticker_match.start()]
        low, high = parse_value(value)
        holdings.append({
            'owner': owner or 'self',
            'asset_name': ' '.join(asset.split()).strip(' ,')[:200],
            'ticker': ticker,
            'asset_type': m.group('type'),
            'value_low': low,
            'value_high': high,
            'description': None,
        })
    description, _ = _split_tail(section[prev_end:].split('\n') + ['End.'])
    if holdings and description:
        holdings[-1]['description'] = description
    return {'year': int(year.group(1)) if year else None, 'holdings': holdings}


class HouseAnnualSource:
    """Annual reports from the House Clerk, stored as holdings snapshots (congress_holdings)."""
    name = 'house_annual'
    kind = 'holdings'
    parser_version = 1

    def __init__(self, session: Optional[PoliteSession] = None):
        self.http = session or PoliteSession()
        from app.congress.HouseSource import HouseSource
        self._house = HouseSource(self.http)

    def list_filings_since(self, start) -> List[dict]:
        """Annual reports filed on or after `start` (each year's index lists the reports filed that year
        and the year before), newest first. Fetcher keeps only what it needs."""
        from datetime import date
        filings = []
        for year in range(start.year, date.today().year + 1):
            filings += self._house.list_index(year, ANNUAL_TYPES)
        return filings

    def filing_url(self, filing: dict) -> str:
        return ANNUAL_URL.format(year=filing['year'], doc_id=filing['source_id'])

    def fetch_holdings(self, filing: dict) -> dict:
        if not filing.get('electronic'):
            return {'year': filing.get('year'), 'holdings': []}
        response = self.http.get(self.filing_url(filing), max_bytes=MAX_PDF_BYTES)
        if response.status_code != 200:
            raise SourceError(f"House annual report {filing['source_id']} returned {response.status_code}")
        parsed = parse_annual_text(pdf_text(response.content, MAX_ANNUAL_PAGES))
        parsed['year'] = parsed['year'] or filing.get('year')
        return parsed
