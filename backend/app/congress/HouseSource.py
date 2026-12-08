"""House of Representatives periodic transaction reports (PTRs).

The Clerk publishes a yearly ZIP with an XML index of every filing. Trade reports
(FilingType 'P') link to a PDF. Electronic filings (DocID starting with 2) have a text
layer we can parse; scanned paper filings don't, and are recorded as unparseable.
"""
import io
import re
import time
import zipfile
from datetime import date
from typing import List, Optional

from app.congress.Common import (MAX_PDF_BYTES, MAX_ZIP_BYTES, PoliteSession, SourceError, clean_name, clean_ticker,
                             parse_amount, parse_date)

INDEX_URL = 'https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{year}FD.zip'
PTR_URL = 'https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{year}/{doc_id}.pdf'

TX_TYPES = {'P': 'buy', 'S': 'sell_full', 'S (partial)': 'sell_partial', 'E': 'exchange'}
# The yearly index XML inside the ZIP, and how many PDF pages are read from one filing.
MAX_XML_BYTES = 50 * 1024 * 1024
MAX_PDF_PAGES = 50
# A downloaded yearly index is reused this long (trade and annual reports read the same one).
INDEX_CACHE_SECONDS = 15 * 60
_index_cache: dict = {}

# One transaction row: type, transaction date, notification date, amount (which may wrap lines).
# Usually it starts a line, but at a page break it can follow the first part of the asset name.
_ROW_RE = re.compile(
    r'(?:(?<=\n)|(?<= )|^)(?P<type>S \(partial\)|P|S|E)[ \t]+'
    r'(?P<tx>\d{2}/\d{2}/\d{4})[ \t]*(?P<notified>\d{2}/\d{2}/\d{4})[ \t]*'
    r'(?P<amount>(?:Spouse/DC\s+)?Over\s+\$[\d,.]+|\$[\d,.]+(?:[ \t]*-\s*\$[\d,.]+)?)'
)
_TICKER_RE = re.compile(r'\(([A-Za-z0-9.\-/ ]{1,12})\)\s*\[([A-Z]{2,4})\]')
_TYPE_RE = re.compile(r'\[([A-Z]{2,4})\]')
_OWNER_RE = re.compile(r'^(SP|JT|DC)\s+')
# Labelled sub-rows under each transaction. The PDF text layer drops their lowercase
# letters: "F      S     : New" is "Filing Status: New", "S   O : ..." is "Subholding Of".
_LABEL_RE = re.compile(r'^[A-Z](?: {2,}[A-Z]?)+ *(?::|$)|^[A-Z] {2,}')
# Page headers, column headers and footers, which can appear in the middle of a row.
_HEADER_RE = re.compile(
    r'^(?:Filing ID #|ID Owner Asset|Type$|Date Notification|Date$|Amount Cap\.|Gains >|\$200\?|'
    r'Clerk of the House|Name:|Status:|State/District:|\* For the complete|Digitally Signed|'
    r'my knowledge and belief|I CERTIFY)'
)
_HEADER_END_RE = re.compile(r'\$200\?\s*\n')
# A range cut off after its low end ("$50,001 -" at the end of a line). Its high end comes
# later, sometimes after a page header and the asset's type tag ("Stock (TEM) [ST] $100,000").
_DANGLING_DASH_RE = re.compile(r'[ \t]*-[ \t]*(?:\n|$)')
_MONEY_RE = re.compile(r'\$[\d,]+(?:\.\d+)?')


def parse_index(xml_bytes: bytes, types=('P',)) -> List[dict]:
    """parse_index, run in the isolated parser process (app/congress/Isolated.py)."""
    from app.congress import Isolated
    return Isolated.run('parse_index', xml_bytes, tuple(types))


def _parse_index(xml_bytes: bytes, types=('P',)) -> List[dict]:
    """Entries of the given filing types from a yearly {YEAR}FD.xml index: 'P' trade reports by
    default; 'O' and 'A' are annual reports and their amendments (congress/HouseAnnualSource.py)."""
    # The index never has a DTD. Refusing one rules out entity-expansion ("billion laughs")
    # and external-entity tricks from a tampered or impersonated download.
    head = xml_bytes[:4096].upper()
    if b'<!DOCTYPE' in head or b'<!ENTITY' in xml_bytes.upper():
        raise SourceError("The House index has a DTD or entities; refusing to parse it")
    # defusedxml also refuses DTDs, entities and external references on its own.
    from defusedxml import ElementTree as SafeET
    from defusedxml import DefusedXmlException
    try:
        root = SafeET.fromstring(xml_bytes, forbid_dtd=True)
    except (SafeET.ParseError, DefusedXmlException) as e:
        raise SourceError(f"The House index isn't valid XML: {type(e).__name__}")
    filings = []
    for member in root.iter('Member'):
        filing_type = (member.findtext('FilingType') or '').strip()
        if filing_type not in types:
            continue
        doc_id = (member.findtext('DocID') or '').strip()
        if not doc_id.isdigit():
            continue
        filings.append({
            'source_id': doc_id,
            'year': int((member.findtext('Year') or '0').strip() or 0),
            'first': clean_name(member.findtext('First')),
            'last': clean_name(member.findtext('Last')),
            'state_district': (member.findtext('StateDst') or '').strip()[:4],
            'filed_date': parse_date(member.findtext('FilingDate') or ''),
            'filing_type': filing_type,
            # Electronic filings have 8-digit ids starting 2 (trade reports) or 1 (annual reports).
            'electronic': len(doc_id) == 8 and doc_id[0] == ('2' if filing_type == 'P' else '1'),
        })
    return filings


