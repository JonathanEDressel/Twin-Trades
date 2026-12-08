"""Congressional disclosures: parsing real filings and the allocation estimate.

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


def test_amounts_and_tickers():
    assert parse_amount('$1,001 - $15,000') == (1001, 15000)
    assert parse_amount('$250,001 -\n$500,000') == (250001, 500000)
    assert parse_amount('Spouse/DC Over\n$1,000,000') == (1000000, None)
    assert parse_amount('Over $50,000,000') == (50000000, None)
    assert parse_amount('$710.52') == (710.52, 710.52)
    assert parse_amount('--') == (None, None)
    assert clean_ticker('BRK/B') == 'BRK.B'
    assert clean_ticker('--') is None
    assert clean_ticker('not a ticker') is None


def test_house_index_keeps_trade_reports_only():
    with open(os.path.join(FIXTURES, 'house_index.xml'), 'rb') as f:
        filings = parse_index(f.read())
    by_id = {f['source_id']: f for f in filings}
    assert set(by_id) == {'20035591', '20035734', '8221321', '9116249'}
    assert by_id['20035591']['electronic'] and by_id['20035591']['state_district'] == 'NJ07'
    assert by_id['20035591']['filed_date'] == '2026-10-30'
    assert not by_id['9116249']['electronic']


def test_house_ptr_simple():
    rows = parse_ptr_text(fixture_text('house_20035591.txt'))
    assert [(r['ticker'], r['tx_type']) for r in rows] == [
        ('ABT', 'sell_partial'), ('ESAB', 'buy'), ('JNJ', 'sell_partial'),
        ('MDLZ', 'sell_partial'), ('SYK', 'sell_partial'), ('TXN', 'buy')]
    assert rows[1]['tx_date'] == '2026-09-29' and rows[1]['disclosed_date'] == '2026-10-01'
    assert rows[1]['amount_low'] == 1001 and rows[1]['amount_high'] == 15000
    assert rows[3]['asset_name'].startswith('Mondelez International')


def test_house_ptr_owner_bonds_and_wrapped_amounts():
    rows = parse_ptr_text(fixture_text('house_20035498.txt'))
    assert len(rows) == 5
    assert all(r['owner'] == 'JT' and r['asset_type'] == 'GS' and r['ticker'] is None for r in rows)
    assert rows[0]['amount_low'] == 250001 and rows[0]['amount_high'] == 500000


def test_house_ptr_open_ended_amounts_across_pages():
    rows = parse_ptr_text(fixture_text('house_20034342.txt'))
    assert len(rows) == 10
    assert rows[3]['amount_low'] == 1000000 and rows[3]['amount_high'] is None
    assert rows[-1]['amount_low'] == 1000000


def test_house_ptr_row_split_by_page_break():
    rows = parse_ptr_text(fixture_text('house_20033762.txt'))
    assert len(rows) == 121
    sbac = [r for r in rows if r['ticker'] == 'SBAC']
    assert len(sbac) == 1 and 'SBA Communications' in sbac[0]['asset_name']
    assert 'BRK.B' in {r['ticker'] for r in rows}
    # Sub-row labels never leak into asset names.
    assert not any(':' in r['asset_name'] and 'New' in r['asset_name'] for r in rows)


def test_house_ptr_amount_wrapped_around_a_page_header_and_type_tag():
    """Pelosi, #20033725: "$50,001 -" ends a page; the next page's column header and then
    "Stock (TEM) [ST] $100,000" follow. The high end used to be lost (the trade became $50,001)
    and "$100,000" ended up in the asset name."""
    rows = parse_ptr_text(fixture_text('house_20033725.txt'))
    tem = [r for r in rows if r['ticker'] == 'TEM']
    assert len(tem) == 1
    assert (tem[0]['amount_low'], tem[0]['amount_high']) == (50001, 100000)
    assert tem[0]['asset_name'] == 'Tempus AI, Inc. - Class A Common Stock'
    assert tem[0]['asset_type'] == 'ST' and tem[0]['owner'] == 'SP' and tem[0]['tx_type'] == 'buy'
    # Every other amount in the filing is a whole STOCK Act range, and no name has a $ in it.
    assert all(r['amount_low'] != r['amount_high'] for r in rows if r['amount_low'] and r['amount_low'] > 1000)
    assert not any('$' in r['asset_name'] for r in rows)


def test_a_lone_range_low_is_treated_as_unknown():
    # "$50,001" alone is half a range, not an exact $50,001.
    assert parse_amount('$50,001') == (None, None)
    assert parse_amount('$1,000,001') == (None, None)
    assert parse_amount('$710.52') == (710.52, 710.52)


def test_house_ptr_from_pdf():
    with open(os.path.join(FIXTURES, 'house_20035734.pdf'), 'rb') as f:
        rows = parse_ptr_text(pdf_text(f.read()))
    assert len(rows) == 1
    assert rows[0]['owner'] == 'SP' and rows[0]['ticker'] == 'HONA' and rows[0]['tx_type'] == 'sell_full'
    assert rows[0]['amount_low'] == 710.52


def test_legislator_matching():
    with open(os.path.join(FIXTURES, 'legislators.json'), encoding='utf-8') as f:
        matcher = Matcher(parse_legislators(json.load(f)))
    kean = matcher.house('NJ07', 'Thomas H.', 'Kean')
    assert kean and kean['party'] == 'R' and kean['chamber'] == 'house'
    assert matcher.house('CA31', 'Gilbert', 'Cisneros')['party'] == 'D'
    assert matcher.house('NJ07', 'Someone', 'Else') is None
    tuberville = matcher.senate('AL', 'Tommy', 'Tuberville')
    assert tuberville and tuberville['chamber'] == 'senate'
    assert matcher.senate(None, 'Maria', 'Cantwell')['state'] == 'WA'


def trade(ticker, tx_type, low=1001, high=15000, tx_date='2026-01-10', member_id=1, **kw):
    return {'member_id': member_id, 'ticker': ticker, 'tx_type': tx_type, 'amount_low': low, 'amount_high': high,
            'tx_date': tx_date, 'disclosed_date': kw.pop('disclosed_date', '2026-02-01'), 'owner': 'self',
            'asset_type': kw.pop('asset_type', 'ST'), **kw}


def test_a_spouses_sale_doesnt_sell_the_members_own_shares():
    trades = [
        trade('NVDA', 'buy', 15001, 50000, '2026-01-01'),
        trade('NVDA', 'buy', 1001, 15000, '2026-01-05', owner='SP'),
        trade('NVDA', 'sell_full', 1001, 15000, '2026-02-01', owner='SP'),
        trade('AAPL', 'buy', tx_date='2026-01-03', owner='SP'),
        trade('AAPL', 'buy', tx_date='2026-01-02'),
        trade('AAPL', 'sell_partial', tx_date='2026-03-01', owner='SP'),
    ]
    assert CA.net_positions(trades) == {'NVDA': 32500.5, 'AAPL': 8000.5}
    held = CA.holdings_detail(trades)
    assert held['NVDA']['held_since'] == '2026-01-01' and held['NVDA']['trades'] == 3
    assert held['AAPL']['held_since'] == '2026-01-02' and held['AAPL']['last_tx_type'] == 'sell_partial'


def test_net_positions_midpoints_and_sales():
    positions = CA.net_positions([
        trade('AAPL', 'buy', 15001, 50000, '2026-01-01'),
        trade('AAPL', 'sell_partial', 1001, 15000, '2026-02-01'),
        trade('MSFT', 'buy', tx_date='2026-01-01'),
        trade('MSFT', 'sell_full', tx_date='2026-03-01'),
        trade('NVDA', 'buy', 1000001, None, '2026-01-05'),
        trade('TSLA', 'sell_partial', tx_date='2026-01-05'),
        trade(None, 'buy'),
    ])
    assert positions == {'AAPL': 32500.5 - 8000.5, 'NVDA': 1000001}


def test_amended_filings_counted_once():
    t = trade('AAPL', 'buy')
    assert CA.net_positions([t, dict(t)]) == {'AAPL': 8000.5}


def test_cap_and_floor_keeps_top_and_drops_tiny():
    weights = CA.cap_and_floor({'A': 50, 'B': 30, 'C': 19, 'D': 1}, max_positions=3)
    assert set(weights) == {'A', 'B', 'C'} and abs(sum(weights.values()) - 1) < 1e-9
    weights = CA.cap_and_floor({'A': 97, 'B': 1.5, 'C': 1.5}, max_positions=10)
    assert weights == {'A': 1.0}


def test_cap_spreads_the_excess_over_the_rest():
    raw = {'BIG': 40, **{f'S{i}': 6 for i in range(10)}}
    weights = CA.cap_and_floor(raw, max_positions=15)
    assert abs(sum(weights.values()) - 1) < 1e-9
    assert weights['BIG'] == pytest.approx(0.15)
    assert all(abs(weights[f'S{i}'] - 0.085) < 1e-9 for i in range(10))   # the rest share what BIG lost


def test_cap_loosens_with_few_positions_instead_of_forcing_equal_weights():
    weights = CA.cap_and_floor({'A': 80, 'B': 20}, max_positions=15)
    assert weights == pytest.approx({'A': 0.75, 'B': 0.25})
    assert CA.effective_cap(2) == 0.75 and CA.effective_cap(5) == pytest.approx(0.3) and CA.effective_cap(20) == 0.15


def test_recent_buys_outweigh_older_ones_of_the_same_size():
    trades = [trade('OLD', 'buy', tx_date='2025-02-01', disclosed_date='2025-03-01'),
              trade('NEW', 'buy', tx_date='2026-05-01', disclosed_date='2026-06-01')]
    weights = {r['ticker']: r['weight'] for r in CA.estimate({1: trades}, 15)['weights']}
    assert weights['NEW'] > weights['OLD']


def test_a_bought_call_counts_more_than_shares_for_the_same_dollars():
    call = trade('CALL', 'buy', tx_date='2026-05-01', asset_type='OP', description='Purchased 5 call options.')
    shares = trade('SHRS', 'buy', tx_date='2026-05-01')
    scores = CA.member_scores([call, shares], CA.holdings_detail([call, shares]), date(2026, 6, 1))
    assert scores['CALL']['recent'] == pytest.approx(scores['SHRS']['recent'] * CA.CALL_MULTIPLIER)


def test_exercised_calls_keep_their_conviction_without_counting_twice():
    """Calls bought, then exercised into shares: the call buy still counts (x CALL_MULTIPLIER),
    and the shares the exercise brings don't add a second buy."""
    bought = trade('TEM', 'buy', 50001, 100000, tx_date='2025-01-14', asset_type='OP',
                   description='Purchased 50 call options with a strike price of $20.')
    exercised = trade('TEM', 'buy', 50001, 100000, tx_date='2026-01-16',
                      description='Exercised 50 call options purchased 1/14/25 (5,000 shares) at a strike price of $20.')
    anchor = date(2026, 2, 1)
    both = CA.member_scores([bought, exercised], CA.holdings_detail([bought, exercised]), anchor)['TEM']
    alone = CA.member_scores([bought], CA.holdings_detail([bought]), anchor)['TEM']
    assert both['recent'] == pytest.approx(alone['recent']) and both['recent_buys'] == 1
    # Calls bought before the data starts: the exercise is the only sign of the purchase, so it counts.
    only_exercise = CA.member_scores([exercised], CA.holdings_detail([exercised]), anchor)['TEM']
    assert only_exercise['recent'] > 0 and only_exercise['recent_buys'] == 1


