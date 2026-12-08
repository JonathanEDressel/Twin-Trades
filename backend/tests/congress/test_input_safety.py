"""Untrusted input from disclosure sites is size-capped, validated and cleaned.

Ported from the TwinTrades desktop app's tests; the fixtures are real filings."""
import io
import json
import os
import zipfile
from datetime import date, timedelta

import pytest

from app.congress import Allocation as CA
from app.congress import Common, HouseSource
from app.congress.Common import SourceError, clean_name, clean_ticker, parse_amount, read_limited, sanitize_trade
from app.congress.HouseAnnualSource import parse_annual_text, parse_value
from app.congress.HouseSource import parse_index, parse_ptr_text, pdf_text
from app.congress.Legislators import Matcher, parse_legislators
from app.congress.Options import classify, exercises_calls, purchased_on
from app.congress.SenateSource import parse_annual_html, parse_report_rows

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(__file__)), "fixtures", "congress")


def test_amounts_must_be_real_stock_act_ranges():
    assert parse_amount('$1,001 - $15,000') == (1001, 15000)
    assert parse_amount('$5,000,001 - $25,000,000') == (5000001, 25000000)
    assert parse_amount('$1,001 - $16,000') == (None, None)          # not a STOCK Act range
    assert parse_amount('$15,000 - $1,001') == (None, None)          # low above high
    assert parse_amount('Over $3') == (None, None)                   # not an open-ended top range
    assert parse_amount('Over $50,000,000') == (50000000, None)


def test_a_dot_read_as_thousands_separator_is_fixed():
    assert parse_amount('$1.001 - $15.000') == (1001, 15000)
    assert parse_amount('$710.52') == (710.52, 710.52)              # real cents stay cents


def _row(**kw):
    return {'ticker': 'AAPL', 'tx_type': 'buy', 'tx_date': '2026-10-01', 'disclosed_date': '2026-10-20',
            'amount_low': 1001, 'amount_high': 15000, 'owner': 'self', 'asset_name': 'Apple Inc.', 'asset_type': 'ST', **kw}


def test_rows_with_impossible_dates_are_dropped():
    today = date(2026, 11, 18)
    assert sanitize_trade(_row(), today) is not None
    assert sanitize_trade(_row(tx_date='2027-01-05'), today) is None             # in the future
    assert sanitize_trade(_row(tx_date='2010-05-01'), today) is None             # before the STOCK Act
    assert sanitize_trade(_row(tx_date=None), today) is None
    assert sanitize_trade(_row(tx_date='2026-10-25'), today) is None             # traded after it was disclosed
    # A nonsense disclosure date is dropped, not the trade.
    assert sanitize_trade(_row(disclosed_date='1999-01-01'), today)['disclosed_date'] is None


def test_rows_are_cleaned_before_storing():
    today = date(2026, 11, 18)
    row = sanitize_trade(_row(asset_name='Apple\x00 Inc.​' + 'x' * 500, ticker='brk/b', amount_low=50000,
                              amount_high=1000), today)
    assert '\x00' not in row['asset_name'] and len(row['asset_name']) <= 200
    assert row['ticker'] == 'BRK.B'
    assert row['amount_low'] is None and row['amount_high'] is None              # low above high


def test_names_keep_letters_and_name_punctuation_only():
    assert clean_name("  Mary  O'Brien-Smith, Jr. ") == "Mary O'Brien-Smith, Jr."
    assert clean_name('José Núñez') == 'José Núñez'
    cleaned = clean_name('<script>alert(1)</script> Bob')
    assert '<' not in cleaned and '>' not in cleaned and '(' not in cleaned and '1' not in cleaned
    assert len(clean_name('A' * 500)) == 80


class _Resp:
    def __init__(self, body: bytes, declared=None):
        self.body = body
        self.headers = {'Content-Length': str(declared)} if declared is not None else {}
        self.closed = False

    def iter_content(self, size):
        for i in range(0, len(self.body), size):
            yield self.body[i:i + size]

    def close(self):
        self.closed = True


