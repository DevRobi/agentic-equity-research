"""Agentic investor-relations harvest: everything the company has published, five years back, plus news.

1. crawl     no AI   every mapped IR page (library, results, presentations, news, events): follow pagination,
                     year archives and "older" links on the company's own sites; download every document
                     from the window that is not stored yet; take every item from its RSS feeds.
2. audit     Sonnet  compare what is stored with what a five-year file on this company should contain
                     (annual reports/10-Ks, quarterly or half-year results, results presentations, call
                     transcripts, AGM and investor-day material, major announcements) and list the gaps,
                     with search queries and news topics.
3. fill      Claude  web search per gap; only URLs the search tool itself returned, and only from the
             search company's own sites, regulators, exchanges and newswires; download and store them.
4. news      no AI   Google News, GDELT and wire feeds under the company's own name and topics; articles
                     are fetched in full (headlines stay labelled as leads).

Everything goes through the shared document store, so files found twice are stored once.
"""
import json
import re
from datetime import date
from urllib.parse import urlsplit

from .. import app, disclosures, improvement, llm
from . import store

YEARS = 5
MAX_PAGES = 60
MAX_DOCS = 200
PAGINATION = re.compile(r'([?&](page|p|pg|offset|start|year|yr|fy|y)=\d+|/page/\d+|/(19|20)\d\d/?$|archive|older|'
                        r'previous|next|more|all-news|all-reports|past-|history)', re.I)
ARTICLE = re.compile(r'/(news|press|release|releases|announcement|announcements|media|newsroom|ir-news|'
                     r'investor-news|news-releases|press-releases)/[^?#]*[a-z0-9-]{12,}', re.I)
DOC = re.compile(r'\.(pdf|docx?|xlsx?|pptx?)(\?|$)|/static-files/|/download|/files?/|attachment|getfile|viewer', re.I)
TYPE_WORDS = [
    (re.compile(r'annual report|10-k|20-f|40-f|integrated report|有価証券報告書|appendix 4e|annual financial', re.I), 'annual'),
    (re.compile(r'transcript', re.I), 'transcript'),
    (re.compile(r'presentation|slides|deck|investor day|capital markets day|webcast|決算説明', re.I), 'presentation'),
    (re.compile(r'10-q|interim|half[- ]year|appendix 4d|quarterly report|semi-annual|四半期', re.I), 'interim'),
    (re.compile(r'results|earnings|financial (statements|highlights)|trading update|決算短信|appendix 4c', re.I), 'results'),
]
TRUSTED = re.compile(r'(^|\.)(sec\.gov|asx\.com\.au|hkexnews\.hk|sedarplus\.ca|release\.tdnet\.info|jpx\.co\.jp|'
                     r'disclosure\.edinet-fsa\.go\.jp|dart\.fss\.or\.kr|globenewswire\.com|businesswire\.com|'
                     r'prnewswire\.com|accesswire\.com|newsfilecorp\.com|q4cdn\.com|gcs-web\.com|eqs-news\.com|'
                     r'otcmarkets\.com|londonstockexchange\.com|euronext\.com|filings\.xbrl\.org)$', re.I)


def doc_type(text):
    return next((kind for pattern, kind in TYPE_WORDS if pattern.search(text)), 'other')


def year_ok(text, since):
    years = [int(y) for y in re.findall(r'(?<!\d)(19[89]\d|20[0-4]\d)(?!\d)', text)]
    return not years or max(years) >= since


