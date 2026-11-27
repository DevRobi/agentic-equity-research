"""Per-company fact pack: the main input to scoring and valuation. Built by code, no AI.

A retriever can miss a number; a fact pack can't. It holds identity, business summary, a price and
currency-aligned EV block, up to ten years of annual figures with sources, data checks, the latest
documents, and short excerpts from the latest annual/results documents (outlook, customers, risks).
"""
import hashlib
import json
import re
from datetime import date, timedelta

from .. import improvement
from . import financials, store

EXCERPT_WORDS = re.compile(r'outlook|guidance|backlog|order book|pipeline|customer|concentration|contract|'
                           r'segment|pricing|margin|capacity|going concern|material uncertainty|related part|'
                           r'covenant|dilution|capital raise|placement|acquisition|strategy|competition|risk', re.I)
SHOWN = ('revenue', 'gross_profit', 'operating_income', 'net_income', 'ocf', 'capex', 'fcf', 'sbc', 'cash', 'debt',
         'equity', 'shares', 'dividends', 'buybacks')
MINOR = {'GBp': ('GBP', 100), 'GBX': ('GBP', 100), 'ZAc': ('ZAR', 100), 'ILA': ('ILS', 100)}


def fmt(value):
    if value is None:
        return '—'
    sign = '-' if value < 0 else ''
    value = abs(value)
    for unit, size in (('bn', 1e9), ('m', 1e6), ('k', 1e3)):
        if value >= size:
            return f'{sign}{value / size:,.2f}{unit}'
    return f'{sign}{value:,.2f}'


def market_block(symbol, reporting_currency, factory=None):
    """Price, market cap and shares in quote currency, converted to the reporting currency."""
    if factory is None:
        import yfinance
        factory = yfinance.Ticker
    info = factory(symbol).get_info() or {}
    price, currency = info.get('regularMarketPrice') or info.get('currentPrice'), info.get('currency')
    shares = info.get('sharesOutstanding')
    divisor = 1
    if currency in MINOR:
        currency, divisor = MINOR[currency]
    if not price or not currency:
        raise ValueError('no live price')
    price = price / divisor
    rate, fx_day, pair = 1.0, None, None
    target = reporting_currency or currency
    if target != currency:
        from ..quotes import exchange_rate
        rate, fx_day, pair = exchange_rate(currency, target, factory)
    return {'price': price, 'currency': currency, 'shares_outstanding': shares,
            'market_cap': price * shares if shares else info.get('marketCap'),
            'fx_to_reporting': rate, 'fx_pair': pair, 'fx_date': fx_day, 'reporting_currency': target,
            'price_reporting': price * rate}


YEARS = 5
KEY_ANNUAL = ('revenue', 'gross_profit', 'sga', 'rnd', 'operating_income', 'interest_expense', 'net_income',
              'eps_diluted', 'shares', 'ocf', 'capex', 'fcf', 'sbc', 'd_and_a', 'acquisitions', 'dividends', 'buybacks',
              'cash', 'short_term_investments', 'receivables', 'inventory', 'total_debt', 'equity', 'shares_outstanding')
KEY_QUARTERLY = ('revenue', 'gross_profit', 'operating_income', 'net_income', 'ocf', 'capex', 'fcf', 'cash', 'total_debt')


def _clean(rows, periods):
    """Drop values that are off by orders of magnitude from the field's own history (XBRL scale errors)."""
    import statistics
    for field in {f for p in periods for f in rows[p]} & {'shares', 'shares_outstanding', 'eps_diluted'}:
        values = [abs(rows[p][field]) for p in periods if rows[p].get(field)]
        if len(values) < 3:
            continue
        typical = statistics.median(values)
        for p in periods:
            v = rows[p].get(field)
            if v and typical and (abs(v) > typical * 300 or abs(v) < typical / 300):
                rows[p].pop(field)


