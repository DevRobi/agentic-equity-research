"""Stage 6: regulator documents into the shared document store. No AI.

US      SEC submissions (existing 'sec' source kind: annual, quarterly, 8-K/6-K exhibits)
AU      ASX announcements: annual (4E), half-year (4D), quarterly (4C), presentations
EU      ESEF annual report (inline XBRL XHTML) from filings.xbrl.org
JP      EDINET annual securities report PDF (needs EDINET_API_KEY); TDnet via the IR map
KR      OpenDART filings list + main document (needs OPENDART_API_KEY)
CA, HK  covered by the IR map (SEDAR+ and HKEXnews have no public API)

Every company that reaches this stage is also added to the research universe, so the daily IR
mapper covers it and the deep-research worker can run on it.
"""
import io
import json
import os
import re
import zipfile
from datetime import date, timedelta
from html import unescape

from .. import app, disclosures, improvement
from . import store

MAX_DOCS = 80
ASX_TYPES = [
    (re.compile(r'appendix 4e|annual report|full year (statutory )?accounts|preliminary final', re.I), 'annual'),
    (re.compile(r'appendix 4d|half[- ]?year(ly)? (report|accounts|results)|interim (report|financial)', re.I), 'interim'),
    (re.compile(r'appendix 4c|quarterly (activit|cash|report|update)|4c quarterly', re.I), 'results'),
    (re.compile(r'presentation|investor (day|update|briefing)|webinar', re.I), 'presentation'),
    (re.compile(r'results|earnings|trading update|guidance', re.I), 'results'),
]


def _ingest(db, root, ticker, raw, title, url, day, doc_type):
    return disclosures.ingest(db, root, issuer_id=improvement.issuer(ticker), title=title[:300], url=url,
                              published_at=day, raw=raw, doc_type=doc_type, relation='company', allow_ai=True,
                              scope='full_text')


def ensure_research_universe(db, ticker, name):
    """Add to the improvement universe (IR mapper, deep research) without overwriting manual entries."""
    improvement.initialize(db)
    if not db.execute('SELECT 1 FROM improvement_universe WHERE ticker=?', (ticker,)).fetchone():
        improvement.save_universe(db, [{'ticker': ticker, 'name': name or ticker, 'origin': 'universe pipeline'}])


# ---------- US: SEC (every filing that matters, five years back) ----------

YEARS = 5
SEC_FORMS = {
    '10-K': 'annual', '10-K/A': 'annual', '20-F': 'annual', '20-F/A': 'annual', '40-F': 'annual',
    '10-Q': 'interim', '10-Q/A': 'interim',
    '8-K': 'announcement', '6-K': 'announcement',
    'DEF 14A': 'regulatory', 'S-1': 'regulatory', 'S-3': 'regulatory', 'F-1': 'regulatory', 'F-3': 'regulatory',
}
# 8-K items worth reading: results, Reg FD (presentations), material agreements, acquisitions, other events,
# leadership changes, impairments.
EIGHT_K_ITEMS = ('2.02', '7.01', '1.01', '2.01', '8.01', '5.02', '2.06', '2.05')


def sec_filings(data, years=YEARS, today=None):
    """Filings to collect from an EDGAR submissions document, newest first."""
    today = today or date.today()
    since = (today - timedelta(days=365 * years + 30)).isoformat()
    r = data.get('filings', {}).get('recent', {})
    out, proxies = [], 0
    for i, form in enumerate(r.get('form', [])):
        kind = SEC_FORMS.get(form)
        day = r['filingDate'][i]
        if not kind or day < since or day > today.isoformat():
            continue
        items = (r.get('items') or [''] * len(r['form']))[i] or ''
        if form == '8-K' and not any(code in items for code in EIGHT_K_ITEMS):
            continue
        if form == 'DEF 14A':
            proxies += 1
            if proxies > 2:
                continue
        if form == '8-K' and '2.02' in items:
            kind = 'results'
        out.append({'form': form, 'date': day, 'kind': kind, 'acc': r['accessionNumber'][i],
                    'document': r['primaryDocument'][i], 'report_date': (r.get('reportDate') or [''] * len(r['form']))[i],
                    'items': items})
    return out