def date_in(text):
    m = re.search(r'(20\d\d)[-/._]?(0[1-9]|1[0-2])[-/._]?(0[1-9]|[12]\d|3[01])', text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    return None


def stored_urls(db, ticker):
    return {r[0] for r in db.execute('SELECT url FROM disclosures WHERE issuer_id=?', (improvement.issuer(ticker),))}


def ingest(db, root, ticker, raw, title, url, published=None, kind=None):
    return disclosures.ingest(db, root, issuer_id=improvement.issuer(ticker), title=(title or url)[:300], url=url,
                              published_at=published or date_in(url + ' ' + (title or '')),
                              raw=raw, doc_type=kind or doc_type((title or '') + ' ' + url), relation='company',
                              allow_ai=True, scope='full_text')


def crawl(db, root, ticker, fetcher, years=YEARS, max_pages=MAX_PAGES, max_docs=MAX_DOCS, progress=print):
    """Breadth-first over the company's mapped IR pages and feeds; returns stats."""
    from .. import ir_mapper
    sources = ir_mapper._mapper_sources(db, ticker)
    if not sources:
        return {'pages': 0, 'documents': 0, 'note': 'no mapped IR sources'}
    since = date.today().year - years
    keys = {ir_mapper.site_key(urlsplit(s['url']).hostname) for s in sources}
    have = stored_urls(db, ticker)
    queue = [(s['url'], 0) for s in sources if s['kind'] == 'index']
    feeds = [s['url'] for s in sources if s['kind'] == 'rss']
    seen, candidates, pages = set(), {}, 0
    while queue and pages < max_pages:
        url, depth = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            raw = fetcher(url, ir_mapper.AGENT)
        except Exception:
            continue
        pages += 1
        if raw.lstrip()[:5] == b'%PDF-':
            candidates.setdefault(url, url.rsplit('/', 1)[-1])
            continue
        page = ir_mapper.parse_page(raw)
        for link in page.links:
            target = ir_mapper.clean(link['href'], url)
            if not target or target in seen or ir_mapper.SKIP.search(target):
                continue
            host = urlsplit(target).hostname or ''
            if not (ir_mapper.site_key(host) in keys or ir_mapper.IR_HOSTS.search(host)):
                continue
            label = ' '.join(link['text'].split())[:200]
            context = target + ' ' + label
            if not year_ok(context, since):
                continue
            if DOC.search(target) or ARTICLE.search(target):
                candidates.setdefault(target, label)
            elif depth < 3 and (PAGINATION.search(target) or PAGINATION.search(label)
                                or (depth < 2 and ir_mapper.IR_WORDS.search(context))):
                queue.append((target, depth + 1))
    for feed in feeds:
        try:
            for item in app.parse_feed(fetcher(feed, ir_mapper.AGENT)):
                link = ir_mapper.clean(item.get('url') or '', feed)
                if link and year_ok((item.get('published_at') or '') + link, since):
                    candidates.setdefault(link, item.get('title') or '')
        except Exception:
            continue
    new = [(u, t) for u, t in candidates.items() if u not in have][:max_docs]
    added = failed = 0
    for i, (url, title) in enumerate(new, 1):
        try:
            result = ingest(db, root, ticker, fetcher(url, ir_mapper.AGENT), title or url.rsplit('/', 1)[-1], url)
            added += result.get('status') != 'already_registered'
        except Exception:
            failed += 1
        if i % 25 == 0:
            progress(f'{ticker}: IR harvest {i}/{len(new)} documents')
    return {'pages': pages, 'candidates': len(candidates), 'documents': added, 'failed': failed}


AUDIT_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['missing', 'news_aliases', 'news_topics'],
                'properties': {
                    'missing': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                                'required': ['item', 'period', 'query'],
                                'properties': {'item': {'type': 'string'}, 'period': {'type': 'string'},
                                               'query': {'type': 'string'}}}},
                    'news_aliases': {'type': 'array', 'items': {'type': 'string'}},
                    'news_topics': {'type': 'array', 'items': {'type': 'string'}}}}
AUDIT_SYSTEM = (
    'You are a research librarian building a complete five-year research file on a listed company for a senior '
    'analyst. You get the company profile and the list of documents already stored (date, type, title). List what '
    'a complete file should contain but is missing: annual reports or 10-K/20-F for each fiscal year, every '
    'quarterly or half-year results release and report, results presentations, earnings call transcripts (only if '
    'the company holds calls), AGM and investor or capital markets day presentations, and major announcements '
    '(acquisitions, large contracts, financings, guidance changes) you have reason to expect from the stored '
    'documents. Be concrete: one entry per missing document with its fiscal period and a precise web search '
    'query (company name, document, period). At most 15 entries, most important first. Also give up to 4 '
    'news_aliases (company and brand names that identify it in news) and up to 4 news_topics (its key markets, '
    'programs or products). Never invent documents you have no reason to expect.')


def audit(db, ticker, complete=None):
    complete = complete or llm.complete
    ident = store.identity(db, ticker)
    profile = ident.get('profile') or {}
    docs = db.execute("""SELECT published_at, doc_type, title FROM disclosures WHERE issuer_id=? AND status LIKE 'ready%'
        AND title NOT LIKE 'Publisher index snapshot%' AND scope != 'snippet'
        ORDER BY published_at IS NULL, published_at DESC""", (improvement.issuer(ticker),)).fetchall()
    listing = '\n'.join(f"{d['published_at'] or 'undated'} | {d['doc_type']} | {d['title'][:140]}" for d in docs[:400])
    prompt = (f"Company: {profile.get('longName') or ticker} ({ticker}), {profile.get('country', '')}, "
              f"{profile.get('industry', '')}. Website: {profile.get('website', '')}. Today: {date.today().isoformat()}.\n"
              f"Business: {(profile.get('longBusinessSummary') or '')[:800]}\n\n"
              f"Stored documents ({len(docs)}):\n{listing or 'none'}")
    result = complete({'model': store.model('triage'), 'system': AUDIT_SYSTEM, 'max_tokens': 4000,
                       'messages': [{'role': 'user', 'content': prompt}], 'json_schema': AUDIT_SCHEMA})
    from ..model_json import parse
    data, _ = parse(result.text)
    return data if isinstance(data, dict) else {'missing': [], 'news_aliases': [], 'news_topics': []}