def test_responses_over_the_limit_are_refused():
    with pytest.raises(SourceError):
        read_limited(_Resp(b'x', declared=10_000), 100)          # declared too big: never read
    with pytest.raises(SourceError):
        read_limited(_Resp(b'x' * 1000), 100)                    # no length given, but too big
    ok = read_limited(_Resp(b'hello'), 100)
    assert ok._content == b'hello'


class _Http:
    def __init__(self, content: bytes):
        self.content = content

    def get(self, url, **kw):
        r = type('R', (), {})()
        r.status_code, r.content = 200, self.content
        return r


def _zip(xml: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('2026FD.xml', xml)
    return buf.getvalue()


def test_house_index_zip_entry_is_size_capped(monkeypatch):
    monkeypatch.setattr(HouseSource, 'MAX_XML_BYTES', 1000)
    big = b'<FinancialDisclosure>' + b' ' * 5000 + b'</FinancialDisclosure>'    # compresses tiny, expands big
    with pytest.raises(SourceError):
        HouseSource.HouseSource(session=_Http(_zip(big))).list_filings(2026)
    small = b'<FinancialDisclosure></FinancialDisclosure>'
    assert HouseSource.HouseSource(session=_Http(_zip(small))).list_filings(2026) == []


def test_house_index_with_a_dtd_or_entities_is_refused():
    bomb = (b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
            b'<FinancialDisclosure><Member><Last>&lol2;</Last></Member></FinancialDisclosure>')
    with pytest.raises(SourceError):
        HouseSource.parse_index(bomb)
    with pytest.raises(SourceError):
        HouseSource.parse_index(b'<FinancialDisclosure><Member>')            # malformed


def test_house_index_names_are_cleaned():
    xml = (b'<FinancialDisclosure><Member><Prefix/><Last>Smith&lt;img src=x&gt;</Last><First>Jane</First>'
           b'<FilingType>P</FilingType><StateDst>NJ07</StateDst><Year>2026</Year><FilingDate>11/1/2026</FilingDate>'
           b'<DocID>20012345</DocID></Member></FinancialDisclosure>')
    filing = HouseSource.parse_index(xml)[0]
    assert '<' not in filing['last'] and '>' not in filing['last'] and filing['first'] == 'Jane'


def test_pdfs_with_too_many_pages_are_refused(monkeypatch):
    from pypdf import PdfWriter
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    monkeypatch.setattr(HouseSource, 'MAX_PDF_PAGES', 2)
    with pytest.raises(SourceError):
        HouseSource.pdf_text(buf.getvalue())
    monkeypatch.setattr(HouseSource, 'MAX_PDF_PAGES', 3)
    assert HouseSource.pdf_text(buf.getvalue()).strip() == ''


def test_two_identical_trades_in_one_filing_both_count_but_amendments_dont_double():
    from app.congress.Allocation import _dedupe
    base = {'member_id': 1, 'ticker': 'AAPL', 'tx_date': '2026-10-01', 'tx_type': 'buy', 'amount_low': 1001,
            'amount_high': 15000, 'owner': 'self', 'asset_name': 'Apple Inc.'}
    original = [{**base, 'filing_id': 10, 'row_no': 0}, {**base, 'filing_id': 10, 'row_no': 1}]
    amendment = [{**base, 'filing_id': 11, 'row_no': 0}, {**base, 'filing_id': 11, 'row_no': 1}]
    assert len(_dedupe(original)) == 2                          # two real trades
    assert len(_dedupe(original + amendment)) == 2              # the amendment repeats them
    assert len(_dedupe([{**base}, {**base}])) == 1              # no filing id: treated as repeats
    other_range = {**base, 'filing_id': 10, 'amount_high': 50000, 'amount_low': 15001}
    assert len(_dedupe(original + [other_range])) == 3
