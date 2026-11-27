"""IR source map: find, verify, poll and self-heal each company's investor-relations sources.

Per company (see docs/UNIVERSE_PIPELINE.md, stage 4b):
  1. seed      no AI   website -> common IR paths/hosts -> page and feed candidates (two levels)
  2. classify  Haiku   one call labels candidates by role; it may only pick listed URLs
  3. search    Claude  web search, only when step 1 found no IR page; only tool-returned URLs
  4. verify    no AI   company named on page, feeds fresh, libraries link to documents
  5. poll      no AI   accepted sources go into the existing registry and collector
  6. heal      no AI   repeated failures, quiet sources and 90-day age queue a re-map

Usage:
  python -m equity_research.ir_mapper map CXZ.AX PESI          # map named tickers
  python -m equity_research.ir_mapper map --universe --limit 50
  python -m equity_research.ir_mapper poll                      # collect due sources, queue re-maps
  python -m equity_research.ir_mapper status [TICKER]
"""
import argparse
import json
import os
import re
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import app, llm

VERSION = 'ir-mapper-v1'
DATA_DIR = os.environ.get('EQUITY_RESEARCH_DATA_DIR', str(Path.home() / 'Library/Application Support/EquityResearch'))
AGENT = 'EquityResearch IR mapper'
MAX_FETCHES = 20          # pages fetched per company while seeding
MAX_CANDIDATES = 40       # candidates shown to the classifier
FEED_MAX_AGE = 548        # days (18 months)
MIN_CONFIDENCE = 0.5
REMAP_AFTER = 90          # days
FAILURES_TO_REMAP = 3
ROLES = ('ir_home', 'news', 'results_library', 'presentations', 'events_webcasts',
         'rss_news', 'rss_filings', 'governance', 'irrelevant')
POLLED = {'ir_home': 'index', 'news': 'index', 'results_library': 'index', 'presentations': 'index',
          'events_webcasts': 'index', 'rss_news': 'rss', 'rss_filings': 'rss'}
POLL_EVERY = {'rss': timedelta(days=1), 'index': timedelta(days=7)}
IR_PATHS = ('/investors', '/investor-relations', '/investor', '/ir', '/en/ir', '/ir/', '/en/investors',
            '/en/investor-relations', '/shareholders', '/investor-centre', '/investor-center', '/en/ir/library')
IR_SUBDOMAINS = ('ir', 'investors', 'investor')
# Hosts that serve IR pages or feeds for many issuers (followed even though off-domain).
IR_HOSTS = re.compile(r'(^|\.)(q4cdn\.com|q4ir\.com|q4web\.com|gcs-web\.com|globenewswire\.com|businesswire\.com|'
                      r'prnewswire\.com|eqs-news\.com|eqs\.com|investis\.com|euroland\.com|irpages\d*\.|'
                      r'stockdividendscreener|announcements\.asx\.com\.au|hkexnews\.hk|newsfilecorp\.com|'
                      r'accesswire\.com|notified\.com|issuerdirect\.com|otcmarkets\.com)', re.I)
IR_WORDS = re.compile(r'investor|shareholder|\bir\b|/ir/|financial|result|report|presentation|webcast|event|'
                      r'news|press|release|announcement|filing|quarter|annual|earnings|library|rss|feed|'
                      r'決算|ir資料|株主|投資家|ニュース|투자|공시|投資者|公告|actionnaires|investisseurs|aktionär|'
                      r'investoren|inversores|azionisti|beleggers', re.I)
SKIP = re.compile(r'privacy|cookie|terms|login|signin|sign-in|careers?|jobs|contact|mailto:|tel:|javascript:|'
                  r'comments/feed|\.(css|js|png|jpe?g|gif|svg|ico|woff2?|zip|mp4)(\?|$)', re.I)
# Single dated articles (/news/20261109-18957/) are documents for the poller, not pages to map.
ARTICLE = re.compile(r'/[^/?]*\d{6,}[^/?]*/?(\?|$)|/20\d\d-[01]\d-[a-z][^/?]*/?(\?|$)', re.I)
DOC = re.compile(r'\.pdf(\?|$)|/static-files/|download|/files?/|attachment', re.I)
DATE = re.compile(r'\b(20\d\d[-/.](0?[1-9]|1[0-2])[-/.]\d{1,2}|\d{1,2}[ ./-](jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[ ./-]20\d\d|'
                  r'(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2},? 20\d\d|20\d\d年\d{1,2}月)', re.I)