def _merge_close_periods(data):
    """Sources can label one fiscal year differently (26 vs 31 Jan): merge period ends within 10 days,
    keeping the higher-priority source's date and values."""
    out = {}
    for period in sorted(data):
        match = next((p for p in out if abs((date.fromisoformat(p) - date.fromisoformat(period)).days) <= 10), None)
        if match is None:
            out[period] = dict(data[period])
            continue
        rank = {s: i for i, s in enumerate(financials.PRIORITY)}
        mine = min(rank.get(v[2], 99) for v in data[period].values())
        theirs = min(rank.get(v[2], 99) for v in out[match].values())
        merged = {**data[period], **out[match]} if theirs <= mine else {**out[match], **data[period]}
        keep = match if theirs <= mine else period
        out.pop(match)
        out[keep] = merged
    return dict(sorted(out.items()))


def _derive(values):
    if values.get('ocf') is not None and values.get('capex') is not None:
        values['fcf'] = values['ocf'] - values['capex']
    if values.get('debt') is not None or values.get('short_term_debt') is not None:
        values['total_debt'] = (values.get('debt') or 0) + (values.get('short_term_debt') or 0)
    return values


def table(db, ticker, years=YEARS + 1):
    data = _merge_close_periods(financials.best(db, ticker))
    months = [p[5:7] for p in data]
    if months:
        month = max(set(months), key=months.count)
        data = {p: v for p, v in data.items() if p[5:7] == month}  # fiscal year-ends only
    periods = list(data)[-years:]
    rows = {p: _derive({f: v[0] for f, v in data[p].items()}) for p in periods}
    _clean(rows, periods)
    currency = next((v[1] for p in reversed(periods) for v in data[p].values() if v[1]), None)
    sources = sorted({v[2] for p in periods for v in data[p].values()})
    return periods, rows, currency, sources


def quarterly_table(db, ticker, quarters=8):
    rank = {s: i for i, s in enumerate(financials.PRIORITY)}
    data = {}
    for r in sorted(db.execute('SELECT period_end, field, value, currency, source FROM pl_quarterly WHERE ticker=?', (ticker,)),
                    key=lambda r: rank.get(r['source'], 99)):
        data.setdefault(r['period_end'], {}).setdefault(r['field'], (r['value'], r['currency'], r['source']))
    data = _merge_close_periods(data)
    periods = list(data)[-quarters:]
    rows = {p: _derive({f: v[0] for f, v in data[p].items()}) for p in periods}
    _clean(rows, periods)
    ttm = {}
    if len(periods) >= 4:
        last4 = periods[-4:]
        for f in ('revenue', 'gross_profit', 'operating_income', 'net_income', 'ocf', 'capex', 'fcf', 'sbc'):
            if all(rows[p].get(f) is not None for p in last4):
                ttm[f] = sum(rows[p][f] for p in last4)
    return periods, rows, ttm


def price_stats(db, ticker):
    rows = db.execute('SELECT day, adj_close, close FROM pl_prices WHERE ticker=? ORDER BY day', (ticker,)).fetchall()
    if len(rows) < 2:
        return None
    last = rows[-1]
    def back(days):
        cutoff = (date.fromisoformat(last['day']) - timedelta(days=days)).isoformat()
        older = [r for r in rows if r['day'] <= cutoff]
        return (last['adj_close'] / older[-1]['adj_close'] - 1) if older else None
    year = [r['close'] for r in rows if r['day'] >= (date.fromisoformat(last['day']) - timedelta(days=365)).isoformat()]
    return {'last_day': last['day'], '1y': back(365), '3y': back(3 * 365), '5y': back(5 * 365 - 5),
            'low_52w': min(year), 'high_52w': max(year)}


def statement_lines(periods, rows, fields, label):
    if not periods:
        return []
    lines = [f'| {label} | ' + ' | '.join(periods) + ' |', '|---' * (len(periods) + 1) + '|']
    for field in fields:
        if any(rows[p].get(field) is not None for p in periods):
            lines.append(f'| {field} | ' + ' | '.join(fmt(rows[p].get(field)) for p in periods) + ' |')
    return lines


