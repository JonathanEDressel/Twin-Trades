"""Annual reports (holdings snapshots) and how they start an estimate.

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




def fixture_text(name):
    with open(os.path.join(FIXTURES, name), encoding='utf-8') as f:
        return f.read()


def pelosi_annual():
    return parse_annual_text(fixture_text('house_annual_10075701.txt'))


def estimable(rows):
    return [r for r in rows if r.get('ticker') and r.get('asset_type') in ('ST', 'EF', 'OP')]


def test_value_bands():
    assert parse_value('$5,000,001 -\n$25,000,000') == (5000001, 25000000)
    assert parse_value('$1 - $1,000') == (1, 1000)                  # a band only annual reports use
    assert parse_value('Over $50,000,000') == (50000001, None)
    assert parse_value('Spouse/DC Over $1,000,000') == (1000001, None)
    assert parse_value('None') == (None, None)
    assert parse_value('Undetermined') == (None, None)
    assert parse_value('$1,001 - $16,000') == (None, None)          # not a reporting band


def test_house_annual_report_schedule_a():
    """Pelosi's 2025 annual report (#10075701): 68 assets, values as of Dec 31, 2025."""
    annual = pelosi_annual()
    assert annual['year'] == 2025
    rows = annual['holdings']
    assert len(rows) == 68
    assert all(r['asset_name'] for r in rows)
    by = {(r['ticker'], r['asset_type']): r for r in rows if r['ticker']}
    msft = by[('MSFT', 'ST')]
    assert (msft['owner'], msft['value_low'], msft['value_high']) == ('SP', 5000001, 25000000)
    googl_calls = by[('GOOGL', 'OP')]
    assert googl_calls['description'].startswith('50 call options with a strike price of $150')
    assert '20 call options' in googl_calls['description'] and '1/15/27' in googl_calls['description']
    # A name and ticker on the line before the type tag ("... (TEM)" / "[OP]").
    assert by[('TEM', 'OP')]['asset_name'] == 'Tempus AI, Inc. - Class A Common Stock'
    assert any(r['asset_name'] == '45 Belden Place - Four Story Commercial Building' for r in rows)
    # A short description ("San Francisco, CA") doesn't swallow the next asset's name.
    assert any(r['asset_name'].startswith('City National Securities') for r in rows)
    # Sold during the year: listed with no value.
    assert by[('PYPL', 'ST')]['value_low'] is None
    # Real estate, partnerships and bank accounts are read too (they're shown, never estimated).
    assert {r['asset_type'] for r in rows} >= {'RP', 'OL', 'BA', 'AB', 'ST', 'OP'}


def test_house_annual_cells_left_before_a_page_break():
    """Gottheimer (#10074410): a row's owner and value can stay above a page break while its
    asset name moves below it; the value is then read from above, not from the income column."""
    rows = parse_annual_text(fixture_text('house_annual_10074410.txt'))['holdings']
    by = {r['ticker']: r for r in rows if r['ticker']}
    assert (by['MKTX']['owner'], by['MKTX']['value_low'], by['MKTX']['value_high']) == ('JT', 1001, 15000)
    assert by['MKTX']['asset_name'].endswith('MarketAxess Holdings, Inc.')
    assert by['AKAM']['owner'] == 'JT' and by['AKAM']['value_low'] is None
    assert len(rows) > 300 and all(r['asset_name'] for r in rows)


def test_house_index_annual_reports():
    xml = b'''<FinancialDisclosure>
      <Member><Last>Pelosi</Last><First>Nancy</First><FilingType>O</FilingType><StateDst>CA11</StateDst>
        <Year>2025</Year><FilingDate>5/15/2026</FilingDate><DocID>10075701</DocID></Member>
      <Member><Last>Pelosi</Last><First>Nancy</First><FilingType>P</FilingType><StateDst>CA11</StateDst>
        <Year>2026</Year><FilingDate>11/6/2026</FilingDate><DocID>20035780</DocID></Member>
    </FinancialDisclosure>'''
    annual = parse_index(xml, ('O', 'A'))
    assert [(f['source_id'], f['filing_type'], f['electronic']) for f in annual] == [('10075701', 'O', True)]
    assert [f['source_id'] for f in parse_index(xml)] == ['20035780']   # trade reports only by default