def _lines(block: str) -> List[str]:
    return [line.strip() for line in block.split('\n') if line.strip() and not _HEADER_RE.match(line.strip())]


def _is_description(line: str) -> bool:
    """The "Description:" sub-row ("D           : Purchased 100 call options ...")."""
    return line[:1] == 'D' and ':' in line and bool(_LABEL_RE.match(line))


def _asset_lines(block: str) -> List[str]:
    """The lines of a block that belong to the next asset (after the last labelled sub-row)."""
    keep: List[str] = []
    after_description = False
    for line in _lines(block):
        if _LABEL_RE.match(line):
            keep = []
            after_description = _is_description(line)
            continue
        keep.append(line)
    # A wrapped description line can sit before the asset; the owner code marks the start.
    for i, line in enumerate(keep):
        if _OWNER_RE.match(line):
            return keep[i:]
    # Without an owner code (the member's own asset), the description's wrapped lines run up to
    # the one that ends its sentence ("... an expiration date of" / "1/16/26.").
    if after_description:
        for i, line in enumerate(keep[:-1]):
            if _TYPE_RE.search(line):
                break
            if line.endswith('.'):
                return keep[i + 1:]
    return keep


def _description(block: str) -> Optional[str]:
    """A row's description, from the text after it: the "D: ..." sub-row and the lines it wrapped onto."""
    parts: Optional[List[str]] = None
    for line in _lines(block):
        if _LABEL_RE.match(line):
            if parts is not None:
                break                       # the next sub-row ends it
            if _is_description(line):
                parts = [line.split(':', 1)[1].strip()]
            continue
        if parts is None:
            continue
        if _OWNER_RE.match(line) or _TYPE_RE.search(line) or (parts and parts[-1].endswith('.')):
            break                           # the next asset starts
        parts.append(line)
    text = ' '.join(p for p in (parts or []) if p)
    return text or None


def _continuation(block: str) -> List[str]:
    """Asset-name lines that a page break pushed after their transaction row."""
    tail: List[str] = []
    for line in _lines(block):
        if _LABEL_RE.match(line):
            return tail
        tail.append(line)
    return []


def _take_wrapped_high(block: str):
    """The high end of a range that wrapped away from its low end: the first dollar amount in
    `block` before the row's labelled sub-rows, and `block` without it. (None, block) if none."""
    pos = 0
    for raw in block.split('\n'):
        line = raw.strip()
        if line and _LABEL_RE.match(line):
            break
        if line and not _HEADER_RE.match(line):
            money = _MONEY_RE.search(raw)
            if money:
                return money.group(0), block[:pos + money.start()] + block[pos + money.end():]
        pos += len(raw) + 1
    return None, block


def parse_ptr_text(text: str) -> List[dict]:
    """Transaction rows from the text layer of a House PTR PDF."""
    text = text.replace('\r', '').replace('\x00', ' ')
    header = _HEADER_END_RE.search(text)
    start = header.end() if header else 0
    matches = list(_ROW_RE.finditer(text, start))
    rows = []
    for row_no, m in enumerate(matches):
        lines = _asset_lines(text[start:m.start()])
        start = m.end()
        next_start = matches[row_no + 1].start() if row_no + 1 < len(matches) else len(text)
        tail = text[m.end():next_start]
        amount = m.group('amount')
        if amount.startswith('$') and '-' not in amount:
            dangling = _DANGLING_DASH_RE.match(tail)
            if dangling:
                high, rest = _take_wrapped_high(tail[dangling.end():])
                if high:
                    amount, tail = f'{amount} - {high}', rest
        if not any(_TYPE_RE.search(line) for line in lines):
            lines += _continuation(tail)
        asset_text = ' '.join(lines)
        owner = 'self'
        owner_match = _OWNER_RE.match(asset_text)
        if owner_match:
            owner = owner_match.group(1)
            asset_text = asset_text[owner_match.end():]
        tickers = _TICKER_RE.findall(asset_text)
        types = _TYPE_RE.findall(asset_text)
        ticker = clean_ticker(tickers[-1][0].replace(' ', '')) if tickers else None
        asset_type = types[-1] if types else None
        name = _TYPE_RE.sub('', asset_text)
        if tickers:
            name = name.replace(f'({tickers[-1][0]})', '')
        low, high = parse_amount(amount)
        rows.append({
            'row_no': row_no,
            'owner': owner,
            'asset_name': ' '.join(name.split())[:200],
            'ticker': ticker,
            'asset_type': asset_type,
            'tx_type': TX_TYPES[m.group('type')],
            'tx_date': parse_date(m.group('tx')),
            'disclosed_date': parse_date(m.group('notified')),
            'amount_low': low,
            'amount_high': high,
            'description': _description(tail),
        })
    return rows