def test_buys_close_together_are_one_decision():
    """Shares and calls bought the same week are one decision, worth the larger buy; a stock
    bought into again months later counts again."""
    anchor = date(2026, 8, 1)
    week = [trade('BE', 'buy', 1000001, 5000000, tx_date='2026-07-24'),
            trade('BE', 'buy', 1000001, 5000000, tx_date='2026-07-24', asset_type='OP', description='Purchased 100 call options.'),
            trade('BE', 'buy', 500001, 1000000, tx_date='2026-07-28')]
    call_alone = [week[1]]
    grouped = CA.member_scores(week, CA.holdings_detail(week), anchor)['BE']
    assert grouped['recent'] == pytest.approx(CA.member_scores(call_alone, CA.holdings_detail(call_alone), anchor)['BE']['recent'])
    assert grouped['recent_buys'] == 1
    again = week + [trade('BE', 'buy', 1000001, 5000000, tx_date='2026-02-02')]
    assert CA.member_scores(again, CA.holdings_detail(again), anchor)['BE']['recent_buys'] == 2


def test_a_full_sale_resets_conviction_for_a_rebuy():
    trades = [trade('X', 'buy', 1000001, 5000000, tx_date='2025-10-01'), trade('X', 'sell_full', tx_date='2025-11-01'),
              trade('X', 'buy', tx_date='2025-12-01')]
    fresh = [trade('X', 'buy', tx_date='2025-12-01')]
    anchor = date(2026, 2, 1)
    assert CA.member_scores(trades, CA.holdings_detail(trades), anchor)['X']['recent'] == pytest.approx(
        CA.member_scores(fresh, CA.holdings_detail(fresh), anchor)['X']['recent'])