SENATE_ANNUAL = '''<html><body><h1>Annual Report for CY 2025</h1>
<h3>Part 3. Assets</h3><table class="table">
<thead><tr><th>#</th><th>Asset</th><th>Asset Type</th><th>Owner</th><th>Value</th><th>Income Type</th><th>Income</th></tr></thead>
<tbody>
<tr><td>1</td><td>Apple Inc. (AAPL)</td><td>Stock</td><td>Spouse</td><td>$1,001 - $15,000</td><td>Dividends</td><td>$201 - $1,000</td></tr>
<tr><td>2</td><td>Microsoft Corp call option (MSFT)</td><td>Stock Option</td><td>Self</td><td>$15,001 - $50,000</td><td>None</td><td>None</td></tr>
<tr><td>3</td><td>Wells Fargo Checking</td><td>Bank Deposit</td><td>Joint</td><td>$50,001 - $100,000</td><td>Interest</td><td>$1 - $200</td></tr>
</tbody></table></body></html>'''


def test_senate_annual_report_assets():
    parsed = parse_annual_html(SENATE_ANNUAL)
    assert parsed['year'] == 2025
    assert [(h['owner'], h['ticker'], h['asset_type'], h['value_low']) for h in parsed['holdings']] == [
        ('SP', 'AAPL', 'ST', 1001), ('self', 'MSFT', 'OP', 15001), ('JT', None, 'Bank Deposit', 50001)]
    assert 'call' in parsed['holdings'][1]['description']
    filings = parse_report_rows([['Tommy', 'Tuberville', 'Tuberville, Tommy (Senator)',
                                  '<a href="/search/view/annual/0b1c2d3e-aaaa-bbbb-cccc-123456789abc/">Annual Report for CY 2025</a>',
                                  '05/15/2026']])
    assert filings[0]['electronic'] and filings[0]['year'] == 2025


def pelosi_trades():
    trades = []
    for doc in ('20026590', '20033725', '20034836', '20035143'):
        for row in parse_ptr_text(fixture_text(f'house_{doc}.txt')):
            trades.append({**row, 'filing_id': doc, 'member_id': 1})
    return estimable(trades)


def pelosi_baseline():
    return {'as_of': '2025-12-31', 'year': 2025, 'url': 'u', 'filed_date': '2026-05-15',
            'rows': estimable(pelosi_annual()['holdings'])}


def test_holdings_before_the_trades_show_up():
    held = CA.holdings_detail(pelosi_trades(), pelosi_baseline())
    # Never traded in the look-back window, so trade-only estimates couldn't see it.
    assert held['MSFT']['value'] == pytest.approx(15000000.5)
    # Sales on or before Dec 31 are already in the report's values: not subtracted again.
    assert held['AAPL']['value'] == pytest.approx(15000000.5 + 375000.5)
    # Trades after the report still apply: BE was bought from July 2026.
    assert held['BE']['value'] == pytest.approx(7500002)


def test_an_exercise_takes_its_share_of_the_reported_calls():
    held = CA.holdings_detail(pelosi_trades(), pelosi_baseline())
    # GOOGL calls at year end: 70 contracts ($1-5M). In Jan 2026, 50 of them (bought 1/14/25) were
    # exercised into shares: 20/70 of the calls remain, plus the shares the exercise brought.
    assert held['GOOGL']['via_options'] == pytest.approx(3000000.5 * 20 / 70)
    assert held['GOOGL']['value'] == pytest.approx(15000000.5 + 3000000.5 * 20 / 70 + 750000.5)
    # TEM: all 50 reported calls exercised; only the shares are left.
    assert held['TEM']['via_options'] == 0 and held['TEM']['value'] == pytest.approx(75000.5)


def test_estimate_reports_its_starting_point():
    estimate = CA.estimate({1: pelosi_trades()}, 15, baselines={1: pelosi_baseline()})
    rows = {w['ticker']: w for w in estimate['weights']}
    assert {'AAPL', 'NVDA', 'GOOGL', 'AMZN'} <= set(rows)
    # What she reported holding adds to stocks she also bought into...
    assert rows['GOOGL']['holding_part'] > 0
    # ...but a stock only held, with no buys in the window, gets only the holdings share of the
    # weight; for her that's under the floor, and the explanation says it was left out.
    assert 'MSFT' not in rows and 'MSFT' in [x['ticker'] for x in estimate['method']['left_out']]
    assert estimate['baseline'] == {'as_of': '2025-12-31', 'year': 2025, 'url': 'u', 'filed_date': '2026-05-15'}
    assert estimate['baselines_used'] == 1
    assert sum(w['weight'] for w in estimate['weights']) == pytest.approx(1.0, abs=1e-5)
    # Without a report, the same trades give the trade-only estimate.
    assert 'MSFT' not in [w['ticker'] for w in CA.estimate({1: pelosi_trades()}, 15)['weights']]