SUFFIXES = re.compile(r'\b(inc|corp|corporation|co|company|ltd|limited|plc|ag|sa|se|nv|n\.v|ab|asa|as|oyj|spa|s\.p\.a|'
                      r'holdings?|group|the|k\.k|kk|bhd|berhad|pty|llc|lp)\b\.?', re.I)


def now():
    return datetime.now(timezone.utc)


def initialize(db):
    from .research_sources import initialize as sources
    sources(db)
    db.executescript('''CREATE TABLE IF NOT EXISTS ir_map(ticker TEXT PRIMARY KEY, status TEXT, mapped_at TEXT,
        remap_reason TEXT, payload TEXT)''')


# ---------- 1. seed (no AI) ----------

class _Page(HTMLParser):
    """Links, feeds, <title> and visible text of one HTML page."""
    def __init__(self):
        super().__init__()
        self.links, self.feeds, self.title, self.text = [], [], '', []
        self._a, self._skip, self._in_title = None, 0, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ('script', 'style', 'noscript'):
            self._skip += 1
        elif tag == 'title':
            self._in_title = True
        elif tag == 'a' and a.get('href'):
            self._a = {'href': a['href'], 'text': a.get('title') or ''}
        elif tag == 'link' and a.get('href') and re.search(r'rss|atom', a.get('type') or '', re.I):
            self.feeds.append({'href': a['href'], 'text': a.get('title') or 'feed'})

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript') and self._skip:
            self._skip -= 1
        elif tag == 'title':
            self._in_title = False
        elif tag == 'a' and self._a:
            self.links.append(self._a)
            self._a = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        if self._a is not None:
            self._a['text'] += ' ' + data
        if data.strip():
            self.text.append(data.strip())


def parse_page(raw):
    page = _Page()
    page.feed(raw.decode('utf-8', errors='replace'))
    return page


def site_key(host):
    """Registrable-domain approximation: example.com, example.co.jp, example.com.au."""
    parts = (host or '').lower().split('.')
    if parts and parts[0] == 'www':
        parts = parts[1:]
    if len(parts) >= 3 and parts[-2] in ('co', 'com', 'net', 'org', 'ne', 'or', 'ac', 'gov') and len(parts[-1]) == 2:
        return '.'.join(parts[-3:])
    return '.'.join(parts[-2:])


def root_url(website):
    website = (website or '').strip()
    if not website:
        return None
    if '://' not in website:
        website = 'https://' + website
    parts = urlsplit(website)
    if not parts.hostname:
        return None
    return urlunsplit(('https', parts.hostname, '', '', ''))


def clean(url, base):
    target = urljoin(base, url.strip().strip('"\''))
    parts = urlsplit(target)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        return None
    return urlunsplit(('https', parts.hostname.lower(), parts.path or '/', parts.query, ''))


def name_tokens(name):
    """Distinctive words of a company name, for 'does this page name the company' checks."""
    words = re.findall(r'[\w&-]+', SUFFIXES.sub(' ', name or ''), re.U)
    return [w.lower() for w in words if len(w) >= 3][:3]


def names_company(text, company):
    low = text.lower()
    tokens = name_tokens(company.get('name'))
    code = company['ticker'].split('.')[0].lower()
    return bool(tokens and tokens[0] in low) or bool(re.search(r'\b' + re.escape(code) + r'\b', low) and len(code) >= 3)


