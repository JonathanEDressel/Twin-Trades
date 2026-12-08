"""SEC EDGAR and OpenFIGI clients for 13F trackers (synchronous; call from a worker thread).

SEC fair-access rules: every request carries a User-Agent naming the requester with a
contact email, and stays under 10 requests a second (we wait 0.15 s between requests).
Requests go only to the hosts in ALLOWED_HOSTS, over https. Downloaded XML is parsed in a
separate process (app/congress/Isolated.py).
"""
import json
import re
from typing import Optional
from urllib.parse import urlparse

from app.congress import Isolated
from app.congress.Common import PoliteSession, SourceError, clean_text, clean_ticker
from app.sec13f.Parse import MAX_INFO_TABLE_BYTES, MAX_PRIMARY_DOC_BYTES

ALLOWED_HOSTS = {"data.sec.gov", "www.sec.gov", "api.openfigi.com"}
EDGAR_GAP_SECONDS = 0.15
FORMS = ("13F-HR", "13F-HR/A")
MAX_SUBMISSIONS_BYTES = 8 * 1024 * 1024
MAX_INDEX_BYTES = 512 * 1024
MAX_FIGI_BYTES = 4 * 1024 * 1024

_ACCESSION_RE = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_DOC_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,100}\.xml$")
_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")


def valid_user_agent(value: str) -> bool:
    return bool(value and _EMAIL_RE.search(value) and len(value) <= 200)


def parse_cik(value) -> int:
    """A CIK as an int (1 to 10 digits), or ValueError."""
    text = str(value or "").strip().lstrip("0")
    if not text.isdigit() or len(text) > 10:
        raise ValueError("A CIK is 1 to 10 digits")
    return int(text)


def _check_url(url: str) -> None:
    parts = urlparse(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise SourceError("Refusing a request outside SEC EDGAR / OpenFIGI")


def _json(response, what: str):
    if response.status_code != 200:
        raise SourceError(f"{what} returned {response.status_code}")
    try:
        return json.loads(response.content)
    except ValueError:
        raise SourceError(f"{what} wasn't valid JSON")


class EdgarClient:

    def __init__(self, user_agent: str, http: Optional[PoliteSession] = None):
        if not valid_user_agent(user_agent):
            raise SourceError("SEC_USER_AGENT must name the requester and include a contact email")
        self.http = http or PoliteSession(gap=EDGAR_GAP_SECONDS)
        self.http.session.headers["User-Agent"] = user_agent
        self.http.session.headers["Accept-Encoding"] = "gzip, deflate"

    def _get(self, url: str, max_bytes: int):
        _check_url(url)
        return self.http.get(url, max_bytes=max_bytes)

    def submissions(self, cik: int) -> dict:
        """{'name', 'filings': [{accession, form, filed_date, period, primary_doc}]} for 13F forms only."""
        data = _json(self._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", MAX_SUBMISSIONS_BYTES),
                     "SEC EDGAR")
        recent = ((data.get("filings") or {}).get("recent") or {}) if isinstance(data, dict) else {}
        columns = [recent.get(k) or [] for k in ("accessionNumber", "form", "filingDate", "reportDate")]
        filings = []
        for accession, form, filed, period in zip(*columns):
            if form in FORMS and isinstance(accession, str) and _ACCESSION_RE.match(accession):
                filings.append({"accession": accession, "form": form,
                                "filed_date": filed if isinstance(filed, str) else None,
                                "period": period if isinstance(period, str) and period else None})
        return {"name": clean_text(str(data.get("name") or ""), 150) if isinstance(data, dict) else "",
                "filings": filings}

    def _folder(self, cik: int, accession: str) -> str:
        if not _ACCESSION_RE.match(accession):
            raise SourceError("Bad accession number")
        return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"

    def documents(self, cik: int, accession: str) -> list[tuple[str, int]]:
        """The filing's XML documents as (name, size), largest first."""
        data = _json(self._get(f"{self._folder(cik, accession)}/index.json", MAX_INDEX_BYTES), "SEC EDGAR")
        items = ((data.get("directory") or {}).get("item") or []) if isinstance(data, dict) else []
        out = []
        for item in items:
            name = item.get("name") if isinstance(item, dict) else None
            if isinstance(name, str) and _DOC_RE.match(name):
                size = item.get("size")
                out.append((name, int(size) if str(size).isdigit() else 0))
        return sorted(out, key=lambda x: -x[1])

    def _xml(self, cik: int, accession: str, name: str, max_bytes: int) -> bytes:
        if not _DOC_RE.match(name):
            raise SourceError("Bad document name")
        response = self._get(f"{self._folder(cik, accession)}/{name}", max_bytes)
        if response.status_code != 200:
            raise SourceError(f"SEC EDGAR returned {response.status_code}")
        return response.content

    def filing(self, cik: int, accession: str) -> dict:
        """{'cover': {...}, 'rows': [...]} for one 13F filing. A notice (no holdings) has no rows."""
        docs = self.documents(cik, accession)
        names = [n for n, _ in docs]
        if "primary_doc.xml" not in names:
            raise SourceError("The filing has no 13F cover page")
        cover = Isolated.run("sec13f_primary_doc",
                             self._xml(cik, accession, "primary_doc.xml", MAX_PRIMARY_DOC_BYTES))
        if "NOTICE" in (cover.get("report_type") or ""):
            return {"cover": cover, "rows": []}
        for name in [n for n in names if n != "primary_doc.xml"][:3]:
            try:
                rows = Isolated.run("sec13f_info_table", self._xml(cik, accession, name, MAX_INFO_TABLE_BYTES))
            except SourceError as e:
                if "Not a 13F information table" in str(e):
                    continue
                raise
            return {"cover": cover, "rows": rows}
        raise SourceError("The filing has no information table")


class FigiClient:
    """CUSIP -> ticker through OpenFIGI. With a key: 100 CUSIPs a request, 25 requests per
    6 seconds; without: 10 a request, 25 a minute."""

    URL = "https://api.openfigi.com/v3/mapping"

    def __init__(self, api_key: str = "", http: Optional[PoliteSession] = None):
        self.batch = 100 if api_key else 10
        self.http = http or PoliteSession(gap=0.3 if api_key else 2.6)
        if api_key:
            self.http.session.headers["X-OPENFIGI-APIKEY"] = api_key

    def map_cusips(self, cusips: list[str]) -> dict[str, Optional[dict]]:
        """{cusip: {'ticker', 'name', 'security_type'} or None when OpenFIGI has no US listing}."""
        _check_url(self.URL)
        out: dict[str, Optional[dict]] = {}
        for i in range(0, len(cusips), self.batch):
            chunk = cusips[i:i + self.batch]
            jobs = [{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in chunk]
            results = _json(self.http.post(self.URL, json=jobs, max_bytes=MAX_FIGI_BYTES), "OpenFIGI")
            if not isinstance(results, list) or len(results) != len(chunk):
                raise SourceError("OpenFIGI returned an unexpected response")
            for cusip, result in zip(chunk, results):
                out[cusip] = _pick_listing(result)
        return out


def _pick_listing(result) -> Optional[dict]:
    data = result.get("data") if isinstance(result, dict) else None
    if not isinstance(data, list):
        return None
    for item in data:
        if not isinstance(item, dict):
            continue
        ticker = clean_ticker(item.get("ticker"))
        if ticker and item.get("marketSector") in (None, "Equity"):
            return {"ticker": ticker, "name": clean_text(str(item.get("name") or ""), 200),
                    "security_type": clean_text(str(item.get("securityType") or ""), 40) or None}
    return None