def with_filed_date(rows: List[dict], filed_date: Optional[str]) -> List[dict]:
    """A PTR row's "Notification Date" is when the member learned of the trade, not when the
    public could see it; that's the filing date in the Clerk's index, often weeks later.
    Disclosure dates drive the simulated performance (trades happen the day after), so using
    the notification date let it act on trades nobody could have seen yet."""
    for row in rows:
        if filed_date and (row.get('disclosed_date') or '') < filed_date:
            row['disclosed_date'] = filed_date
    return rows


def pdf_text(pdf_bytes: bytes, max_pages: Optional[int] = None) -> str:
    """The text of a PDF, extracted in the isolated parser process."""
    from app.congress import Isolated
    # The limit is settled here, in the parent, and passed down explicitly.
    return Isolated.run('pdf_text', pdf_bytes, max_pages or MAX_PDF_PAGES)


def _pdf_text(pdf_bytes: bytes, max_pages: Optional[int] = None) -> str:
    from pypdf import PdfReader
    limit = max_pages or MAX_PDF_PAGES
    reader = PdfReader(io.BytesIO(pdf_bytes))
    if len(reader.pages) > limit:
        raise SourceError(f"The filing has {len(reader.pages)} pages; reading at most {limit}")
    return '\n'.join(page.extract_text() or '' for page in reader.pages)


def parse_header(text: str) -> dict:
    name = re.search(r'Name:\s*(.+)', text)
    state = re.search(r'State/District:\s*([A-Z]{2}\d{0,2})', text)
    return {'name': name.group(1).strip() if name else None, 'state_district': state.group(1) if state else None}


class HouseSource:
    name = 'house'
    # Bump when the parser changes, so filings that came out empty are fetched again.
    # 2: trade descriptions (option call/put), wrapped amounts across page headers.
    parser_version = 2
    # Parsed filings from older parser versions are fetched again too (they hold trades the
    # new parser reads differently), newest first, in the background.
    reparse_parsed = True

    def __init__(self, session: Optional[PoliteSession] = None):
        self.http = session or PoliteSession()

    def list_filings(self, year: int) -> List[dict]:
        return self.list_index(year, ('P',))

    def list_index(self, year: int, types) -> List[dict]:
        xml_bytes = self._index_xml(year)
        return parse_index(xml_bytes, types) if xml_bytes else []

    def _index_xml(self, year: int) -> Optional[bytes]:
        """The year's index XML; trade and annual reports both read it, so one fetch run downloads
        it once (kept for INDEX_CACHE_SECONDS)."""
        cached = _index_cache.get(year)
        if cached and time.monotonic() - cached[0] < INDEX_CACHE_SECONDS:
            return cached[1]
        xml_bytes = self._download_index(year)
        _index_cache[year] = (time.monotonic(), xml_bytes)
        return xml_bytes

    def _download_index(self, year: int) -> Optional[bytes]:
        response = self.http.get(INDEX_URL.format(year=year), max_bytes=MAX_ZIP_BYTES)
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise SourceError(f"House index {year} returned {response.status_code}")
        try:
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                xml_name = next((n for n in archive.namelist() if n.lower().endswith('.xml')), None)
                if not xml_name:
                    raise SourceError(f"House index {year} has no XML file")
                # Check both the declared size and what actually comes out (a ZIP can lie).
                if archive.getinfo(xml_name).file_size > MAX_XML_BYTES:
                    raise SourceError(f"House index {year} is too large to read")
                with archive.open(xml_name) as entry:
                    xml_bytes = entry.read(MAX_XML_BYTES + 1)
                if len(xml_bytes) > MAX_XML_BYTES:
                    raise SourceError(f"House index {year} is too large to read")
                return xml_bytes
        except zipfile.BadZipFile:
            raise SourceError(f"House index {year} isn't a ZIP file")

    def list_filings_since(self, start: date) -> List[dict]:
        filings = []
        for year in range(start.year, date.today().year + 1):
            filings += self.list_filings(year)
        return filings

    def filing_url(self, filing: dict) -> str:
        return PTR_URL.format(year=filing['year'], doc_id=filing['source_id'])

    def fetch_trades(self, filing: dict) -> List[dict]:
        """Rows of one filing. Empty list for a scanned filing with no text layer."""
        if not filing.get('electronic'):
            return []
        response = self.http.get(self.filing_url(filing), max_bytes=MAX_PDF_BYTES)
        if response.status_code != 200:
            raise SourceError(f"House PTR {filing['source_id']} returned {response.status_code}")
        return with_filed_date(parse_ptr_text(pdf_text(response.content)), filing.get('filed_date'))