def describe(url, raw, company, via=''):
    """Compact facts about one fetched page or feed, as the classifier and verifier see them."""
    if raw.lstrip()[:5] in (b'<?xml', b'<rss ', b'<rss>', b'<feed') or b'<rss' in raw[:400] or b'<feed' in raw[:400]:
        try:
            items = app.parse_feed(raw)
        except Exception as exc:
            return {'url': url, 'type': 'feed', 'error': str(exc)[:120], 'via': via}
        dates = sorted((i['published_at'] or '')[:10] for i in items if i.get('published_at'))
        return {'url': url, 'type': 'feed', 'items': len(items), 'newest': dates[-1] if dates else None,
                'titles': [i['title'][:80] for i in items[:4]], 'via': via,
                'names_company': names_company(' '.join(i['title'] + ' ' + i['content'] for i in items[:20]), company)}
    if raw.lstrip().startswith(b'%PDF'):
        return {'url': url, 'type': 'document', 'via': via}
    page = parse_page(raw)
    text = ' '.join(page.text)
    hrefs = [clean(link['href'], url) for link in page.links]
    return {'url': url, 'type': 'page', 'title': ' '.join(page.title.split())[:120], 'via': via,
            'snippet': text[:240], 'pdf_links': sum(1 for h in hrefs if h and DOC.search(h)),
            'dated_items': len(DATE.findall(text)), 'names_company': names_company(page.title + ' ' + text, company)}


def seed(company, fetcher):
    """Fetch the website, likely IR entry points and IR-looking links (two levels, bounded)."""
    base = root_url(company.get('website'))
    if not base:
        return [], 'no website'
    website = company['website'] if '://' in company['website'] else 'https://' + company['website']
    start = clean(website, base) or base
    if urlsplit(website).path in ('', '/') and not website.endswith('/'):
        start = base  # bare domain: keep it as given
    key = site_key(urlsplit(base).hostname)
    # Real links first (feeds before pages); guessed IR paths and hosts only with budget left.
    links, guesses = [(start, 'website', 0)], [(base + p, 'common IR path', 1) for p in IR_PATHS]
    guesses += [(f'https://{sub}.{key}/', 'common IR host', 1) for sub in IR_SUBDOMAINS]
    seen, hashes, found, fetches, errors, blocked = set(), set(), {}, 0, 0, set()
    while (links or guesses) and fetches < MAX_FETCHES:
        url, via, depth = (links or guesses).pop(0)
        if url in seen:
            continue
        seen.add(url)
        fetches += 1
        try:
            raw = fetcher(url, AGENT)
        except Exception as exc:
            errors += 1
            if getattr(exc, 'code', None) in (401, 403, 429):
                blocked.add(urlsplit(url).hostname)  # bot protection: recorded, never worked around
            continue
        fingerprint = app.digest(raw)
        if fingerprint in hashes:
            continue  # same page under another URL (redirects, aliases)
        hashes.add(fingerprint)
        info = describe(url, raw, company, via)
        info['own_site'] = site_key(urlsplit(url).hostname) == key
        found[url] = info
        if info['type'] != 'page':
            continue
        page = parse_page(raw)
        for feed in page.feeds:
            target = clean(feed['href'], url)
            if target and target not in seen and not SKIP.search(target):
                links.insert(0, (target, 'feed link on ' + url, depth + 1))
        if depth >= 2:
            continue
        for link in page.links:
            target = clean(link['href'], url)
            if not target or target in seen or SKIP.search(target) or DOC.search(target) or ARTICLE.search(target):
                continue
            label = ' '.join(link['text'].split())
            target_host = urlsplit(target).hostname
            if not (site_key(target_host) == key or IR_HOSTS.search(target_host)):
                continue
            if re.search(r'rss|atom|/feed(/|$|\?)', target, re.I):
                links.insert(0, (target, f'feed link "{label[:40]}" on {url}', depth + 1))
            elif IR_WORDS.search(target + ' ' + label):
                links.append((target, f'link "{label[:40]}" on {url}', depth + 1))
    note = f"blocked by {', '.join(sorted(blocked))}" if blocked else ''
    if not found:
        return [], note or f'website unreachable ({errors} failed fetches)'
    return list(found.values()), note


# ---------- 2. classify (one Haiku call) ----------

SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['sources', 'ir_found', 'note'],
          'properties': {
              'sources': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                          'required': ['index', 'role', 'confidence'],
                          'properties': {'index': {'type': 'integer'}, 'role': {'type': 'string', 'enum': list(ROLES)},
                                         'confidence': {'type': 'number'}}}},
              'ir_found': {'type': 'boolean'}, 'note': {'type': 'string'}}}

