import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone

from equity_research import app, improvement, ir_mapper as m, llm, research_sources as src

TODAY = date.today().isoformat()  # local date: the collector drops items dated after today


def feed(day=TODAY, n=3):
    items = ''.join(f'<item><title>Acme results {i}</title><link>https://ir.acme.com/news/{i}</link>'
                    f'<pubDate>{day}T00:00:00Z</pubDate></item>' for i in range(n))
    return f'<rss><channel>{items}</channel></rss>'.encode()


SITE = {
    'https://www.acme.com': b'<html><title>Acme Widgets</title><body>Acme makes widgets.'
                            b'<a href="https://ir.acme.com/">Investors</a><a href="/products">Products</a>'
                            b'<a href="https://other.com/investors">Other investors</a></body></html>',
    'https://ir.acme.com/': b'<html><head><title>Acme Investor Relations</title>'
                            b'<link rel="alternate" type="application/rss+xml" href="/rss"></head><body>Acme Corp IR.'
                            b'<a href="/results">Financial results</a><a href="/results-copy">Results</a></body></html>',
    'https://ir.acme.com/results': b'<html><title>Results</title><body>Acme quarterly results 2026-08-01 2026-05-01'
                                   b'<a href="/q2.pdf">Q2</a></body></html>',
    'https://ir.acme.com/rss': feed(),
}
SITE['https://ir.acme.com/results-copy'] = SITE['https://ir.acme.com/results']
ACME = {'ticker': 'ACME', 'name': 'Acme Corp', 'website': 'www.acme.com'}


def fetcher(site):
    calls = []

    def fetch(url, agent):
        calls.append(url)
        if url in site:
            return site[url]
        raise ValueError('404')
    fetch.calls = calls
    return fetch


def classifier(labels, ir_found=True):
    def complete(request):
        listing = request['messages'][0]['content'][0]['text'] if isinstance(request['messages'][0]['content'], list) \
            else request['messages'][0]['content']
        out = []
        for i, line in enumerate(l for l in listing.splitlines() if l.startswith('[')):
            for needle, role, conf in labels:
                if needle in line:
                    out.append({'index': i, 'role': role, 'confidence': conf})
        return llm.Completion(json.dumps({'sources': out, 'ir_found': ir_found, 'note': 'test'}))
    return complete


class SeedTests(unittest.TestCase):
    def test_follows_ir_subdomain_and_feed_but_not_other_sites(self):
        fetch = fetcher(SITE)
        found, problem = m.seed(ACME, fetch)
        urls = {c['url'] for c in found}
        self.assertEqual(problem, '')
        self.assertIn('https://ir.acme.com/', urls)
        self.assertIn('https://ir.acme.com/rss', urls)
        self.assertNotIn('https://other.com/investors', fetch.calls)
        # Identical content under a second URL is kept once.
        self.assertEqual(len({c['url'] for c in found if 'results' in c['url']}), 1)
        rss = next(c for c in found if c['url'].endswith('/rss'))
        self.assertEqual((rss['type'], rss['items']), ('feed', 3))

    def test_no_website(self):
        self.assertEqual(m.seed({'ticker': 'X'}, fetcher({})), ([], 'no website'))

    def test_dated_articles_are_not_crawled(self):
        site = {'https://www.acme.com': b'<html><title>Acme</title><a href="/news/20261109-18957/">IR news item</a>'
                                        b'<a href="/press/2026-10-acme-reports-q3-results">Q3 results release</a><a href="/ir/">IR</a></html>'}
        fetch = fetcher(site)
        m.seed(ACME, fetch)
        self.assertNotIn('https://www.acme.com/news/20261109-18957/', fetch.calls)
        self.assertNotIn('https://www.acme.com/press/2026-10-acme-reports-q3-results', fetch.calls)
        self.assertIn('https://www.acme.com/ir/', fetch.calls)

    def test_site_key_handles_country_domains(self):
        self.assertEqual(m.site_key('ir.nabtesco.co.jp'), 'nabtesco.co.jp')
        self.assertEqual(m.site_key('www.example.com.au'), 'example.com.au')
        self.assertEqual(m.site_key('www.perma-fix.com'), 'perma-fix.com')


