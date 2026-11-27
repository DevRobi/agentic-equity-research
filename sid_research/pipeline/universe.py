"""Stage 1 (universe import) and stage 2 (rules). No AI.

The Capital IQ screen export is read as CSV or XLSX. Column names are matched by alias, so a
typical export works without editing. Only the screen is used from Capital IQ; its figures are
never sent to a model (fact packs use regulator and Yahoo data).
"""
import csv
import io
import json
import re
from pathlib import Path

from . import store

ALIASES = {
    'ticker': ['exchange:ticker', 'ticker', 'symbol', 'trading symbol', 'primary ticker'],
    'name': ['company name', 'name', 'company', 'entity name'],
    'exchange': ['exchange', 'primary exchange', 'exchange name'],
    'country': ['country', 'geography', 'country of incorporation', 'company country', 'hq country'],
    'website': ['company website', 'website', 'web site', 'url'],
    'description': ['business description', 'description', 'company description', 'long business description'],
    'industry': ['primary industry', 'industry', 'industry classifications', 'gics sub-industry'],
    'sic': ['sic code', 'primary sic code', 'sic'],
    'isin': ['isin', 'primary isin'],
    'market_cap_usd_m': ['market capitalization', 'market cap', 'market capitalization latest'],
    'revenue_ltm': ['total revenue', 'revenue', 'total revenue ltm'],
    'ebit_ltm': ['ebit', 'ebit ltm'],
    'fcf_ltm': ['levered free cash flow', 'unlevered free cash flow', 'free cash flow', 'fcf'],
    'net_debt': ['net debt'],
    'adv_usd_m': ['average daily value traded', 'avg daily value traded', 'average daily trading value'],
    'currency': ['currency', 'reporting currency', 'trading currency'],
}

# Capital IQ exchange code -> Yahoo Finance suffix (first-wave markets).
YAHOO_SUFFIX = {
    'NYSE': '', 'NASDAQGS': '', 'NASDAQGM': '', 'NASDAQCM': '', 'NASDAQ': '', 'NYSEAM': '', 'AMEX': '',
    'ARCA': '', 'BATS': '', 'OTCPK': '', 'OTCQX': '', 'OTCQB': '', 'OTCEM': '', 'OTC': '', 'PINK': '',
    'TSX': '.TO', 'TSXV': '.V', 'CNSX': '.CN', 'NEOE': '.NE',
    'TSE': '.T', 'TYO': '.T', 'JASDAQ': '.T', 'NSE': '.NS', 'FKSE': '.F', 'SPSE': '.S',
    'KOSE': '.KS', 'KRX': '.KS', 'KOSDAQ': '.KQ',
    'SEHK': '.HK', 'HKEX': '.HK',
    'ASX': '.AX', 'NZSE': '.NZ',
    'LSE': '.L', 'AIM': '.L', 'ENXTPA': '.PA', 'ENXTAM': '.AS', 'ENXTBR': '.BR', 'ENXTLS': '.LS',
    'ENXTDU': '.IR', 'ISE': '.IR', 'XTRA': '.DE', 'DB': '.F', 'BIT': '.MI', 'BME': '.MC', 'SWX': '.SW',
    'OM': '.ST', 'NGM': '.ST', 'OB': '.OL', 'CPSE': '.CO', 'HLSE': '.HE', 'WSE': '.WA', 'WBAG': '.VI',
    'ATSE': '.AT', 'ICSE': '.IC',
}
MARKET = {  # Yahoo suffix -> pipeline market
    '': 'US', '.TO': 'CA', '.V': 'CA', '.CN': 'CA', '.NE': 'CA', '.T': 'JP', '.KS': 'KR', '.KQ': 'KR',
    '.HK': 'HK', '.AX': 'AU', '.NZ': 'NZ',
}
EUROPE = {'.L', '.PA', '.AS', '.BR', '.LS', '.IR', '.DE', '.F', '.MI', '.MC', '.SW', '.ST', '.OL', '.CO', '.HE',
          '.WA', '.VI', '.AT', '.IC'}