def test_sold_out_positions_are_dropped_and_reported():
    trades = [trade('GONE', 'buy', tx_date='2025-12-01'), trade('GONE', 'sell_full', tx_date='2026-01-05'),
              trade('KEPT', 'buy', tx_date='2025-12-01')]
    result = CA.estimate({1: trades}, 15)
    assert [r['ticker'] for r in result['weights']] == ['KEPT']
    assert result['method']['sold_out'] == ['GONE']


def test_explanation_parts_add_up_to_each_weight():
    trades = [trade('A', 'buy', 15001, 50000, tx_date='2026-01-20'), trade('B', 'buy', tx_date='2025-06-01'),
              trade('C', 'buy', 1001, 15000, tx_date='2026-01-15')]
    result = CA.estimate({1: trades}, 15)
    for row in result['weights']:
        assert row['recent_part'] + row['holding_part'] == pytest.approx(row['weight'], abs=1e-5)
    method = result['method']
    assert method['anchor'] == '2026-02-01' and len(method['buy_months']) == round(CA.WINDOW_DAYS / 30)
    assert method['buy_months'][-1]['month'] == '2026-02' and method['buy_months'][-1]['decay'] == pytest.approx(1, abs=0.05)


def test_weights_stay_put_until_something_new_is_filed():
    """Recent buys are measured back from the latest disclosure, not today, so a copy isn't
    flagged as changed every day as its trades age."""
    trades = [trade('A', 'buy', 15001, 50000, tx_date='2026-01-05'), trade('B', 'buy', tx_date='2025-09-01')]
    hashes = {CA.allocation_hash({r['ticker']: r['weight'] for r in CA.estimate({1: trades}, 15, today=day)['weights']})
              for day in (date(2026, 3, 1), date(2026, 9, 1), date(2027, 1, 1))}
    assert len(hashes) == 1