def excerpts(db, ticker, limit=9000):
    docs = db.execute("""SELECT id, title, published_at, doc_type FROM disclosures WHERE issuer_id=? AND status LIKE 'ready%'
        AND title NOT LIKE 'Publisher index snapshot%' AND scope != 'snippet'
        ORDER BY published_at IS NULL, published_at DESC, created_at DESC LIMIT 16""", (improvement.issuer(ticker),)).fetchall()
    listing = [f"[D{i + 1}] {d['published_at'] or 'undated'} · {d['doc_type']} · {d['title']}" for i, d in enumerate(docs)]
    picked, size = [], 0
    for i, d in enumerate(docs):
        if d['doc_type'] not in ('annual', 'interim', 'results', 'presentation', 'transcript'):
            continue
        chunks = db.execute('SELECT content FROM disclosure_chunks WHERE document_id=? ORDER BY ordinal', (d['id'],)).fetchall()
        ranked = sorted(chunks, key=lambda c: -len(EXCERPT_WORDS.findall(c['content'])))[:3]
        for c in ranked:
            text = ' '.join(c['content'].split())[:1200]
            if size + len(text) > limit or not EXCERPT_WORDS.search(text):
                continue
            picked.append(f'[D{i + 1}] {text}')
            size += len(text)
        if size >= limit:
            break
    return listing, picked