def _key(text):
    text = re.sub(r'\[.*?\]|\(.*?\)', ' ', str(text or '')).lower()
    return ' '.join(re.sub(r'[^a-z0-9:]+', ' ', text).split())


def _number(value):
    if value in (None, '', '-', 'NA', 'NM', 'n/a', '—'):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace(',', '').replace('$', '').strip()
    negative = text.startswith('(') and text.endswith(')')
    try:
        number = float(text.strip('()'))
    except ValueError:
        return None
    return -number if negative else number


def read_rows(path):
    path = Path(path)
    if path.suffix.lower() in ('.xlsx', '.xlsm'):
        import openpyxl
        sheet = openpyxl.load_workbook(path, read_only=True, data_only=True).active
        rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    else:
        text = path.read_bytes().decode('utf-8-sig', errors='replace')
        rows = list(csv.reader(io.StringIO(text)))
    # Capital IQ puts title lines above the header: take the first row naming a ticker and a company.
    for i, row in enumerate(rows):
        keys = [_key(c) for c in row]
        if any(k in ALIASES['ticker'] for k in keys) and any(k in ALIASES['name'] for k in keys):
            header = keys
            return [dict(zip(header, r)) for r in rows[i + 1:] if any(c not in (None, '') for c in r)]
    raise ValueError('No header row with a ticker and a company name column was found')


def yahoo_symbol(ticker, exchange=''):
    """'ASX:CXZ' -> CXZ.AX; 'KOSE:A005930' -> 005930.KS; 'SEHK:700' -> 0700.HK; plain tickers pass through."""
    ticker = str(ticker or '').strip().upper()
    if ':' in ticker:
        exchange, ticker = ticker.split(':', 1)
    exchange = re.sub(r'[^A-Z]', '', str(exchange or '').upper())
    if exchange not in YAHOO_SUFFIX:
        return ticker if re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,24}', ticker) else None
    suffix = YAHOO_SUFFIX[exchange]
    if suffix in ('.KS', '.KQ') and ticker.startswith('A') and ticker[1:].isdigit():
        ticker = ticker[1:]
    if suffix == '.HK' and ticker.isdigit():
        ticker = ticker.zfill(4)
    ticker = ticker.replace('.', '-') if suffix in ('', '.TO', '.V') else ticker
    return ticker + suffix


def market(symbol):
    suffix = '.' + symbol.rsplit('.', 1)[1] if '.' in symbol else ''
    if suffix in EUROPE:
        return 'EU'
    return MARKET.get(suffix, 'OTHER')


def normalize(raw):
    """One export row -> pipeline company, or None when it has no usable ticker."""
    pick = {}
    for field, names in ALIASES.items():
        for name in names:
            hit = next((v for k, v in raw.items() if k == name or k.startswith(name + ' ')), None)
            if hit not in (None, ''):
                pick[field] = hit
                break
    symbol = yahoo_symbol(pick.get('ticker'), pick.get('exchange'))
    if not symbol:
        return None
    row = {'ticker': symbol, 'source_ticker': str(pick.get('ticker')), 'market': market(symbol)}
    for field in ('name', 'exchange', 'country', 'website', 'description', 'industry', 'isin', 'currency'):
        if pick.get(field) not in (None, ''):
            row[field] = str(pick[field]).strip()
    if pick.get('sic') not in (None, ''):
        row['sic'] = str(pick['sic']).split('.')[0].strip()
    for field in ('market_cap_usd_m', 'revenue_ltm', 'ebit_ltm', 'fcf_ltm', 'net_debt', 'adv_usd_m'):
        value = _number(pick.get(field))
        if value is not None:
            row[field] = value
    return row


def import_file(db, path, origin='Capital IQ screen'):
    rows = [r for r in (normalize(x) for x in read_rows(path)) if r]
    if not rows:
        raise ValueError('No rows with a usable ticker')
    return add(db, rows, origin)