def test_group_blend_weights_members_equally():
    whale = [trade('AAPL', 'buy', 5000001, 25000000, member_id=1)]
    minnow = [trade('MSFT', 'buy', member_id=2)]
    result = CA.estimate({1: whale, 2: minnow}, max_positions=10)
    weights = {r['ticker']: r['weight'] for r in result['weights']}
    assert weights == {'AAPL': 0.5, 'MSFT': 0.5}
    assert result['members_used'] == 2 and result['trade_count'] == 2
    assert result['avg_lag_days'] == 22


def test_allocation_hash_ignores_tiny_changes():
    assert CA.allocation_hash({'A': 0.5001, 'B': 0.4999}) == CA.allocation_hash({'A': 0.5, 'B': 0.5})
    assert CA.allocation_hash({'A': 0.6, 'B': 0.4}) != CA.allocation_hash({'A': 0.5, 'B': 0.5})


SENATE_PTR = '''<html><body><h1>The Honorable Tommy Tuberville (Tuberville, Tommy)</h1>
<table class="table">
<thead><tr><th>#</th><th>Transaction Date</th><th>Owner</th><th>Ticker</th><th>Asset Name</th><th>Asset Type</th>
<th>Type</th><th>Amount</th><th>Comment</th></tr></thead>
<tbody>
<tr><td>1</td><td>10/02/2026</td><td>Spouse</td><td><a href="https://finance.yahoo.com/q?s=MSFT">MSFT</a></td>
<td>Microsoft Corporation</td><td>Stock</td><td>Purchase</td><td>$15,001 - $50,000</td><td>--</td></tr>
<tr><td>2</td><td>10/03/2026</td><td>Self</td><td>--</td><td>US Treasury Bill</td><td>Municipal Security</td>
<td>Sale (Full)</td><td>$50,001 - $100,000</td><td>--</td></tr>
<tr><td>3</td><td>10/04/2026</td><td>Joint</td><td>AAPL</td><td>Apple Inc. call option</td><td>Stock Option</td>
<td>Sale (Partial)</td><td>$1,001 - $15,000</td><td>--</td></tr>
</tbody></table></body></html>'''