def build(db, ticker, factory=None):
    company, ident = store.company(db, ticker), store.identity(db, ticker)
    profile = ident.get('profile') or {}
    triage = db.execute('SELECT lane, reason FROM pl_triage WHERE ticker=?', (ticker,)).fetchone()
    status = db.execute('SELECT status, primary_source, checks FROM pl_fin_status WHERE ticker=?', (ticker,)).fetchone()
    periods, rows, currency, sources = table(db, ticker)
    lines = [f"# {profile.get('longName') or company.get('name') or ticker} ({ticker})",
             f"Market {ident.get('market')} · country {profile.get('country') or company.get('country', '?')} · "
             f"industry {profile.get('industry') or company.get('industry', '?')} · website {profile.get('website') or '?'} · "
             f"employees {profile.get('fullTimeEmployees') or '?'}", '',
             '## Business', ' '.join((profile.get('longBusinessSummary') or 'No public business summary.').split()), '']
    if triage:
        lines += ['## Triage', f"Lane suggested by the screen: {triage['lane']}.", '']
    lines += ['## Market data (code-computed)']
    market = None
    try:
        market = market_block(ticker, currency, factory)
        latest = dict(rows[periods[-1]]) if periods else {}
        qp, qr, _ = quarterly_table(db, ticker)
        balance_from = f'FY {periods[-1]}' if periods else '—'
        if qp and (not periods or qp[-1] > periods[-1]) and qr[qp[-1]].get('cash') is not None:
            latest.update({k: qr[qp[-1]][k] for k in ('cash', 'short_term_investments', 'total_debt') if k in qr[qp[-1]]})
            balance_from = f'quarter ended {qp[-1]}'
        cash = (latest.get('cash') or 0)
        debt = latest.get('total_debt') if latest.get('total_debt') is not None else (latest.get('debt') or 0)
        mcap_rep = (market['market_cap'] or 0) * market['fx_to_reporting']
        market.update(market_cap_reporting=mcap_rep, net_cash=cash - debt, enterprise_value=mcap_rep - (cash - debt))
        lines += [f"Price {market['price']:,.4g} {market['currency']} · shares outstanding {fmt(market['shares_outstanding'])} · "
                  f"market cap {fmt(market['market_cap'])} {market['currency']}",
                  f"Reporting currency {market['reporting_currency']}; FX {market['fx_to_reporting']:.4g} ({market['fx_pair'] or 'same currency'}"
                  f"{', ' + market['fx_date'] if market['fx_date'] else ''})",
                  f"Market cap {fmt(mcap_rep)} · net cash {fmt(cash - debt)} · EV {fmt(market['enterprise_value'])} "
                  f"(all {market['reporting_currency']}, balance sheet at {balance_from}; short-term investments "
                  f"{fmt(latest.get('short_term_investments'))} not counted as cash)"]
        if latest.get('fcf') and latest['fcf'] > 0:
            lines.append(f"EV / latest FY FCF {market['enterprise_value'] / latest['fcf']:.1f}x")
        if latest.get('operating_income') and latest['operating_income'] > 0:
            lines.append(f"EV / latest FY EBIT {market['enterprise_value'] / latest['operating_income']:.1f}x")
    except Exception as exc:
        lines.append(f'Market data unavailable: {str(exc)[:120]}')
    lines += ['', f"## Annual financials ({currency or '?'}; sources: {', '.join(sources) or 'none'})"]
    if status:
        problems = json.loads(status['checks']).get('problems') or []
        lines.append(f"Data checks: {status['status']}" + (' — ' + '; '.join(problems[:4]) if problems else ''))
    if periods:
        lines += statement_lines(periods, rows, KEY_ANNUAL, 'fiscal year')
        ratios = []
        for p in periods:
            r = rows[p]
            if r.get('revenue'):
                parts = [f"gross {100 * r['gross_profit'] / r['revenue']:.1f}%" if r.get('gross_profit') is not None else None,
                         f"EBIT {100 * r['operating_income'] / r['revenue']:.1f}%" if r.get('operating_income') is not None else None,
                         f"FCF {100 * r['fcf'] / r['revenue']:.1f}%" if r.get('fcf') is not None else None,
                         f"SBC {100 * r['sbc'] / r['revenue']:.1f}%" if r.get('sbc') is not None else None]
                ratios.append(f"{p}: " + ', '.join(x for x in parts if x))
        if ratios:
            lines += ['', 'Margins (of revenue): ' + '; '.join(ratios)]
        growth = [f"{b}: {100 * (rows[b]['revenue'] / rows[a]['revenue'] - 1):+.1f}%" for a, b in zip(periods, periods[1:])
                  if rows[a].get('revenue') and rows[b].get('revenue')]
        if growth:
            lines.append('Revenue growth: ' + '; '.join(growth))
    else:
        lines.append('No annual financials available.')
    q_periods, q_rows, ttm = quarterly_table(db, ticker)
    if q_periods:
        lines += ['', f'## Quarterly financials (last {len(q_periods)} quarters, {currency or "?"})']
        lines += statement_lines(q_periods, q_rows, KEY_QUARTERLY, 'quarter')
        if ttm:
            lines.append('Trailing twelve months: ' + ', '.join(f'{k} {fmt(v)}' for k, v in ttm.items()))
    stats = price_stats(db, ticker)
    if stats:
        perf = ', '.join(f"{k} {100 * stats[k]:+.0f}%" for k in ('1y', '3y', '5y') if stats.get(k) is not None)
        lines += ['', f"## Share price (to {stats['last_day']}, total return incl. dividends)",
                  f"{perf}; 52-week range {stats['low_52w']:,.4g}–{stats['high_52w']:,.4g}"]
    listing, picked = excerpts(db, ticker)
    lines += ['', '## Latest documents'] + (listing or ['None stored.'])
    if picked:
        lines += ['', '## Excerpts (verbatim, from the documents above)'] + picked
    text = '\n'.join(lines)
    # The hash ignores the market block, so a price move alone does not trigger a re-score (refresh decides that).
    stable = re.sub(r'## Market data.*?(?=\n## )', '', text, flags=re.S)
    meta = {'periods': periods, 'rows': rows, 'currency': currency, 'market': market, 'quarters': q_periods,
            'quarterly': q_rows, 'ttm': ttm,
            'data_status': status['status'] if status else 'no_data'}
    return text, meta, hashlib.sha256(stable.encode()).hexdigest()
