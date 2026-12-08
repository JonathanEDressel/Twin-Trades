"""Option trades in disclosures: calls count as exposure, puts never do.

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




PELOSI = ['20026590', '20033725', '20034836', '20035143']


def pelosi_trades():
    trades = []
    for doc in PELOSI:
        with open(os.path.join(FIXTURES, f'house_{doc}.txt'), encoding='utf-8') as f:
            for row in parse_ptr_text(f.read()):
                trades.append({**row, 'filing_id': doc, 'member_id': 1})
    # What the app estimates from (CongressDbContext.estimable): stocks, ETFs and options with a ticker.
    return [t for t in trades if t['ticker'] and t['asset_type'] in ('ST', 'EF', 'OP')]


def opt(description, tx_type='buy', **kw):
    return {'asset_type': 'OP', 'ticker': 'XYZ', 'tx_type': tx_type, 'description': description, **kw}


def test_classify_house_descriptions():
    c = classify(opt('Purchased 100 call options with a strike price of $100 and an expiration date of 6/17/27.'))
    assert c == {'kind': 'call', 'action': 'buy', 'contracts': 100, 'strike': 100, 'expiry': '6/17/27'}
    assert classify(opt('Sold 20 put options with a strike price of $90.', 'sell_partial'))['kind'] == 'put'
    assert classify(opt('Exercised 50 call options purchased 1/14/25.', 'sell_full'))['action'] == 'exercise'
    assert classify(opt('50 call options expired.', 'sell_full'))['action'] == 'expire'
    # "expiration date" in a purchase isn't an expiry.
    assert classify(opt('Purchased 5 call options with an expiration date of 1/15/27.'))['action'] == 'buy'
    # No way to tell call from put: not counted.
    assert classify(opt(None, asset_name='Some Corp option'))['kind'] is None


def test_classify_senate_option_from_its_asset_name():
    assert classify({'asset_type': 'OP', 'tx_type': 'sell_partial', 'asset_name': 'Apple Inc. call option'})['kind'] == 'call'


def test_exercise_points_at_the_purchase_it_closes():
    stock_row = {'asset_type': 'ST', 'tx_type': 'buy',
                 'description': 'Exercised 50 call options purchased 1/14/25 (5,000 shares) at a strike price of $20'}
    assert exercises_calls(stock_row)
    assert purchased_on(stock_row) == '2025-01-14'
    assert not exercises_calls({'asset_type': 'ST', 'description': 'Purchased 5,000 shares.'})
    assert not exercises_calls(opt('Exercised 50 call options'))   # the option row itself isn't a stock row


def test_bought_calls_count_as_exposure_to_the_stock():
    held = CA.holdings_detail(pelosi_trades())
    # UBER was only ever bought as calls; it used to vanish from her estimate.
    assert held['UBER']['value'] == pytest.approx(750000.5)
    assert held['UBER']['via_options'] == held['UBER']['value']
    # BE: two share purchases and two call purchases of the same sizes.
    assert held['BE']['value'] == pytest.approx(7500002)
    assert held['BE']['via_options'] == pytest.approx(3750001)
    # INTC: $1-5M of calls in May plus calls and shares in July.
    assert held['INTC']['via_options'] == pytest.approx(3000000.5 + 375000.5)


def test_an_exercise_closes_only_the_calls_it_came_from():
    held = CA.holdings_detail(pelosi_trades())
    # GOOGL: calls bought 1/14/25 and 12/30/25; on 1/16/26 the 1/14/25 calls were exercised into
    # shares. The shares count, the exercised calls don't (no double count), the newer calls do.
    assert held['GOOGL']['value'] == pytest.approx(750000.5 + 375000.5)
    assert held['GOOGL']['via_options'] == pytest.approx(375000.5)
    # TEM: the only calls (1/14/25) were exercised; only the shares are left.
    assert held['TEM']['via_options'] == 0
    assert held['TEM']['value'] == pytest.approx(75000.5)


def test_puts_and_unreadable_options_never_add_holdings():
    trades = [
        {'ticker': 'XYZ', 'asset_type': 'OP', 'tx_type': 'buy', 'tx_date': '2026-01-02', 'amount_low': 1001,
         'amount_high': 15000, 'description': 'Purchased 10 put options.'},
        {'ticker': 'QRS', 'asset_type': 'OP', 'tx_type': 'buy', 'tx_date': '2026-01-02', 'amount_low': 1001,
         'amount_high': 15000, 'description': None},
    ]
    assert CA.holdings_detail(trades) == {}


def test_sold_and_expired_calls_stop_counting():
    base = {'ticker': 'XYZ', 'asset_type': 'OP', 'amount_low': 15001, 'amount_high': 50000}
    bought = {**base, 'tx_type': 'buy', 'tx_date': '2026-01-02', 'description': 'Purchased 10 call options.'}
    assert CA.holdings_detail([bought])['XYZ']['value'] == pytest.approx(32500.5)
    expired = {**base, 'tx_type': 'sell_full', 'tx_date': '2026-03-02', 'description': '10 call options expired.'}
    assert CA.holdings_detail([bought, expired]) == {}
    sold = {**base, 'tx_type': 'sell_full', 'tx_date': '2026-03-02', 'description': 'Sold 10 call options.'}
    assert CA.holdings_detail([bought, sold]) == {}


def test_estimate_reports_how_much_comes_from_calls():
    estimate = CA.estimate({1: pelosi_trades()}, 15)
    rows = {w['ticker']: w for w in estimate['weights']}
    assert rows['UBER']['via_options_pct'] == 1.0
    assert rows['PANW']['via_options_pct'] == 0.0
    assert 0 < rows['BE']['via_options_pct'] < 1
    assert estimate['option_trades'] == 14
    assert sum(w['weight'] for w in estimate['weights']) == pytest.approx(1.0, abs=1e-5)