def sec(db, root, ticker, cik, contact, fetch, years=YEARS):
    """Every 10-K, 10-Q, 20-F, 40-F, results/Reg-FD 8-K and 6-K (with press-release and presentation exhibits),
    recent proxies and registration statements for the last five years. Already stored files are skipped."""
    import time
    def get(url):
        time.sleep(0.12)  # SEC asks for at most 10 requests per second
        return fetch(url)
    cik = int(cik)
    data = json.loads(get(f'https://data.sec.gov/submissions/CIK{cik:010d}.json'))
    name = data.get('name', ticker)
    seen = {r[0] for r in db.execute('SELECT url FROM disclosures WHERE issuer_id=?', (improvement.issuer(ticker),))}
    out = []
    for f in sec_filings(data, years):
        if not re.fullmatch(r'[0-9-]+', f['acc']) or not re.fullmatch(r'[\w.-]+', f['document'] or ''):
            continue
        base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{f['acc'].replace('-', '')}/"
        target = base + f['document']
        title = f"{name} {f['form']} {f['report_date'] or f['date']}"
        if target not in seen:
            try:
                out.append({'url': target, **_ingest(db, root, ticker, get(target), title, target, f['date'], f['kind'])})
            except Exception as exc:
                out.append({'url': target, 'status': 'failed', 'error': str(exc)[:200]})
        if f['form'] in ('8-K', '6-K'):
            try:
                index = json.loads(get(base + 'index.json'))
            except Exception as exc:
                out.append({'url': base, 'status': 'failed', 'error': 'exhibit index: ' + str(exc)[:150]})
                continue
            for item in index.get('directory', {}).get('item', []):
                exhibit = item.get('name', '')
                if not re.search(r'ex.?99|exhibit.?99|press|presentation', exhibit, re.I) or \
                        not re.fullmatch(r'[\w.-]+\.(html?|pdf)', exhibit, re.I) or base + exhibit in seen:
                    continue
                kind = 'presentation' if re.search(r'present|slide|deck', exhibit, re.I) else \
                    ('results' if f['kind'] == 'results' or f['form'] == '6-K' else 'announcement')
                try:
                    out.append({'url': base + exhibit, **_ingest(db, root, ticker, get(base + exhibit),
                                f"{name} {f['form']} {f['date']} exhibit {exhibit}", base + exhibit, f['date'], kind)})
                except Exception as exc:
                    out.append({'url': base + exhibit, 'status': 'failed', 'error': str(exc)[:200]})
    return out


# ---------- AU: ASX ----------

def asx_list(code, year, fetch):
    raw = fetch(f'https://www.asx.com.au/asx/v2/statistics/announcements.do?by=asxCode&asxCode={code}&timeframe=Y&year={year}')
    rows = []
    for tr in re.findall(r'<tr.*?</tr>', raw.decode('utf-8', 'replace'), re.S):
        ident = re.search(r'idsId=(\d+)', tr)
        if not ident:
            continue
        cells = [' '.join(unescape(re.sub(r'<[^>]+>', ' ', c)).split()) for c in re.findall(r'<td.*?</td>', tr, re.S)]
        when = re.match(r'(\d\d)/(\d\d)/(\d{4})', cells[0] if cells else '')
        headline = re.sub(r'\s+\d+ pages?.*$', '', cells[2] if len(cells) > 2 else '')
        if when:
            rows.append({'id': ident.group(1), 'date': f'{when.group(3)}-{when.group(2)}-{when.group(1)}',
                         'title': headline})
    return rows


def asx_doc_type(title):
    return next((kind for pattern, kind in ASX_TYPES if pattern.search(title)), None)


def asx(db, root, ticker, code, fetch, months=12 * YEARS):
    since = (date.today() - timedelta(days=30 * months)).isoformat()
    items = []
    for year in range(date.today().year, date.today().year - YEARS - 1, -1):
        try:
            items += [i for i in asx_list(code, year, fetch) if i['date'] >= since]
        except Exception:
            continue
    wanted = [(i, asx_doc_type(i['title'])) for i in items]
    stored = {r[0] for r in db.execute('SELECT title FROM disclosures WHERE issuer_id=?', (improvement.issuer(ticker),))}
    wanted = [(i, kind) for i, kind in wanted if kind and f"{code} {i['title']}" not in stored][:MAX_DOCS]
    out = []
    for item, kind in wanted:
        page = fetch(f"https://www.asx.com.au/asx/v2/statistics/displayAnnouncement.do?display=pdf&idsId={item['id']}")
        pdf_url = re.search(rb'name="pdfURL" value="([^"]+)"', page)
        try:
            if not pdf_url:
                raise ValueError('no PDF link on the ASX announcement page')
            url = pdf_url.group(1).decode()
            out.append({'url': url, **_ingest(db, root, ticker, fetch(url), f"{code} {item['title']}", url, item['date'], kind)})
        except Exception as exc:
            out.append({'url': item['id'], 'status': 'failed', 'error': str(exc)[:200]})
    return out


# ---------- EU: ESEF annual report ----------