def test_senate_ptr_table():
    from app.congress.SenateSource import parse_ptr_html, parse_report_rows
    rows = parse_ptr_html(SENATE_PTR)
    assert [(r['owner'], r['ticker'], r['asset_type'], r['tx_type']) for r in rows] == [
        ('SP', 'MSFT', 'ST', 'buy'), ('self', None, 'Municipal Se', 'sell_full'), ('JT', 'AAPL', 'OP', 'sell_partial')]
    assert rows[0]['description'] is None
    assert rows[0]['tx_date'] == '2026-10-02' and rows[0]['amount_low'] == 15001
    filings = parse_report_rows([
        ['Tommy', 'Tuberville', 'Tuberville, Tommy (Senator)',
         '<a href="/search/view/ptr/0b1c2d3e-aaaa-bbbb-cccc-123456789abc/" target="_blank">Periodic Transaction Report</a>',
         '10/30/2026'],
        ['Jane', 'Doe', 'Doe, Jane (Senator)', '<a href="/search/view/paper/ABCDEF12-0000-1111-2222-333344445555/">Paper</a>',
         '10/29/2026'],
    ])
    assert filings[0]['electronic'] and filings[0]['filed_date'] == '2026-10-30'
    assert not filings[1]['electronic']


JPEG = b'\xff\xd8\xff\xe0' + b'\x00' * 200


class FakePhotoHttp:
    """Answers like the photo hosts: `pages` maps a URL fragment to (status, content type, body)."""

    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    def get(self, url, **kw):
        self.urls.append(url)
        for fragment, (status, ctype, body) in self.pages.items():
            if fragment in url:
                return type('R', (), {'status_code': status, 'headers': {'Content-Type': ctype}, 'content': body})()
        return type('R', (), {'status_code': 404, 'headers': {'Content-Type': 'text/html'}, 'content': b''})()


def test_photo_checks_reject_html_and_oversize():
    from app.congress.Photos import is_jpeg, MAX_BYTES
    assert is_jpeg('image/jpeg', JPEG)
    assert is_jpeg('image/jpeg; charset=utf-8', JPEG)
    assert not is_jpeg('text/html; charset=utf-8', b'<!doctype html>')
    assert not is_jpeg('image/jpeg', b'<!doctype html>')
    assert not is_jpeg('image/jpeg', b'\xff\xd8\xff' + b'\x00' * MAX_BYTES)


def test_photo_falls_back_to_bioguide_then_marks_missing():
    from app.congress.Photos import fetch_photo
    http = FakePhotoHttp({'github.io': (200, 'text/html', b'<html>'), 'bioguide': (200, 'image/jpeg', JPEG)})
    status, data = fetch_photo(http, 'K000394')
    assert status == 'ok' and data and len(http.urls) == 2
    assert fetch_photo(FakePhotoHttp({}), 'K000394') == ('missing', None)


def test_legislator_titles():
    from app.congress.Legislators import current_title
    person = {'leadership_roles': [{'title': 'Old Whip', 'start': '2021-01-03', 'end': '2023-01-03'},
                                   {'title': 'Majority Leader', 'start': '2025-01-03'}]}
    assert current_title(person, '2026-11-17') == 'Majority Leader'
    assert current_title(person, '2022-06-01') == 'Old Whip'
    assert current_title({}, '2026-11-17') is None


def test_house_rows_are_disclosed_on_the_filing_date():
    # 20035591's trades were "notified" on Oct 1 and 7, but the report went public on Oct 30.
    from app.congress.HouseSource import with_filed_date
    rows = with_filed_date(parse_ptr_text(fixture_text('house_20035591.txt')), '2026-10-30')
    assert {r['disclosed_date'] for r in rows} == {'2026-10-30'}
    assert rows[1]['tx_date'] == '2026-09-29'
    # No filing date in the index: keep the notification date rather than nothing.
    assert with_filed_date([{'disclosed_date': '2026-10-01'}], None)[0]['disclosed_date'] == '2026-10-01'