SYSTEM = ('You map a listed company\'s investor-relations sources. You receive numbered candidate pages and feeds that '
          'code fetched. Label each useful candidate with one role. Use only the given indexes; never invent URLs. '
          'Roles: ir_home (investor relations landing page), news (press releases or announcements list), '
          'results_library (financial results, annual/quarterly reports, filings list), presentations (investor '
          'presentations), events_webcasts (earnings calls, webcasts, AGM), rss_news (feed of company news), '
          'rss_filings (feed of filings or regulatory announcements), governance (board, policies, AGM documents only), '
          'irrelevant (product, marketing, blog, comments, careers, another company). Prefer the most specific page per '
          'role; skip near-duplicates. A WordPress comments feed or product blog is irrelevant. confidence is 0 to 1. '
          'ir_found is true only if some candidate is the issuer\'s own investor material. note: one short sentence.')


def classify_prompt(company, candidates):
    lines = [f"Company: {company.get('name') or company['ticker']} | ticker {company['ticker']} | "
             f"website {company.get('website') or 'unknown'}", '', 'Candidates:']
    for i, c in enumerate(candidates):
        if c['type'] == 'feed':
            lines.append(f"[{i}] FEED {c['url']} | items {c.get('items')} | newest {c.get('newest')} | "
                         f"titles: {' / '.join(c.get('titles') or [])}")
        else:
            lines.append(f"[{i}] PAGE {c['url']} | title: {c.get('title', '')} | pdf links {c.get('pdf_links', 0)} | "
                         f"dates {c.get('dated_items', 0)} | names company {c.get('names_company')} | found via {c.get('via')} | "
                         f"text: {c.get('snippet', '')[:160]}")
    return '\n'.join(lines)


def classify(company, candidates, complete=None):
    complete = complete or llm.complete
    shown = [c for c in candidates if c['type'] in ('page', 'feed') and not c.get('error')][:MAX_CANDIDATES]
    if not shown:
        return [], False, 'no readable candidates'
    result = complete({'model': os.environ.get('EQUITY_RESEARCH_IR_MODEL', 'claude-sonnet-5-5'), 'system': SYSTEM,
                       'messages': [{'role': 'user', 'content': classify_prompt(company, shown)}],
                       'max_tokens': 2000, 'json_schema': SCHEMA})
    from .model_json import parse
    data, _ = parse(result.text)
    if not isinstance(data, dict):
        raise llm.LLMError('IR classifier returned no JSON object', 'error')
    labelled, used = [], set()
    for item in data.get('sources') or []:
        i, role = item.get('index'), item.get('role')
        if not isinstance(i, int) or not 0 <= i < len(shown) or role not in ROLES or i in used:
            continue  # out-of-list indexes are dropped: the model cannot add URLs
        used.add(i)
        labelled.append({**shown[i], 'role': role, 'confidence': max(0.0, min(1.0, float(item.get('confidence') or 0)))})
    return labelled, bool(data.get('ir_found')), str(data.get('note') or '')[:300]


# ---------- 3. search fallback ----------

def search_seeds(company, search=None):
    """Web search for the IR site. Seeds come only from hosts the search tool itself returned:
    the company's own domain, IR-named hosts, or hosts the model points to that the tool also returned."""
    search = search or llm.web_search
    prompt = (f"Search the web for the official investor relations website of "
              f"{company.get('name') or company['ticker']} (ticker {company['ticker']}). "
              "Then answer with the investor relations URL.")
    text, consulted = search(prompt, max_uses=2)
    own = site_key(urlsplit(root_url(company.get('website')) or '').hostname) if company.get('website') else None
    tokens = [w.replace('-', '') for w in name_tokens(company.get('name'))[:2]]
    hosts = []
    for url in sorted(consulted):
        host = urlsplit(url).hostname or ''
        if not host or host in hosts or re.search(r'(^|\.)sec\.gov$|wikipedia|linkedin|yahoo|bloomberg|reuters', host):
            continue
        if (own and site_key(host) == own) or any(tok and tok in host.replace('-', '') for tok in tokens):
            hosts.append(host)
    return [f'https://{h}/' for h in hosts[:3]]


# ---------- 4. verify (no AI) ----------