def esef(db, root, ticker, lei, fetch):
    query = ('https://filings.xbrl.org/api/filings?filter=%5B%7B%22name%22%3A%22entity.identifier%22%2C%22op%22%3A'
             f'%22eq%22%2C%22val%22%3A%22{lei}%22%7D%5D&sort=-period_end&page%5Bsize%5D={YEARS}')
    out = []
    for f in json.loads(fetch(query)).get('data') or []:
        a = f['attributes']
        if not a.get('report_url'):
            continue
        url = 'https://filings.xbrl.org' + a['report_url']
        day = (a.get('date_added') or a.get('period_end') or '')[:10] or None
        out.append({'url': url, **_ingest(db, root, ticker, fetch(url), f"{ticker} annual report {a.get('period_end')} (ESEF)",
                                          url, day, 'annual')})
    return out


# ---------- JP: EDINET annual report (key) ----------

def edinet(db, root, ticker, code, index, fetch):
    key = os.environ.get('EDINET_API_KEY')
    doc = (index or {}).get(code)
    if not key or not doc:
        return []
    url = f"https://api.edinet-fsa.go.jp/api/v2/documents/{doc['docID']}?type=2&Subscription-Key={key}"
    public = f"https://disclosure2.edinet-fsa.go.jp/WZEK0040.aspx?{doc['docID']}"
    return [{'url': public, **_ingest(db, root, ticker, fetch(url), f"{ticker} 有価証券報告書 {doc.get('periodEnd')}",
                                      public, (doc.get('submitDateTime') or '')[:10] or None, 'annual')}]


# ---------- KR: OpenDART (key) ----------

def dart(db, root, ticker, corp_code, fetch, months=12 * YEARS):
    key = os.environ.get('OPENDART_API_KEY')
    if not key or not corp_code:
        return []
    start = (date.today() - timedelta(days=30 * months)).strftime('%Y%m%d')
    data = json.loads(fetch(f'https://opendart.fss.or.kr/api/list.json?crtfc_key={key}&corp_code={corp_code}'
                            f'&bgn_de={start}&pblntf_ty=A&page_count=100'))
    out = []
    for item in (data.get('list') or [])[:40]:
        report = item.get('rcept_no')
        title = item.get('report_nm', '')
        kind = 'annual' if '사업보고서' in title else 'interim'
        raw = fetch(f'https://opendart.fss.or.kr/api/document.xml?crtfc_key={key}&rcept_no={report}')
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                main = max(z.namelist(), key=lambda n: z.getinfo(n).file_size)
                body = z.read(main)
        except zipfile.BadZipFile:
            continue
        url = f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={report}'
        day = f"{item['rcept_dt'][:4]}-{item['rcept_dt'][4:6]}-{item['rcept_dt'][6:]}"
        out.append({'url': url, **_ingest(db, root, ticker, body, f'{ticker} {title}', url, day, kind)})
    return out


def collect_company(db, root, ticker, ident, contact, fetch, edinet_idx=None):
    market = ident.get('market')
    if ident.get('cik'):
        return sec(db, root, ticker, ident['cik'], contact, fetch)
    if market == 'AU' and ident.get('asx'):
        return asx(db, root, ticker, ident['asx'], fetch)
    if market == 'EU' and ident.get('lei'):
        return esef(db, root, ticker, ident['lei'], fetch)
    if market == 'JP' and ident.get('edinet'):
        return edinet(db, root, ticker, ident['edinet'], edinet_idx, fetch)
    if market == 'KR' and ident.get('dart'):
        return dart(db, root, ticker, ident['dart'], fetch)
    return []


def run(db, root, tickers=None, progress=print, contact=None, fetch=None):
    contact = contact if contact is not None else os.environ.get('SEC_USER_AGENT', '')
    agent = 'EquityResearch filings ' + contact
    fetch = fetch or (lambda u: app.fetch(u, agent))
    tickers = tickers or store.survivors(db)
    edinet_idx = None
    if any(store.identity(db, t).get('market') == 'JP' for t in tickers) and os.environ.get('EDINET_API_KEY'):
        from .financials import edinet_index
        edinet_idx = edinet_index()
    for t in tickers:
        ident = store.identity(db, t)
        ensure_research_universe(db, t, (ident.get('profile') or {}).get('longName') or store.company(db, t).get('name'))
        try:
            results = collect_company(db, root, t, ident, contact, fetch, edinet_idx)
        except Exception as exc:
            results = [{'status': 'failed', 'error': str(exc)[:200]}]
        new = sum(1 for r in results if r.get('document_id') and r.get('status') != 'already_registered')
        failed = sum(1 for r in results if r.get('status') in ('failed', 'extraction_failed'))
        store.log(db, 'filings', t, 'ok' if not failed else 'partial', f'{new} new, {failed} failed')
        progress(f'{t}: filings {new} new' + (f', {failed} failed' if failed else ''))
    return len(tickers)