def allowed(url, ticker, db):
    from .. import ir_mapper
    host = urlsplit(url).hostname or ''
    own = {ir_mapper.site_key(urlsplit(s['url']).hostname) for s in ir_mapper._mapper_sources(db, ticker)}
    website = (store.identity(db, ticker).get('profile') or {}).get('website')
    if website:
        own.add(ir_mapper.site_key(urlsplit(ir_mapper.root_url(website)).hostname))
    return ir_mapper.site_key(host) in own or bool(TRUSTED.search(host))


def fill(db, root, ticker, missing, fetcher, search=None, max_items=15, per_item=2, progress=print):
    """Web search for each gap; only tool-returned URLs on trusted or company domains are downloaded."""
    search = search or llm.web_search
    name = (store.identity(db, ticker).get('profile') or {}).get('longName') or ticker
    have = stored_urls(db, ticker)
    found = 0
    for gap in (missing or [])[:max_items]:
        query = gap.get('query') or f"{name} {gap.get('item')} {gap.get('period')}"
        try:
            text, consulted = search(f'Find the original document: {query}. Prefer the company investor relations '
                                     'site, regulator or exchange filing, or official newswire. Answer with the URLs.',
                                     max_uses=2)
        except llm.LLMError as exc:
            if store.limit_error(exc):
                raise store.Stop(str(exc)) from exc
            continue
        picked = [u for u in sorted(consulted) if u not in have and allowed(u, ticker, db)][:per_item]
        words = [w for w in re.findall(r'[a-z0-9]{3,}', (gap.get('item', '') + ' ' + gap.get('period', '')).lower())
                 if w not in ('the', 'and', 'for', 'fiscal', 'year', 'quarter')]
        for url in picked:
            try:
                raw = fetcher(url, 'EquityResearch IR harvest')
            except Exception:
                continue
            targets = [(url, raw)]
            if raw.lstrip()[:5] != b'%PDF-':
                # A landing page: follow its PDF links that match the missing document (deck, transcript, report).
                from .. import ir_mapper
                page = ir_mapper.parse_page(raw)
                links = []
                for link in page.links:
                    target = ir_mapper.clean(link['href'], url)
                    label = (link['text'] + ' ' + (target or '')).lower()
                    if target and DOC.search(target) and target not in have and sum(w in label for w in words) >= 2:
                        links.append(target)
                for target in links[:3]:
                    try:
                        targets.append((target, fetcher(target, 'EquityResearch IR harvest')))
                    except Exception:
                        continue
                if len(targets) > 1:
                    targets = targets[1:]  # the linked files are the documents; the landing page is not
            for target, body in targets:
                try:
                    result = ingest(db, root, ticker, body, f"{name} {gap.get('item')} {gap.get('period')}", target,
                                    kind=doc_type(gap.get('item', '') + ' ' + target))
                    if result.get('status') != 'extraction_failed':
                        found += 1
                    have.add(target)
                except Exception:
                    continue
    progress(f'{ticker}: web search filled {found} documents for {min(len(missing or []), max_items)} gaps')
    return found


def news(db, root, ticker, aliases, topics, contact='', progress=print):
    from .. import free_news
    name = (store.identity(db, ticker).get('profile') or {}).get('longName') or ticker
    current = free_news.profile(db, ticker)
    aliases = list(dict.fromkeys([a for a in (current['aliases'] or []) + list(aliases or []) + [name] if a and len(a) > 3]))[:6]
    topics = list(dict.fromkeys((current['topics'] or []) + list(topics or [])))[:6]
    if aliases:
        free_news.save_profile(db, ticker, aliases, topics)
    out = free_news.collect_free(db, root, ticker, contact)
    articles = sum(1 for r in out if r.get('document_id') and r.get('status') != 'already_registered')
    progress(f'{ticker}: news {articles} new items')
    return articles


def run(db, root, tickers, fetcher=None, complete=None, search=None, contact='', progress=print, audit_gaps=True):
    fetcher = fetcher or app.fetch
    for t in tickers:
        stats = crawl(db, root, t, fetcher, progress=progress)
        progress(f"{t}: IR crawl {stats.get('pages', 0)} pages, {stats.get('documents', 0)} new documents"
                 + (f", {stats['failed']} failed" if stats.get('failed') else ''))
        plan = {'missing': [], 'news_aliases': [], 'news_topics': []}
        if audit_gaps:
            try:
                plan = audit(db, t, complete)
                progress(f"{t}: coverage audit found {len(plan.get('missing') or [])} gaps")
                fill(db, root, t, plan.get('missing'), fetcher, search, progress=progress)
            except llm.LLMError as exc:
                if store.limit_error(exc):
                    raise store.Stop(str(exc)) from exc
                progress(f'{t}: coverage audit failed ({exc})')
        try:
            news(db, root, t, plan.get('news_aliases'), plan.get('news_topics'), contact, progress)
        except Exception as exc:
            progress(f'{t}: news failed ({str(exc)[:120]})')
        store.log(db, 'harvest', t, 'ok', json.dumps(stats))