def verify(source, today=None):
    """Return (ok, reason). Checks run on the facts gathered when the candidate was fetched."""
    today = (today or now()).date()
    if source['role'] in ('irrelevant', 'governance'):
        return False, 'not polled'
    if source.get('confidence', 1) < MIN_CONFIDENCE:
        return False, 'low confidence'
    if source['type'] == 'feed':
        if not source.get('items'):
            return False, 'feed has no items'
        if source.get('newest'):
            try:
                age = (today - datetime.fromisoformat(source['newest']).date()).days
            except ValueError:
                age = None
            if age is not None and age > FEED_MAX_AGE:
                return False, f'feed stale ({age} days)'
        return True, 'feed parsed'
    if not (source.get('names_company') or source.get('own_site')):
        return False, 'off-site page does not name the company'
    if source['role'] in ('results_library', 'presentations', 'news') and \
            source.get('pdf_links', 0) < 1 and source.get('dated_items', 0) < 2:
        return False, 'no documents or dated items'
    return True, 'page verified'


# ---------- orchestration ----------

def map_company(company, fetcher=None, complete=None, search=None):
    """Steps 1-4 for one company. Pure: no database writes, safe to run in threads."""
    fetcher = fetcher or app.fetch
    candidates, problem = seed(company, fetcher)
    method = 'rules'
    labelled, ir_found, note = classify(company, candidates, complete) if candidates else ([], False, problem)
    if not ir_found:
        try:
            seeds = search_seeds(company, search)
        except llm.LLMError as exc:
            if exc.code in (401, 402, 429):
                raise
            seeds = []
        extra = []
        for url in seeds:
            found, why = seed({**company, 'website': url}, fetcher)
            extra += found
            if why.startswith('blocked'):
                problem = why
        if extra:
            method = 'search'
            known = {c['url'] for c in candidates}
            candidates += [c for c in extra if c['url'] not in known]
            labelled, ir_found, note = classify(company, candidates, complete)
    accepted, rejected = [], []
    for source in labelled:
        ok, reason = verify(source)
        (accepted if ok else rejected).append({**source, 'check': reason})
    status = 'mapped' if accepted else 'blocked' if problem.startswith('blocked') else \
        'unreachable' if problem and not candidates else 'no_ir'
    return {'ticker': company['ticker'], 'name': company.get('name'), 'website': company.get('website'),
            'status': status, 'method': method, 'note': (problem + '. ' if status == 'blocked' and note and note != problem else '') + (note or problem), 'candidates': len(candidates),
            'accepted': accepted, 'rejected': [{k: r[k] for k in ('url', 'role', 'check')} for r in rejected],
            'mapped_at': now().isoformat(), 'version': VERSION}


def _mapper_sources(db, ticker):
    from .research_sources import sources
    return [s for s in sources(db, ticker) if (s.get('validation') or {}).get('mapper') == VERSION]


def store(db, result):
    """Replace this mapper's sources for the company (manual sources are kept) and record the map."""
    from .research_sources import save, sources
    old = _mapper_sources(db, result['ticker'])
    with db:
        db.executemany('DELETE FROM improvement_sources WHERE id=?', [(s['id'],) for s in old])
    manual = {(s['kind'], s['url'].rstrip('/')) for s in sources(db, result['ticker'])}
    for source in result['accepted']:
        kind = POLLED[source['role']]
        if (kind, source['url'].rstrip('/')) in manual:
            continue  # already registered by hand: leave that entry and its history alone
        save(db, result['ticker'], kind, source['url'], notes=f"IR mapper: {source['role']} ({source.get('via', '')})",
             validation={'mapper': VERSION, 'role': source['role'], 'confidence': source['confidence'],
                         'check': source['check'], 'checked_at': result['mapped_at']})
    with db:
        db.execute('INSERT OR REPLACE INTO ir_map VALUES(?,?,?,?,?)',
                   (result['ticker'], result['status'], result['mapped_at'], None, json.dumps(result)))