def add(db, rows, origin='manual'):
    stamp = store.now()
    with db:
        for row in rows:
            old = db.execute('SELECT payload FROM pl_universe WHERE ticker=?', (row['ticker'],)).fetchone()
            payload = {**(json.loads(old['payload']) if old else {}), **row, 'origin': origin}
            db.execute('INSERT INTO pl_universe(ticker,payload,imported_at) VALUES(?,?,?) ON CONFLICT(ticker) '
                       'DO UPDATE SET payload=excluded.payload, imported_at=excluded.imported_at',
                       (row['ticker'], json.dumps(payload), stamp))
    return len(rows)


# ---------- stage 2: rules ----------

LISTED = 'research list'  # origin of stocks entered on the Research page
SPAC_NAME = re.compile(r'\b(acquisition|acquisitions) (corp|corporation|company|co|limited|ltd|inc)\b|'
                       r'\bblank check\b|\bspac\b|\bmerger (corp|corporation)\b', re.I)
FUND_NAME = re.compile(r'\b(etf|fund|trust units?|closed[- ]end|income trust|investment trust|unit trust|'
                       r'capital pool|split corp)\b', re.I)
SHELL_TEXT = re.compile(r'\b(shell company|blank check|no (current )?operations|has not (yet )?commenced operations|'
                        r'seeking (a )?(reverse merger|business combination)|capital pool company)\b', re.I)
FUND_INDUSTRY = re.compile(r'asset management|closed-end|investment trusts?|\betf\b|shell compan', re.I)
MIN_MARKET_CAP = 5.0  # USD m, when the export carries market cap
MIN_ADV = 0.02        # USD m average daily value traded, when present


def rule(company, min_market_cap=MIN_MARKET_CAP):
    """Return (status, reason): 'pass' or 'drop'. Deliberately conservative: unclear cases pass to triage.
    Companies the user listed by hand are always researched."""
    if company.get('origin') == LISTED:
        return 'pass', ''
    name, text = company.get('name', ''), company.get('description', '')
    if company.get('sic') == '6770' or SPAC_NAME.search(name):
        return 'drop', 'SPAC or blank check'
    if company['ticker'].endswith('.P.V') or re.search(r'\.P$', company.get('source_ticker', '')):
        return 'drop', 'capital pool company'
    if SHELL_TEXT.search(text):
        return 'drop', 'shell or no operations (description)'
    if FUND_NAME.search(name) or FUND_INDUSTRY.search(company.get('industry', '')) or company.get('sic') in ('6726', '6722'):
        return 'drop', 'fund, trust or shell industry'
    if company.get('revenue_ltm') is not None and company['revenue_ltm'] <= 0:
        return 'drop', 'no revenue'
    if company.get('market_cap_usd_m') is not None and company['market_cap_usd_m'] < min_market_cap:
        return 'drop', f'market cap below USD {min_market_cap:g}m'
    if company.get('adv_usd_m') is not None and company['adv_usd_m'] < MIN_ADV:
        return 'drop', 'illiquid'
    return 'pass', ''


def apply_rules(db, min_market_cap=MIN_MARKET_CAP):
    counts = {}
    rows = db.execute('SELECT ticker, payload FROM pl_universe').fetchall()
    with db:
        for r in rows:
            status, reason = rule({**json.loads(r['payload']), 'ticker': r['ticker']}, min_market_cap)
            db.execute('UPDATE pl_universe SET rule_status=?, rule_reason=? WHERE ticker=?', (status, reason, r['ticker']))
            counts[reason or 'pass'] = counts.get(reason or 'pass', 0) + 1
    return counts


# ---------- plain company lists (tickers, Exchange:Ticker or names) ----------