class ClassifyVerifyTests(unittest.TestCase):
    def test_model_cannot_add_urls_or_roles(self):
        candidates = [{'url': 'https://ir.acme.com/', 'type': 'page'}]

        def complete(request):
            return llm.Completion(json.dumps({'sources': [{'index': 0, 'role': 'ir_home', 'confidence': 2},
                                                          {'index': 5, 'role': 'news', 'confidence': 1},
                                                          {'index': 0, 'role': 'made_up', 'confidence': 1}],
                                              'ir_found': True, 'note': 'x'}))
        labelled, found, _ = m.classify(ACME, candidates, complete)
        self.assertEqual([(s['url'], s['role'], s['confidence']) for s in labelled], [('https://ir.acme.com/', 'ir_home', 1.0)])

    def test_verify_rules(self):
        old = (datetime.now(timezone.utc) - timedelta(days=900)).date().isoformat()
        self.assertEqual(m.verify({'role': 'rss_news', 'type': 'feed', 'items': 4, 'newest': old})[0], False)
        self.assertEqual(m.verify({'role': 'rss_news', 'type': 'feed', 'items': 4, 'newest': TODAY})[0], True)
        self.assertEqual(m.verify({'role': 'ir_home', 'type': 'page', 'names_company': False})[1],
                         'off-site page does not name the company')
        self.assertTrue(m.verify({'role': 'ir_home', 'type': 'page', 'names_company': False, 'own_site': True})[0])
        self.assertEqual(m.verify({'role': 'results_library', 'type': 'page', 'names_company': True,
                                   'pdf_links': 0, 'dated_items': 1})[0], False)
        self.assertEqual(m.verify({'role': 'news', 'type': 'page', 'names_company': True, 'confidence': 0.3,
                                   'pdf_links': 4})[1], 'low confidence')
        self.assertEqual(m.verify({'role': 'governance', 'type': 'page', 'names_company': True})[0], False)


class DbCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = app.connect(self.tmp.name)
        improvement.initialize(self.db)
        m.initialize(self.db)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()


class MapTests(DbCase):
    def test_map_without_search_when_ir_found(self):
        def search(*a, **k):
            raise AssertionError('search must not run when IR was found')
        result = m.map_company(ACME, fetcher(SITE), classifier([('ir.acme.com/rss', 'rss_news', 0.9),
                                                               ('ir.acme.com/results', 'results_library', 0.8),
                                                               ('www.acme.com ', 'irrelevant', 0.9)]), search)
        self.assertEqual(result['status'], 'mapped')
        self.assertEqual(sorted(s['role'] for s in result['accepted']), ['results_library', 'rss_news'])

    def test_search_fallback_keeps_only_tool_returned_urls(self):
        site = {'https://acme-investors.com/': SITE['https://ir.acme.com/'], 'https://acme-investors.com/rss': feed()}
        company = {'ticker': 'ACME', 'name': 'Acme Corp', 'website': None}

        def search(prompt, **options):
            return ('https://acme-investors.com/ and https://fake.example/ir',
                    {'https://acme-investors.com/news/1', 'https://www.wikipedia.org/acme'})
        fetch = fetcher(site)
        result = m.map_company(company, fetch, classifier([('acme-investors.com/rss', 'rss_news', 0.9)]), search)
        self.assertEqual(result['method'], 'search')
        self.assertEqual([s['url'] for s in result['accepted']], ['https://acme-investors.com/rss'])
        self.assertFalse(any('fake.example' in u for u in fetch.calls))

    def test_store_replaces_mapper_sources_and_keeps_manual_ones(self):
        src.save(self.db, 'ACME', 'rss', 'https://manual.example/feed', notes='manual')
        first = m.map_company(ACME, fetcher(SITE), classifier([('ir.acme.com/rss', 'rss_news', 0.9)]))
        m.store(self.db, first)
        second = m.map_company(ACME, fetcher(SITE), classifier([('ir.acme.com/results', 'results_library', 0.9)]))
        m.store(self.db, second)
        urls = sorted(s['url'] for s in src.sources(self.db, 'ACME'))
        self.assertEqual(urls, ['https://ir.acme.com/results', 'https://manual.example/feed'])
        self.assertEqual(m.status(self.db, 'ACME')[0]['status'], 'mapped')

    def test_hand_registered_url_is_not_taken_over(self):
        src.save(self.db, 'ACME', 'rss', 'https://ir.acme.com/rss', notes='manual')
        for _ in range(2):
            m.store(self.db, m.map_company(ACME, fetcher(SITE), classifier([('ir.acme.com/rss', 'rss_news', 0.9)])))
        [only] = src.sources(self.db, 'ACME')
        self.assertEqual(only['notes'], 'manual')

    def test_bot_blocked_site_is_reported_not_bypassed(self):
        def fetch(url, agent):
            from urllib.error import HTTPError
            raise HTTPError(url, 403, 'Forbidden', {}, None)
        result = m.map_company(ACME, fetch, classifier([]), lambda p, **o: ('', set()))
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('www.acme.com', result['note'])

    def test_unreachable_company(self):
        result = m.map_company(ACME, fetcher({}), classifier([]), lambda p, **o: ('', set()))
        self.assertEqual(result['status'], 'unreachable')

    def test_map_many_stops_on_usage_limit(self):
        def complete(request):
            raise llm.LLMError('limit', 'rate_limit', 429)
        notes = []
        results = m.map_many(self.db, [ACME, {**ACME, 'ticker': 'ACME2'}], workers=1, fetcher=fetcher(SITE),
                             complete=complete, progress=notes.append)
        self.assertEqual(results, [])
        self.assertTrue(notes[0].startswith('Stopped'))
        self.assertEqual(m.due_for_mapping(self.db, ['ACME']), ['ACME'])


