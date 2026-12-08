"""13F parsing (plan 2.5): information tables, cover pages, amendments, and hostile input."""
from pathlib import Path

import pytest

from app.congress import Isolated
from app.congress.Common import SourceError
from app.sec13f.Edgar import EdgarClient, FigiClient, _check_url, parse_cik, valid_user_agent
from app.sec13f.Parse import (
    _parse_info_table, _parse_primary_doc, is_common_equity, pick_filings, valid_cusip,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "sec13f"


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


# ── CUSIPs ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cusip", ["037833100", "060505104", "191216100", "78462F103", "02079K305"])
def test_real_cusips_pass_the_check_digit(cusip):
    assert valid_cusip(cusip)


@pytest.mark.parametrize("cusip", ["037833101", "03783310", "0378331000", "", "03783310X", "037833 00"])
def test_bad_cusips_are_refused(cusip):
    assert not valid_cusip(cusip)


# ── Information table ──────────────────────────────────────────────────────

def test_info_table_rows_are_parsed_and_checked():
    rows = _parse_info_table(_fixture("info_table.xml"))
    # Bad check digit and negative value rows are dropped.
    assert [r["cusip"] for r in rows] == ["037833100", "037833100", "060505104", "191216100", "78462F103", "037833AK6"]
    apple = rows[0]
    assert apple["issuer"] == "APPLE INC" and apple["value"] == "60000000000" and apple["share_type"] == "SH"
    assert apple["put_call"] is None
    assert rows[4]["put_call"] == "Put"
    assert rows[5]["share_type"] == "PRN"


def test_only_common_stock_counts():
    rows = _parse_info_table(_fixture("info_table.xml"))
    kept = {r["cusip"] for r in rows if is_common_equity(r)}
    assert kept == {"037833100", "060505104", "191216100"}   # no put, no note
    assert not is_common_equity({"title_class": "PFD SER A", "share_type": "SH"})
    assert not is_common_equity({"title_class": "*W EXP 01/01/203", "share_type": "SH"})
    assert is_common_equity({"title_class": "CL A", "share_type": "SH"})
    assert is_common_equity({"title_class": "SPONSORED ADR", "share_type": None})


def test_prefixed_namespaces_parse_too():
    xml = (b'<ns1:informationTable xmlns:ns1="http://www.sec.gov/edgar/document/thirteenf/informationtable">'
           b'<ns1:infoTable><ns1:nameOfIssuer>APPLE INC</ns1:nameOfIssuer><ns1:titleOfClass>COM</ns1:titleOfClass>'
           b'<ns1:cusip>037833100</ns1:cusip><ns1:value>10</ns1:value><ns1:shrsOrPrnAmt><ns1:sshPrnamt>1</ns1:sshPrnamt>'
           b'<ns1:sshPrnamtType>SH</ns1:sshPrnamtType></ns1:shrsOrPrnAmt></ns1:infoTable></ns1:informationTable>')
    assert [r["cusip"] for r in _parse_info_table(xml)] == ["037833100"]


def test_dtds_and_entities_are_refused():
    bomb = (b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
            b'<informationTable>&lol2;</informationTable>')
    with pytest.raises(SourceError):
        _parse_info_table(bomb)
    external = (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
                b'<informationTable>&e;</informationTable>')
    with pytest.raises(SourceError):
        _parse_info_table(external)


def test_other_documents_are_not_taken_for_an_info_table():
    with pytest.raises(SourceError, match="Not a 13F information table"):
        _parse_info_table(b"<edgarSubmission/>")
    with pytest.raises(SourceError):
        _parse_info_table(b"not xml at all")


def test_row_count_is_capped(monkeypatch):
    import app.sec13f.Parse as Parse
    monkeypatch.setattr(Parse, "MAX_ROWS", 2)
    with pytest.raises(SourceError, match="more than"):
        _parse_info_table(_fixture("info_table.xml"))


def test_free_text_is_cleaned():
    name = b"EVIL\t\n  CORP " + b"X" * 400
    xml = (b'<informationTable><infoTable><nameOfIssuer>' + name + b'</nameOfIssuer>'
           b'<titleOfClass>COM</titleOfClass><cusip>037833100</cusip><value>1</value></infoTable></informationTable>')
    row = _parse_info_table(xml)[0]
    assert row["issuer"].startswith("EVIL CORP X") and len(row["issuer"]) == 200
    with pytest.raises(SourceError):   # control characters aren't valid XML at all
        _parse_info_table(b"<informationTable><infoTable><nameOfIssuer>A\x07</nameOfIssuer></infoTable></informationTable>")


# ── Cover page and amendments ───────────────────────────────────────────────

def test_cover_page_reads_period_and_amendment_type():
    cover = _parse_primary_doc(_fixture("primary_doc_restatement.xml"))
    assert cover == {"name": "Example Capital Management LP", "period": "2026-06-30",
                     "report_type": "13F HOLDINGS REPORT", "is_amendment": True, "amendment_type": "RESTATEMENT"}


def _f(acc, filed, amendment=None):
    return {"accession": acc, "filed_date": filed, "is_amendment": amendment is not None, "amendment_type": amendment}


def test_a_restatement_replaces_the_original():
    chosen = pick_filings([_f("1", "2026-08-14"), _f("2", "2026-09-01", "RESTATEMENT")])
    assert [c["accession"] for c in chosen] == ["2"]


def test_new_holdings_amendments_add_to_the_original():
    chosen = pick_filings([_f("1", "2026-08-14"), _f("2", "2026-09-01", "NEW HOLDINGS")])
    assert [c["accession"] for c in chosen] == ["1", "2"]


def test_a_later_restatement_supersedes_earlier_additions():
    chosen = pick_filings([_f("1", "2026-08-14"), _f("2", "2026-08-20", "NEW HOLDINGS"),
                           _f("3", "2026-09-01", "RESTATEMENT"), _f("4", "2026-09-10", "NEW HOLDINGS")])
    assert [c["accession"] for c in chosen] == ["3", "4"]


def test_amendments_alone_are_not_enough():
    assert pick_filings([_f("2", "2026-09-01", "NEW HOLDINGS")]) == []


# ── Isolation ───────────────────────────────────────────────────────────────

def test_parsers_run_in_the_isolated_child(monkeypatch):
    monkeypatch.setenv("CONGRESS_ISOLATE_PARSERS", "1")
    rows = Isolated.run("sec13f_info_table", _fixture("info_table.xml"))
    assert len(rows) == 6
    with pytest.raises(SourceError):
        Isolated.run("sec13f_info_table", b"<!DOCTYPE x [<!ENTITY a 'b'>]><informationTable/>")


# ── EDGAR / OpenFIGI clients ────────────────────────────────────────────────

class FakeResponse:
    def __init__(self, status=200, content=b"{}"):
        self.status_code, self.content = status, content


class FakeHttp:
    """Stands in for PoliteSession: records requests, replays canned answers."""

    def __init__(self, answers):
        import requests
        self.session = requests.Session()
        self.answers = answers
        self.calls = []

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return self.answers[url]

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        return self.answers[url]


def test_edgar_needs_a_contact_user_agent():
    assert valid_user_agent("TwinTrades ops@example.com")
    for bad in ("", "TwinTrades", "x" * 300 + " a@b.co"):
        assert not valid_user_agent(bad)
    with pytest.raises(SourceError):
        EdgarClient("TwinTrades", http=FakeHttp({}))


def test_requests_only_go_to_sec_and_openfigi_over_https():
    _check_url("https://data.sec.gov/submissions/CIK0001067983.json")
    _check_url("https://www.sec.gov/Archives/edgar/data/1/2/index.json")
    for url in ("http://data.sec.gov/x", "https://evil.example/x", "https://data.sec.gov.evil.example/x",
                "file:///etc/passwd"):
        with pytest.raises(SourceError):
            _check_url(url)


def test_submissions_keep_only_13f_filings():
    import json
    url = "https://data.sec.gov/submissions/CIK0001067983.json"
    body = {"name": "BERKSHIRE HATHAWAY INC", "filings": {"recent": {
        "accessionNumber": ["0000950123-26-008361", "0000950123-26-000001", "bad-acc"],
        "form": ["13F-HR", "4", "13F-HR"],
        "filingDate": ["2026-08-14", "2026-08-01", "2026-08-14"],
        "reportDate": ["2026-06-30", "", "2026-06-30"],
    }}}
    http = FakeHttp({url: FakeResponse(content=json.dumps(body).encode())})
    client = EdgarClient("TwinTrades ops@example.com", http=http)
    subs = client.submissions(1067983)
    assert subs["name"] == "BERKSHIRE HATHAWAY INC"
    assert subs["filings"] == [{"accession": "0000950123-26-008361", "form": "13F-HR",
                                "filed_date": "2026-08-14", "period": "2026-06-30"}]
    assert http.session.headers["User-Agent"] == "TwinTrades ops@example.com"


def test_figi_maps_in_batches_and_cleans_tickers():
    import json
    answers = [{"data": [{"ticker": "BRK/B", "name": "BERKSHIRE HATH-CL B", "marketSector": "Equity",
                          "securityType": "Common Stock"}]},
               {"warning": "No identifier found."}]
    http = FakeHttp({FigiClient.URL: FakeResponse(content=json.dumps(answers).encode())})
    figi = FigiClient("", http=http)
    figi.batch = 2
    out = figi.map_cusips(["084670702", "000000000"])
    assert out["084670702"]["ticker"] == "BRK.B" and out["000000000"] is None
    jobs = http.calls[0][2]["json"]
    assert jobs[0] == {"idType": "ID_CUSIP", "idValue": "084670702", "exchCode": "US"}


def test_figi_refuses_a_mismatched_answer():
    import json
    http = FakeHttp({FigiClient.URL: FakeResponse(content=json.dumps([{}]).encode())})
    with pytest.raises(SourceError):
        FigiClient("", http=http).map_cusips(["084670702", "037833100"])


@pytest.mark.parametrize("value,expected", [("1067983", 1067983), ("0001067983", 1067983), (1067983, 1067983)])
def test_cik_parsing(value, expected):
    assert parse_cik(value) == expected


@pytest.mark.parametrize("value", ["", "abc", "12345678901", "-5", None])
def test_bad_ciks(value):
    with pytest.raises(ValueError):
        parse_cik(value)