def map_many(db, companies, workers=4, fetcher=None, complete=None, search=None, progress=print):
    """Map companies in parallel (network-bound); writes happen on this thread. Stops on usage limits."""
    results = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(map_company, c, fetcher, complete, search): c for c in companies}
        for future, company in futures.items():
            try:
                result = future.result()
            except llm.LLMError as exc:
                if exc.code in (401, 402, 429):
                    progress(f"Stopped: {exc}. Rerun later; mapped companies are kept.")
                    pool.shutdown(cancel_futures=True)
                    break
                result = {'ticker': company['ticker'], 'status': 'error', 'note': str(exc)[:200], 'accepted': [],
                          'rejected': [], 'mapped_at': now().isoformat(), 'version': VERSION}
            except Exception as exc:
                result = {'ticker': company['ticker'], 'status': 'error', 'note': str(exc)[:200], 'accepted': [],
                          'rejected': [], 'mapped_at': now().isoformat(), 'version': VERSION}
            store(db, result)
            results.append(result)
            progress(f"{result['ticker']}: {result['status']} · {len(result['accepted'])} sources · {result.get('note', '')}")
    return results


# ---------- 5. poll and 6. self-heal ----------

def _runs(db, source_id, limit=40):
    rows = db.execute('SELECT created_at, result FROM improvement_source_runs WHERE source_id=? ORDER BY id DESC LIMIT ?',
                      (source_id, limit)).fetchall()
    return [(r['created_at'], json.loads(r['result'])) for r in rows]


def _failed(result):
    docs = [r for r in result if r.get('document_id') or r.get('status') == 'feed_discovered']
    return not docs and any(r.get('status') in ('failed', 'article_failed') for r in result)


def _new_docs(result, index_url=None):
    # The collector also stores a snapshot of each index page; a changed snapshot alone is not new material.
    return sum(1 for r in result if r.get('document_id') and r.get('status') != 'already_registered'
               and r.get('url') != index_url)


def due(db, source, at=None):
    at = at or now()
    runs = _runs(db, source['id'], 1)
    if not runs:
        return True
    return at - datetime.fromisoformat(runs[0][0]) >= POLL_EVERY[source['kind']] - timedelta(hours=1)


def remap_reason(db, ticker, at=None):
    """Why this company's map should be rebuilt, or None."""
    at = at or now()
    row = db.execute('SELECT mapped_at, status FROM ir_map WHERE ticker=?', (ticker,)).fetchone()
    if not row:
        return 'never mapped'
    if at - datetime.fromisoformat(row['mapped_at']) > timedelta(days=REMAP_AFTER):
        return f'older than {REMAP_AFTER} days'
    for source in _mapper_sources(db, ticker):
        runs = _runs(db, source['id'])
        if len(runs) >= FAILURES_TO_REMAP and all(_failed(r) for _, r in runs[:FAILURES_TO_REMAP]):
            return f"{FAILURES_TO_REMAP} failed checks in a row: {source['url']}"
        news = sorted(datetime.fromisoformat(t) for t, r in runs if _new_docs(r, source['url']))
        if len(news) >= 3:
            gap = statistics.median((b - a).total_seconds() for a, b in zip(news, news[1:]))
            quiet = (at - news[-1]).total_seconds()
            if quiet > max(2 * gap, 30 * 86400):
                return f"quiet for {int(quiet // 86400)} days (usual gap {int(gap // 86400)}): {source['url']}"
    return None


def poll(db, root, tickers=None, contact='', fetcher=None, progress=print):
    """Collect due mapper sources through the existing collector; queue re-maps. Returns changed tickers."""
    from .research_sources import collect_source
    fetcher = fetcher or app.fetch
    tickers = tickers or [r[0] for r in db.execute("SELECT ticker FROM ir_map WHERE status='mapped' ORDER BY ticker")]
    changed, remap = [], []
    for ticker in tickers:
        new = 0
        for source in _mapper_sources(db, ticker):
            if not due(db, source):
                continue
            result = collect_source(db, root, source, contact, fetcher, limit=8)
            new += _new_docs(result, source['url'])
        if new:
            changed.append(ticker)
        reason = remap_reason(db, ticker)
        if reason:
            with db:
                db.execute("UPDATE ir_map SET status='remap', remap_reason=? WHERE ticker=?", (reason, ticker))
            remap.append(ticker)
        progress(f"{ticker}: {new} new documents" + (f' · re-map queued ({reason})' if reason else ''))
    return {'changed': changed, 'remap': remap}


