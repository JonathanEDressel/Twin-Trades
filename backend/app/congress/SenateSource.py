"""Senate periodic transaction reports from efdsearch.senate.gov.

The site asks every visitor to accept the prohibitions in 5 U.S.C. app. 105(c) before
searching. TwinTrades only runs this source after a user has accepted that statement
themselves in the app (see CongressController.senate_terms).

Electronic reports are HTML tables; paper reports are scanned images and are recorded as
unparseable.
"""
import re
from datetime import date
from html.parser import HTMLParser
from typing import List, Optional

from app.congress.Common import PoliteSession, SourceError, clean_name, clean_ticker, parse_amount, parse_date

BASE = 'https://efdsearch.senate.gov'
PTR_REPORT_TYPE = '11'
ANNUAL_REPORT_TYPE = '7'
PAGE_SIZE = 100

TX_TYPES = {'purchase': 'buy', 'sale (full)': 'sell_full', 'sale (partial)': 'sell_partial', 'sale': 'sell_full',
            'exchange': 'exchange'}
OWNERS = {'self': 'self', 'spouse': 'SP', 'joint': 'JT', 'child': 'DC', 'dependent child': 'DC'}

_LINK_RE = re.compile(r'href="(/search/view/(ptr|paper|annual)/([0-9a-fA-F-]+)/?)"')
_YEAR_RE = re.compile(r'(?:CY|Calendar Year|for)\s*(20\d{2})', re.I)


class _Tables(HTMLParser):
    """Collects every table as a list of rows of cell text."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: List[List[List[str]]] = []
        self._depth = 0
        self._row: Optional[List[str]] = None
        self._cell: Optional[List[str]] = None

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            self._depth += 1
            self.tables.append([])
        elif tag == 'tr' and self._depth:
            self._row = []
        elif tag in ('td', 'th') and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self._cell is not None and self._row is not None:
            self._row.append(' '.join(''.join(self._cell).split()))
            self._cell = None
        elif tag == 'tr' and self._row is not None:
            if self._row and self.tables:
                self.tables[-1].append(self._row)
            self._row = None
        elif tag == 'table' and self._depth:
            self._depth -= 1

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def parse_ptr_html(html: str) -> List[dict]:
    """Transaction rows from an electronic Senate PTR page."""
    parser = _Tables()
    parser.feed(html)
    for table in parser.tables:
        if not table:
            continue
        header = [h.lower() for h in table[0]]
        if not any('transaction date' in h for h in header) or not any('ticker' in h for h in header):
            continue

        def col(name):
            return next((i for i, h in enumerate(header) if name in h), None)

        i_date, i_owner, i_ticker = col('transaction date'), col('owner'), col('ticker')
        i_name, i_atype, i_type, i_amount = col('asset name'), col('asset type'), col('type'), col('amount')
        i_comment = col('comment')
        # 'type' also matches 'asset type'; take the bare "Type" column.
        i_type = next((i for i, h in enumerate(header) if h == 'type'), i_type)
        rows = []
        for row_no, cells in enumerate(table[1:]):
            def cell(i):
                return cells[i] if i is not None and i < len(cells) else ''
            tx = TX_TYPES.get(cell(i_type).lower())
            if not tx:
                continue
            low, high = parse_amount(cell(i_amount))
            asset_type = cell(i_atype)
            # Options keep the underlying's ticker, typed OP like the House's [OP]: estimates count
            # calls as exposure to the underlying (helper/CongressAllocation.py).
            kind = 'ST' if asset_type.lower() == 'stock' else 'OP' if 'option' in asset_type.lower() else (asset_type[:12] or None)
            comment = cell(i_comment).strip()
            rows.append({
                'row_no': row_no,
                'owner': OWNERS.get(cell(i_owner).lower(), 'self'),
                'asset_name': cell(i_name)[:200],
                'ticker': clean_ticker(cell(i_ticker)) if kind in ('ST', 'OP') else None,
                'asset_type': kind,
                'tx_type': tx,
                'tx_date': parse_date(cell(i_date)),
                'disclosed_date': None,
                'amount_low': low,
                'amount_high': high,
                'description': None if comment in ('', '--') else comment,
            })
        return rows
    return []


def parse_report_rows(rows: list) -> List[dict]:
    """Filings from the search API's rows: [first, last, filer, link html, date received]."""
    filings = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 5:
            continue
        m = _LINK_RE.search(str(row[3]))
        if not m:
            continue
        year = _YEAR_RE.search(re.sub(r'<[^>]+>', ' ', str(row[3])))
        filings.append({
            'source_id': m.group(3),
            'path': m.group(1),
            'first': clean_name(str(row[0])),
            'last': clean_name(str(row[1])),
            'state': None,
            'filed_date': parse_date(str(row[4]).strip()),
            'electronic': m.group(2) in ('ptr', 'annual'),
            'year': int(year.group(1)) if year else None,
        })
    return filings


