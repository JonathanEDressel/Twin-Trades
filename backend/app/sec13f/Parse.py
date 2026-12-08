"""Parsers for SEC Form 13F filings (pure functions, no I/O).

Everything downloaded from EDGAR is untrusted input. The XML parsers (`_parse_info_table`,
`_parse_primary_doc`) run in a separate process through `app.congress.Isolated.run`, use
defusedxml with DTDs refused, cap the number of rows, and clean every field. A row that
fails a check is dropped, not guessed at.
"""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from app.congress.Common import SourceError, clean_text

MAX_INFO_TABLE_BYTES = 20 * 1024 * 1024
MAX_PRIMARY_DOC_BYTES = 2 * 1024 * 1024
MAX_ROWS = 20_000
MAX_VALUE = Decimal("1e15")   # no single 13F line is worth a quadrillion dollars

_CUSIP_RE = re.compile(r"^[0-9A-Z*@#]{8}[0-9]$")
_CUSIP_CHARS = {**{str(d): d for d in range(10)}, **{chr(65 + i): 10 + i for i in range(26)},
                "*": 36, "@": 37, "#": 38}

# titleOfClass words that mean the line isn't common stock (or an ETF share).
_NON_EQUITY_RE = re.compile(
    r"\b(NOTES?|DEBT|DEB|DEBS|BONDS?|PFD|PREF|PREFERRED|PRF|WTS?|WARRANTS?|RIGHTS?|RTS|CONV|CV|SDCV|"
    r"CALL|PUT|OPTIONS?)\b"
)


def valid_cusip(value: str) -> bool:
    """A 9-character CUSIP with a correct check digit."""
    if not _CUSIP_RE.match(value or ""):
        return False
    total = 0
    for i, ch in enumerate(value[:8]):
        v = _CUSIP_CHARS[ch]
        if i % 2 == 1:
            v *= 2
        total += v // 10 + v % 10
    return (10 - total % 10) % 10 == int(value[8])


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1] if isinstance(tag, str) else ""


def _child_text(el, name: str) -> str:
    for child in el:
        if _local(child.tag) == name:
            return (child.text or "").strip()
    return ""


def _find(el, name: str):
    for node in el.iter():
        if _local(node.tag) == name:
            return node
    return None


def _decimal(text: str) -> Optional[Decimal]:
    text = (text or "").replace(",", "").strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0 or value > MAX_VALUE:
        return None
    return value


def _xml_root(data: bytes):
    from defusedxml import ElementTree as SafeET
    from defusedxml.common import DefusedXmlException
    from xml.etree.ElementTree import ParseError
    try:
        return SafeET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, ParseError) as e:
        raise SourceError(f"The filing's XML couldn't be read ({type(e).__name__})")


def _parse_info_table(data: bytes) -> list[dict]:
    """A 13F information table -> rows. Runs isolated; see module docstring."""
    if len(data) > MAX_INFO_TABLE_BYTES:
        raise SourceError("The information table is too large")
    root = _xml_root(data)
    if _local(root.tag) != "informationTable":
        raise SourceError("Not a 13F information table")
    rows = []
    for entry in root:
        if _local(entry.tag) != "infoTable":
            continue
        if len(rows) >= MAX_ROWS:
            raise SourceError(f"The information table has more than {MAX_ROWS:,} rows")
        cusip = _child_text(entry, "cusip").upper()
        value = _decimal(_child_text(entry, "value"))
        amounts = _find(entry, "shrsOrPrnAmt")
        shares = _decimal(_child_text(amounts, "sshPrnamt")) if amounts is not None else None
        share_type = (_child_text(amounts, "sshPrnamtType") if amounts is not None else "").upper()
        if not valid_cusip(cusip) or value is None:
            continue
        put_call = _child_text(entry, "putCall").capitalize()
        rows.append({
            "cusip": cusip,
            "issuer": clean_text(_child_text(entry, "nameOfIssuer"), 200),
            "title_class": clean_text(_child_text(entry, "titleOfClass"), 60),
            "value": str(value),
            "shares": str(shares) if shares is not None else None,
            "share_type": share_type if share_type in ("SH", "PRN") else None,
            "put_call": put_call if put_call in ("Put", "Call") else None,
        })
    return rows


def _date(text: str) -> Optional[str]:
    text = (text or "").strip()
    for fmt in ("%m-%d-%Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_primary_doc(data: bytes) -> dict:
    """A 13F cover page -> {name, period, report_type, is_amendment, amendment_type}. Runs isolated."""
    if len(data) > MAX_PRIMARY_DOC_BYTES:
        raise SourceError("The filing's cover page is too large")
    root = _xml_root(data)
    if _local(root.tag) != "edgarSubmission":
        raise SourceError("Not a 13F cover page")
    cover = _find(root, "coverPage")
    if cover is None:
        raise SourceError("The 13F cover page is missing")
    manager = _find(cover, "filingManager")
    amendment = _find(cover, "amendmentInfo")
    amendment_type = (_child_text(amendment, "amendmentType").upper() if amendment is not None else "") or None
    return {
        "name": clean_text(_child_text(manager, "name") if manager is not None else "", 150) or None,
        "period": _date(_child_text(cover, "reportCalendarOrQuarter")),
        "report_type": clean_text(_child_text(cover, "reportType"), 40).upper() or None,
        "is_amendment": _child_text(cover, "isAmendment").lower() == "true",
        "amendment_type": amendment_type if amendment_type in ("RESTATEMENT", "NEW HOLDINGS") else None,
    }


def is_common_equity(row: dict) -> bool:
    """Shares of stock (or an ETF), not an option, a bond or a preferred/warrant line."""
    if row.get("put_call"):
        return False
    if row.get("share_type") and row["share_type"] != "SH":
        return False
    title = (row.get("title_class") or "").upper()
    return "*W" not in title and not _NON_EQUITY_RE.search(title)   # "*W EXP ..." is a warrant


def pick_filings(filings: list[dict]) -> list[dict]:
    """Which stored filings make up one period's holdings.

    The newest original or RESTATEMENT amendment is the base; NEW HOLDINGS amendments filed
    after it add to it. Older filings are superseded. `filings` are one period's parsed
    filings: {accession, filed_date, is_amendment, amendment_type}."""
    ordered = sorted(filings, key=lambda f: (f.get("filed_date") or "", f["accession"]))
    bases = [f for f in ordered if not f.get("is_amendment") or f.get("amendment_type") == "RESTATEMENT"]
    if not bases:
        return []
    base = bases[-1]
    after = ordered[ordered.index(base) + 1:]
    return [base] + [f for f in after if f.get("is_amendment") and f.get("amendment_type") == "NEW HOLDINGS"]


def days_between(start: Optional[str], end: Optional[str]) -> Optional[int]:
    try:
        return (date.fromisoformat(end) - date.fromisoformat(start)).days
    except (TypeError, ValueError):
        return None