SECONDARY = {'FRA', 'MUN', 'BER', 'STU', 'DUS', 'HAM', 'HAN', 'GER', 'CXA', 'VIE', 'EBS', 'IOB', 'PNK', 'OTC'}
TICKERISH = re.compile(r'^(?:[A-Za-z]{2,10}:)?[A-Z0-9][A-Z0-9.\-]{0,14}$')


def plain_lines(path):
    """First non-empty cell of each row, for files without a ticker + name header."""
    path = Path(path)
    if path.suffix.lower() in ('.xlsx', '.xlsm'):
        import openpyxl
        sheet = openpyxl.load_workbook(path, read_only=True, data_only=True).active
        cells = [next((c for c in row if c not in (None, '')), None) for row in sheet.iter_rows(values_only=True)]
    else:
        text = path.read_bytes().decode('utf-8-sig', errors='replace')
        cells = [next((c for c in row if c.strip()), None) for row in csv.reader(io.StringIO(text))]
    return [str(c).strip() for c in cells if c not in (None, '') and str(c).strip()]


def yahoo_search(query):
    import yfinance
    return [q for q in yfinance.Search(query, max_results=6).quotes if q.get('quoteType') == 'EQUITY']


def resolve_lines(lines, search=None):
    """Each line -> {'ticker', 'name', 'input', 'note'}; unresolved lines get ticker None.
    Tickers pass through (Exchange:Ticker is converted); names are looked up on Yahoo, preferring the
    home listing over Frankfurt/OTC duplicates."""
    search = search or yahoo_search
    out, seen = [], set()
    for raw in lines:
        text = raw.strip().strip('"').strip()
        if not text or text.lower() in ('ticker', 'company', 'name', 'symbol', 'company name'):
            continue
        bare = TICKERISH.match(text) and '.' not in text and ':' not in text
        if TICKERISH.match(text) and not bare:
            symbol = yahoo_symbol(text)
            try:
                hits = search(symbol)
            except Exception:
                hits = None
            exact = [h for h in hits or [] if h.get('symbol', '').upper() == (symbol or '').upper()]
            if hits is not None and not exact:
                row = {'ticker': None, 'name': None, 'input': text, 'note': f'{symbol} not found on Yahoo Finance'}
            else:
                row = {'ticker': symbol, 'name': (exact[0].get('longname') or exact[0].get('shortname')) if exact else None,
                       'input': text, 'note': 'ticker'}
        elif bare and text.isupper() or bare and text.isdigit():
            # A bare symbol may be a US ticker or a home-market code (CXZ -> CXZ.AX, 6479 -> 6479.T).
            try:
                hits = search(text)
            except Exception:
                hits = []
            exact = [h for h in hits if h.get('symbol', '').upper() == text.upper()]
            local = [h for h in hits if h.get('symbol', '').split('.')[0].upper() == text.upper()
                     and h.get('exchange') not in SECONDARY]
            pick = (exact or local or [None])[0]
            row = {'ticker': pick['symbol'] if pick else text.upper(),
                   'name': (pick.get('longname') or pick.get('shortname')) if pick else None, 'input': text,
                   'note': f"ticker on {pick.get('exchange')}" if pick else 'ticker (not confirmed on Yahoo)'}
        else:
            try:
                hits = search(text)
            except Exception as exc:
                hits, error = [], str(exc)[:80]
            else:
                error = ''
            home = [h for h in hits if h.get('exchange') not in SECONDARY] or hits
            if home:
                h = home[0]
                others = ', '.join(x['symbol'] for x in home[1:3])
                row = {'ticker': h['symbol'], 'name': h.get('longname') or h.get('shortname'), 'input': text,
                       'note': f"name match on {h.get('exchange')}" + (f'; also {others}' if others else '')}
            else:
                row = {'ticker': None, 'name': None, 'input': text, 'note': error or 'no listed company found'}
        if row['ticker'] and row['ticker'] in seen:
            continue
        seen.add(row['ticker'])
        if row['ticker']:
            row['market'] = market(row['ticker'])
        out.append(row)
    return out
