import json
import tempfile
import unittest
from equity_research import app,improvement,research_sources as src

class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=app.connect(self.tmp.name);improvement.initialize(self.db)
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def source(self,kind='rss',url='https://example.com/feed'):
        src.save(self.db,'MU',kind,url,notes='test provenance')
        return src.sources(self.db,'MU')[0]
    def test_feed_download_failure_retains_labeled_snippet(self):
        feed=b'<rss><channel><item><title>Capacity update</title><link>https://example.com/article</link><description>Qualified capacity has increased.</description></item></channel></rss>'
        def fetch(url,agent):
            if url.endswith('feed'):return feed
            raise ValueError('paywall')
        out=src.collect_source(self.db,self.tmp.name,self.source(),fetcher=fetch)
        self.assertTrue(any(r.get('status')=='article_failed' for r in out))
        d=self.db.execute('SELECT * FROM disclosures').fetchone()
        self.assertEqual(d['scope'],'snippet');self.assertIsNone(d['published_at'])
        self.assertEqual(src.profile(self.db,d['id'])['kind'],'rss')
    def test_atom_download_and_dedup(self):
        feed=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Results</title><link href="https://example.com/article"/><updated>2025-01-02T12:00:00Z</updated></entry></feed>'
        def fetch(url,agent):return feed if url.endswith('feed') else b'New product adoption increased with recurring service revenue.'
        s=self.source()
        src.collect_source(self.db,self.tmp.name,s,fetcher=fetch);src.collect_source(self.db,self.tmp.name,s,fetcher=fetch)
        self.assertEqual(self.db.execute('SELECT count(*) FROM disclosures').fetchone()[0],1)
    def test_fred_bounded_and_vintage_labeled(self):
        s=self.source('fred','INDPRO');csv=('DATE,INDPRO\n'+'\n'.join(f'2025-01-01,{i}' for i in range(300))).encode()
        out=src.collect_source(self.db,self.tmp.name,s,fetcher=lambda u,a:csv)
        text=self.db.execute('SELECT content FROM disclosure_chunks').fetchone()[0]
        self.assertIn('last 240 of 300',text);self.assertIn('NOT point-in-time',text)
        self.assertEqual(self.db.execute('SELECT scope FROM disclosures').fetchone()[0],'excerpt')
    def test_untrusted_feed_entities_rejected(self):
        out=src.collect_source(self.db,self.tmp.name,self.source(),fetcher=lambda u,a:b'<!DOCTYPE x><rss/>')
        self.assertEqual(out[0]['status'],'failed')
    def test_transcript_and_research_preserve_perspective(self):
        for kind in ('transcript','research'):
            source=dict(kind=kind,relation='competitor',perspective='long thesis',notes='Disclosed position')
            r=src.ingest(self.db,self.tmp.name,'MU',b'Customer concentration remains a material issue.',kind,'https://example.com/'+kind,source,'2025-01-01')
            self.assertEqual(src.profile(self.db,r['document_id'])['perspective'],'long thesis')
    def test_invalid_series_identifier(self):
        with self.assertRaises(ValueError):self.source('fred','../../secret')
    def test_explicit_cik_connector_preserves_annual_type(self):
        s=self.source('sec','1110607')
        data=dict(name='Koil Energy',filings=dict(recent=dict(form=['10-K'],filingDate=['2025-03-01'],accessionNumber=['0001110607-25-000001'],primaryDocument=['annual.htm'])))
        def fetch(url,agent):
            return json.dumps(data).encode() if 'submissions' in url else b'Annual report with financial statements and operating results.'
        out=src.collect_source(self.db,self.tmp.name,s,contact='test@example.com',fetcher=fetch)
        self.assertEqual(self.db.execute('SELECT doc_type FROM disclosures').fetchone()[0],'annual')
        self.assertIn('/1110607/000111060725000001/annual.htm',out[0]['url'])
    def test_index_follows_reports_and_records_failed_links(self):
        s=self.source('index','https://example.com/results')
        page=b'<a href="/report.pdf">Annual report</a><a href="/missing.pdf">Earnings presentation</a>'
        def fetch(url,agent):
            if url.endswith('/results'):return page
            if url.endswith('/missing.pdf'):raise ValueError('missing document')
            return b'Annual report. Customer adoption increased and cash generation improved.'
        out=src.collect_source(self.db,self.tmp.name,s,fetcher=fetch)
        self.assertTrue(any(r.get('status')=='index_coverage' and r['selected']==2 for r in out))
        self.assertTrue(any(r.get('status')=='failed' for r in out))
        self.assertEqual(self.db.execute('SELECT count(*) FROM disclosures').fetchone()[0],2)
        self.assertEqual(src.health(self.db,'MU')[0]['status'],'partial / failed')
    def test_news_search_never_claims_article_download(self):
        s=self.source('news_search')
        feed=b'<rss><channel><item><title>MU capacity</title><link>https://news.google.com/rss/articles/123</link><description>Headline summary</description></item></channel></rss>'
        calls=[]
        def fetch(url,agent):calls.append(url);return feed
        src.collect_source(self.db,self.tmp.name,s,fetcher=fetch)
        self.assertEqual(len(calls),1)
        self.assertEqual(self.db.execute('SELECT scope FROM disclosures').fetchone()[0],'snippet')
    def test_discovery_is_idempotent_and_preserves_existing_sources(self):
        s=self.source('index','https://example.com/results')
        page=b'<a href="https://cdn.example.com/report.pdf">Annual report</a>'
        src.discover_registered(self.db,'MU',fetcher=lambda u,a:page)
        src.discover_registered(self.db,'MU',fetcher=lambda u,a:page)
        self.assertEqual(len(src.sources(self.db,'MU')),2)
    def test_discovery_excludes_noise_and_external_html(self):
        from equity_research.source_discovery import discover
        page=b'<a href="/privacy.pdf">Privacy report</a><a href="http://example.com/report.pdf">Report</a><a href="https://other.com/news">News</a><a href="https://cdn.example.com/results.pdf#page=2">Results</a>'
        links=discover(page,'https://example.com/')
        self.assertEqual([x['url'] for x in links],['https://cdn.example.com/results.pdf'])
    def test_sec_event_exhibit_is_collected(self):
        s=self.source('sec','1110607')
        data=dict(name='Koil Energy',filings=dict(recent=dict(form=['8-K'],filingDate=['2025-03-01'],accessionNumber=['0001110607-25-000001'],primaryDocument=['event.htm'])))
        def fetch(url,agent):
            if 'submissions' in url:return json.dumps(data).encode()
            if url.endswith('index.json'):return b'{"directory":{"item":[{"name":"ex99-1.htm"}]}}'
            return ('Results announcement document '+url).encode()
        out=src.collect_source(self.db,self.tmp.name,s,contact='test@example.com',fetcher=fetch)
        self.assertEqual(sum(bool(x.get('document_id')) for x in out),2)
        self.assertIn('results',[r[0] for r in self.db.execute('SELECT doc_type FROM disclosures')])
    def test_fetch_decodes_gzip_with_public_url_checks(self):
        import gzip
        from unittest.mock import patch,MagicMock
        response=MagicMock();response.__enter__.return_value=response
        response.read.return_value=gzip.compress(b'<html>Annual report</html>')
        opener=MagicMock();opener.open.return_value=response
        with patch.object(app,'public_url') as check,patch.object(app,'build_opener',return_value=opener):
            self.assertEqual(app.fetch('https://example.com/report','test'),b'<html>Annual report</html>')
            check.assert_called_once_with('https://example.com/report')
    def test_extensionless_publisher_reports(self):
        from equity_research.source_discovery import discover
        for base,href in [('https://www.groupetva.ca/','/fichier/378/telecharger'),('https://www.aena.es/','/sites/Satellite?blobwhere=123&ssbinary=true')]:
            links=discover(f'<a href="{href}">English version</a>'.encode(),base)
            self.assertEqual(len(links),1)
            self.assertTrue(links[0]['terminal'])