class PollHealTests(DbCase):
    def mapped(self):
        result = m.map_company(ACME, fetcher(SITE), classifier([('ir.acme.com/rss', 'rss_news', 0.9)]))
        m.store(self.db, result)
        return src.sources(self.db, 'ACME')[0]

    def run_at(self, source, when, result):
        with self.db:
            self.db.execute('INSERT INTO improvement_source_runs(source_id,created_at,result) VALUES(?,?,?)',
                            (source['id'], when.isoformat(), json.dumps(result)))

    def test_poll_collects_due_feed_once_a_day(self):
        self.mapped()
        site = {**SITE, **{f'https://ir.acme.com/news/{i}': f'Acme announcement {i} body text.'.encode() for i in range(3)}}
        out = m.poll(self.db, self.tmp.name, fetcher=fetcher(site), progress=lambda s: None)
        self.assertEqual(out['changed'], ['ACME'])
        again = m.poll(self.db, self.tmp.name, fetcher=fetcher(site), progress=lambda s: None)
        self.assertEqual(again['changed'], [])  # not due yet

    def test_three_failures_queue_remap(self):
        source = self.mapped()
        start = datetime.now(timezone.utc) - timedelta(days=3)
        for i in range(3):
            self.run_at(source, start + timedelta(days=i), [{'url': source['url'], 'status': 'failed', 'error': '404'}])
        self.assertIn('3 failed checks', m.remap_reason(self.db, 'ACME'))

    def test_quiet_source_queues_remap(self):
        source = self.mapped()
        start = datetime.now(timezone.utc) - timedelta(days=200)
        for i in range(4):  # new material every 10 days, then nothing for ~170 days
            self.run_at(source, start + timedelta(days=10 * i), [{'url': f'https://ir.acme.com/n{i}', 'document_id': f'd{i}',
                                                                  'status': 'ready'}])
        self.assertIn('quiet for', m.remap_reason(self.db, 'ACME'))

    def test_old_map_queues_remap(self):
        self.mapped()
        later = datetime.now(timezone.utc) + timedelta(days=91)
        self.assertIn('older than 90 days', m.remap_reason(self.db, 'ACME', later))
        self.assertIsNone(m.remap_reason(self.db, 'ACME'))


if __name__ == '__main__':
    unittest.main()