def status(db, ticker=None):
    rows = db.execute('SELECT * FROM ir_map' + (' WHERE ticker=?' if ticker else '') + ' ORDER BY ticker',
                      (ticker,) if ticker else ()).fetchall()
    out = []
    for r in rows:
        payload = json.loads(r['payload'])
        out.append({'ticker': r['ticker'], 'status': r['status'], 'mapped_at': r['mapped_at'][:10],
                    'remap_reason': r['remap_reason'], 'method': payload.get('method'),
                    'sources': [{'role': s['role'], 'url': s['url']} for s in payload.get('accepted', [])],
                    'note': payload.get('note')})
    return out


# ---------- company lookup ----------

def lookup(ticker, known=None):
    """Name and website: from the universe row when present, else Yahoo Finance."""
    known = dict(known or {})
    if str(known.get('name') or '').upper() == ticker.upper():
        known.pop('name')
    if known.get('website') and known.get('name'):
        return {'ticker': ticker, **known}
    try:
        import yfinance
        info = yfinance.Ticker(ticker).info or {}
    except Exception:
        info = {}
    return {'ticker': ticker, 'name': known.get('name') or info.get('longName') or info.get('shortName') or ticker,
            'website': known.get('website') or info.get('website')}


RETRY_UNMAPPED = 30  # days before a blocked, unreachable or no-IR company is tried again


def due_for_mapping(db, tickers, at=None):
    at = at or now()
    rows = {r['ticker']: r for r in db.execute('SELECT ticker, status, mapped_at FROM ir_map')}
    def due(t):
        row = rows.get(t)
        if row is None or row['status'] in ('remap', 'error'):
            return True
        return row['status'] != 'mapped' and \
            at - datetime.fromisoformat(row['mapped_at']) > timedelta(days=RETRY_UNMAPPED)
    return [t for t in tickers if due(t)]


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m equity_research.ir_mapper', description=__doc__.split('\n')[0])
    parser.add_argument('--data-dir', default=DATA_DIR)
    subs = parser.add_subparsers(dest='command', required=True)
    m = subs.add_parser('map', help='map IR sources for tickers or the saved universe')
    m.add_argument('tickers', nargs='*')
    m.add_argument('--universe', action='store_true', help='every ticker in the improvement universe')
    m.add_argument('--limit', type=int, default=0)
    m.add_argument('--force', action='store_true', help='re-map even if already mapped')
    m.add_argument('--workers', type=int, default=4)
    p = subs.add_parser('poll', help='collect due sources and queue re-maps')
    p.add_argument('tickers', nargs='*')
    d = subs.add_parser('daily', help='map new or broken companies in the universe, then poll (for the scheduler)')
    d.add_argument('--workers', type=int, default=4)
    s = subs.add_parser('status')
    s.add_argument('ticker', nargs='?')
    args = parser.parse_args(argv)
    db = app.connect(args.data_dir)
    from . import improvement
    improvement.initialize(db)
    initialize(db)
    from .pipeline.store import use_sec_contact
    use_sec_contact(db)
    if args.command == 'map':
        universe = {row['ticker']: row for row in improvement.universe(db)}
        tickers = [improvement.ticker(t) for t in args.tickers] or (sorted(universe) if args.universe else [])
        if not tickers:
            parser.error('name tickers or pass --universe')
        if not args.force:
            tickers = due_for_mapping(db, tickers)
        if args.limit:
            tickers = tickers[:args.limit]
        companies = [lookup(t, universe.get(t)) for t in tickers]
        map_many(db, companies, workers=args.workers)
    elif args.command == 'daily':
        print(f'--- {now().isoformat()} daily IR run', flush=True)
        universe = {row['ticker']: row for row in improvement.universe(db)}
        todo = due_for_mapping(db, sorted(universe))
        if todo:
            map_many(db, [lookup(t, universe.get(t)) for t in todo], workers=args.workers,
                     progress=lambda s: print(s, flush=True))
        contact = os.environ.get('SEC_USER_AGENT', '')
        print(json.dumps(poll(db, args.data_dir, None, contact, progress=lambda s: print(s, flush=True))), flush=True)
    elif args.command == 'poll':
        contact = os.environ.get('SEC_USER_AGENT', '')
        print(json.dumps(poll(db, args.data_dir, [improvement.ticker(t) for t in args.tickers] or None, contact)))
    else:
        print(json.dumps(status(db, args.ticker), indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()
