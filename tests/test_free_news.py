import json,tempfile,unittest
from equity_research import app,improvement,free_news as news,research_sources as src

class FreeNewsTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.db=app.connect(self.tmp.name);improvement.initialize(self.db)
 def tearDown(self):self.db.close();self.tmp.cleanup()
 def test_idempotent_and_edit_only_managed(self):
  src.save(self.db,'CCLD','document','https://example.com/report')
  news.register(self.db,'CCLD');first=len(src.sources(self.db,'CCLD'));news.register(self.db,'CCLD')
  self.assertEqual(first,len(src.sources(self.db,'CCLD')))
  news.save_profile(self.db,'CCLD',['CareCloud'],['new topic']);news.register(self.db,'CCLD')
  self.assertEqual(len(src.sources(self.db,'CCLD')),6)
  self.assertTrue(any(s['url']=='https://example.com/report' for s in src.sources(self.db,'CCLD')))
 def test_gdelt_leads_dates_dedup_no_article_fetch(self):
  news.register(self.db,'CCLD');s=next(s for s in src.sources(self.db,'CCLD') if s['kind']=='gdelt' and s['relation']=='industry')
  rows=[dict(title='Industry adoption',url='https://example.com/a?utm_source=x',seendate='20250101T120000Z'),dict(title='Duplicate',url='https://example.com/a',seendate='20250101T120000Z'),dict(title='Future',url='https://example.com/b',seendate='20990101T120000Z')]
  calls=[]
  def fetch(url,agent):calls.append(url);return json.dumps(dict(articles=rows)).encode()
  src.collect_source(self.db,self.tmp.name,s,fetcher=fetch)
  docs=self.db.execute('SELECT * FROM disclosures').fetchall()
  self.assertEqual(len(calls),1);self.assertEqual(len(docs),1)
  self.assertEqual(docs[0]['scope'],'snippet');self.assertEqual(docs[0]['relation'],'industry');self.assertIsNone(docs[0]['published_at'])
  self.assertEqual(src.profile(self.db,docs[0]['id'])['observed_by_provider'],'2025-01-01')
 def test_globe_filters_other_companies(self):
  news.register(self.db,'CCLD');s=next(s for s in src.sources(self.db,'CCLD') if s['kind']=='press_feed')
  raw=b'<rss><channel><item><title>CareCloud launch</title><link>https://example.com/a</link><description>Product news</description></item><item><title>Other company</title><link>https://example.com/b</link></item></channel></rss>'
  src.collect_source(self.db,self.tmp.name,s,fetcher=lambda u,a:raw)
  docs=self.db.execute('SELECT * FROM disclosures').fetchall();self.assertEqual(len(docs),1)
  self.assertEqual(src.profile(self.db,docs[0]['id'])['perspective'],'management press release')
 def test_provider_failure_reported(self):
  news.register(self.db,'CCLD');s=next(s for s in src.sources(self.db,'CCLD') if s['kind']=='gdelt')
  out=src.collect_source(self.db,self.tmp.name,s,fetcher=lambda u,a:b'Rate limited')
  self.assertEqual(out[0]['status'],'failed')
 def test_unknown_ticker_requires_names(self):
  self.assertEqual(news.register(self.db,'UNKNOWN'),[])
  with self.assertRaises(ValueError):news.save_profile(self.db,'UNKNOWN',[],['AI'])

 def test_rate_limit_cooldown_skips_more_provider_calls(self):
  from urllib.error import HTTPError
  news.register(self.db,'CCLD');sources=[s for s in src.sources(self.db,'CCLD') if s['kind']=='gdelt']
  calls=[]
  def fetch(url,agent):
   calls.append(url);raise HTTPError(url,429,'Too many requests',{},None)
  src.collect_source(self.db,self.tmp.name,sources[0],fetcher=fetch)
  result=src.collect_source(self.db,self.tmp.name,sources[1],fetcher=fetch)
  self.assertEqual(len(calls),1);self.assertIn('cooldown',result[0]['error'])
