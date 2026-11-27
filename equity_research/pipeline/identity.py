"""Stage 3: identity map. Ticker -> Yahoo profile, SEC CIK, LEI, EDINET code, DART code. No AI.

Runs before triage so that triage reads Yahoo's public business summary rather than Capital IQ text.
"""
import csv
import io
import json
import os
import time
import zipfile
from pathlib import Path

from . import store

CACHE = Path(__file__).resolve().parents[2] / '.cache' / 'identity'
PROFILE_FIELDS = ('longName', 'shortName', 'website', 'longBusinessSummary', 'sector', 'industry', 'country',
                  'currency', 'financialCurrency', 'marketCap', 'quoteType', 'exchange', 'totalRevenue',
                  'ebitda', 'freeCashflow', 'sharesOutstanding', 'regularMarketPrice', 'fullTimeEmployees')


def _cached(name, url, ttl=86400 * 7, headers=None, fetch=None):
    from .. import app
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if path.exists() and time.time() - path.stat().st_mtime < ttl:
        return path.read_bytes()
    raw = (fetch or (lambda u: app.fetch(u, 'EquityResearch identity', headers=headers)))(url)
    path.write_bytes(raw)
    return raw


def sec_ciks(fetch=None):
    agent = os.environ.get('SEC_USER_AGENT') or 'EquityResearch personal research'
    raw = _cached('sec_tickers.json', 'https://www.sec.gov/files/company_tickers.json', 86400,
                  {'User-Agent': agent}, fetch)
    return {r['ticker'].upper(): int(r['cik_str']) for r in json.loads(raw).values()}


def edinet_codes(fetch=None):
    """EDINET's code list is a free download (no API key): securities code -> EDINET code."""
    raw = _cached('edinetcode.zip', 'https://disclosure2dl.edinet-fsa.go.jp/searchdocument/codelist/Edinetcode.zip',
                  fetch=fetch)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        text = z.read(z.namelist()[0]).decode('cp932', errors='replace')
    rows = list(csv.reader(io.StringIO(text)))
    out = {}
    for row in rows[2:]:
        if len(row) > 11 and row[11].strip():
            out[row[11].strip()[:4]] = row[0].strip()
    return out


def dart_codes(fetch=None):
    """OpenDART corp codes need the free OPENDART_API_KEY: stock code -> corp code."""
    key = os.environ.get('OPENDART_API_KEY')
    if not key:
        return None
    raw = _cached('dart_corpcode.zip', f'https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={key}', fetch=fetch)
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        root = ET.fromstring(z.read(z.namelist()[0]))
    return {n.findtext('stock_code').strip(): n.findtext('corp_code') for n in root.iter('list')
            if (n.findtext('stock_code') or '').strip()}


def lei_for(company, fetch=None):
    """GLEIF (free): by ISIN when the export has one. No name-only guessing."""
    isin = company.get('isin')
    if not isin:
        return None
    from .. import app
    raw = (fetch or (lambda u: app.fetch(u, 'EquityResearch identity')))(
        f'https://api.gleif.org/api/v1/lei-records?filter%5Bisin%5D={isin}')
    data = json.loads(raw).get('data') or []
    return data[0]['id'] if data else None


def yahoo_profile(symbol, factory=None):
    if factory is None:
        import yfinance
        factory = yfinance.Ticker
    info = factory(symbol).get_info() or {}
    return {k: info.get(k) for k in PROFILE_FIELDS if info.get(k) is not None}


def resolve(company, lookups, factory=None, fetch=None):
    symbol = company['ticker']
    out = {'yahoo': symbol, 'market': company.get('market')}
    try:
        out['profile'] = yahoo_profile(symbol, factory)
    except Exception as exc:
        out['profile'] = {}
        out['profile_error'] = str(exc)[:200]
    base = symbol.split('.')[0]
    if company.get('market') == 'US' or out['profile'].get('financialCurrency') == 'USD':
        cik = lookups['sec'].get(base.upper()) if lookups.get('sec') else None
        if cik:
            out['cik'] = cik
    if company.get('market') == 'JP' and lookups.get('edinet'):
        out['edinet'] = lookups['edinet'].get(base[:4])
    if company.get('market') == 'KR' and lookups.get('dart'):
        out['dart'] = lookups['dart'].get(base)
    if company.get('market') == 'AU':
        out['asx'] = base
    if company.get('market') == 'HK':
        out['hkex'] = base.zfill(5)
    try:
        lei = lei_for(company, fetch)
        if lei:
            out['lei'] = lei
    except Exception:
        pass
    return out


def run(db, tickers=None, factory=None, fetch=None, progress=print, refresh=False):
    from concurrent.futures import ThreadPoolExecutor
    rows = store.universe(db, 'pass')
    if tickers:
        rows = [r for r in rows if r['ticker'] in set(tickers)]
    if not refresh:
        done = {r[0] for r in db.execute('SELECT ticker FROM pl_identity')}
        rows = [r for r in rows if r['ticker'] not in done]
    if not rows:
        return 0
    markets = {r.get('market') for r in rows}
    lookups = {}
    for name, needed, loader in (('sec', 'US', sec_ciks), ('edinet', 'JP', edinet_codes), ('dart', 'KR', dart_codes)):
        if needed in markets or name == 'sec':
            try:
                lookups[name] = loader(fetch)
            except Exception as exc:
                progress(f'{name} code list unavailable: {exc}')
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda r: (r, resolve(r, lookups, factory, fetch)), rows))
    with db:
        for row, out in results:
            db.execute('INSERT OR REPLACE INTO pl_identity VALUES(?,?,?)', (row['ticker'], json.dumps(out), store.now()))
    progress(f'identity: {len(results)} companies')
    return len(results)