class SenateSource:
    name = 'senate'
    # Bump when the parser changes, so filings that came out empty are fetched again.
    # 2: options keep their ticker (typed OP) and the comment is kept as the description.
    parser_version = 2
    reparse_parsed = True   # see HouseSource

    def __init__(self, session: Optional[PoliteSession] = None):
        self.http = session or PoliteSession()
        self._agreed = False

    def _accept_terms(self) -> None:
        """Submit the agreement a user accepted in the app (see module docstring)."""
        if self._agreed:
            return
        home = self.http.get(f'{BASE}/search/home/')
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', home.text)
        if home.status_code != 200 or not token:
            raise SourceError("Senate search page changed; couldn't find its agreement form")
        response = self.http.post(f'{BASE}/search/home/',
                                  data={'prohibition_agreement': '1', 'csrfmiddlewaretoken': token.group(1)},
                                  headers={'Referer': f'{BASE}/search/home/'})
        if response.status_code != 200:
            raise SourceError(f"Senate agreement returned {response.status_code}")
        self._agreed = True

    report_type = PTR_REPORT_TYPE

    def list_filings_since(self, start: date) -> List[dict]:
        self._accept_terms()
        filings: List[dict] = []
        offset = 0
        while True:
            form = {
                'start': str(offset), 'length': str(PAGE_SIZE), 'draw': '1',
                'report_types': f'[{self.report_type}]', 'filer_types': '[]',
                'submitted_start_date': start.strftime('%m/%d/%Y 00:00:00'), 'submitted_end_date': '',
                'candidate_state': '', 'senator_state': '', 'office_id': '', 'first_name': '', 'last_name': '',
                'order[0][column]': '4', 'order[0][dir]': 'desc',
            }
            response = self.http.post(f'{BASE}/search/report/data/', data=form, headers={
                'Referer': f'{BASE}/search/', 'X-CSRFToken': self.http.session.cookies.get('csrftoken') or ''})
            if response.status_code != 200:
                raise SourceError(f"Senate search returned {response.status_code}")
            try:
                payload = response.json()
            except ValueError:
                raise SourceError("Senate search didn't return data (the site may have changed)")
            rows = payload.get('data') or []
            filings += parse_report_rows(rows)
            offset += len(rows)
            if not rows or offset >= int(payload.get('recordsFiltered') or payload.get('recordsTotal') or 0):
                break
        return filings

    def filing_url(self, filing: dict) -> str:
        return BASE + filing['path'] if filing.get('path') else f"{BASE}/search/view/ptr/{filing['source_id']}/"

    def fetch_trades(self, filing: dict) -> List[dict]:
        if not filing.get('electronic'):
            return []
        self._accept_terms()
        response = self.http.get(self.filing_url(filing))
        if response.status_code != 200:
            raise SourceError(f"Senate PTR {filing['source_id']} returned {response.status_code}")
        rows = parse_ptr_html(response.text)
        for row in rows:
            row['disclosed_date'] = filing.get('filed_date')
        return rows


# ── Annual reports (layout as documented for efdsearch.senate.gov; not yet checked against a live page) ──

_TICKER_IN_ASSET_RE = re.compile(r'(?:\(|Ticker:\s*)([A-Z][A-Z0-9.\-]{0,6})\)?')
ASSET_TYPES = {'stock': 'ST', 'mutual fund': 'MF', 'exchange traded fund': 'EF', 'etf': 'EF',
               'corporate bond': 'CS', 'government security': 'GS', 'municipal security': 'GS'}


def _annual_asset_type(text: str) -> Optional[str]:
    t = text.strip().lower()
    if 'option' in t:
        return 'OP'
    for key, code in ASSET_TYPES.items():
        if t.startswith(key):
            return code
    return text.strip()[:12] or None


def parse_annual_html(html: str) -> dict:
    """{'year', 'holdings'} from an electronic Senate annual report: the "Part 3. Assets" table
    (columns #, Asset, Asset Type, Owner, Value, Income Type, Income)."""
    from app.congress.HouseAnnualSource import parse_value
    year = _YEAR_RE.search(re.sub(r'<[^>]+>', ' ', html[:20000]))
    parser = _Tables()
    parser.feed(html)
    holdings: List[dict] = []
    for table in parser.tables:
        if not table:
            continue
        header = [h.strip().lower() for h in table[0]]
        if not ('asset' in header and 'value' in header and any('owner' in h for h in header)):
            continue

        def col(name):
            return next((i for i, h in enumerate(header) if h == name), None)

        i_asset, i_type, i_owner, i_value = col('asset'), col('asset type'), col('owner'), col('value')
        for cells in table[1:]:
            def cell(i):
                return ' '.join(cells[i].split()) if i is not None and i < len(cells) else ''
            asset = cell(i_asset)
            if not asset:
                continue
            kind = _annual_asset_type(cell(i_type))
            ticker = _TICKER_IN_ASSET_RE.search(asset)
            low, high = parse_value(cell(i_value))
            holdings.append({
                'owner': OWNERS.get(cell(i_owner).lower(), 'self'),
                'asset_name': _TICKER_IN_ASSET_RE.sub('', asset).strip(' ,-')[:200],
                'ticker': clean_ticker(ticker.group(1)) if ticker and kind in ('ST', 'EF', 'OP', 'MF') else None,
                'asset_type': kind,
                'value_low': low,
                'value_high': high,
                # A Senate option's call/put is in its name ("Apple Inc. call option").
                'description': asset if kind == 'OP' else None,
            })
    return {'year': int(year.group(1)) if year else None, 'holdings': holdings}


class SenateAnnualSource(SenateSource):
    """Senate annual reports, stored as holdings snapshots (see congress/HouseAnnualSource.py)."""
    name = 'senate_annual'
    kind = 'holdings'
    parser_version = 1
    reparse_parsed = False
    report_type = ANNUAL_REPORT_TYPE

    def filing_url(self, filing: dict) -> str:
        return BASE + filing['path'] if filing.get('path') else f"{BASE}/search/view/annual/{filing['source_id']}/"

    def fetch_holdings(self, filing: dict) -> dict:
        if not filing.get('electronic'):
            return {'year': filing.get('year'), 'holdings': []}
        self._accept_terms()
        response = self.http.get(self.filing_url(filing))
        if response.status_code != 200:
            raise SourceError(f"Senate annual report {filing['source_id']} returned {response.status_code}")
        parsed = parse_annual_html(response.text)
        parsed['year'] = parsed['year'] or filing.get('year')
        return parsed

