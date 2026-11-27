import tempfile,unittest
from unittest.mock import patch
from equity_research import app,improvement,research_sources as src,news_articles as news

TEXT='Vishay Precision develops force sensors for industrial measurement. Customer qualification and product adoption determine manufacturing demand and capacity utilization. '
HTML=('<html><head><title>Vishay Precision launches new sensors</title><meta property="article:published_time" content="2026-01-01T12:00:00Z"></head><body><article><h1>Vishay Precision launches new sensors</h1>'+''.join('<p>'+TEXT+str(i)+'</p>' for i in range(12))+'</article></body></html>').encode()
class ArticleTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.db=app.connect(self.tmp.name);improvement.initialize(self.db)
  self.lead=src.ingest(self.db,self.tmp.name,'VPG',b'Vishay Precision launches new sensors. Discovery lead only.','Vishay Precision launches new sensors','https://news.google.com/rss/articles/test',dict(kind='news_search',relation='company',perspective='unknown'),'2026-01-01','snippet')
 def tearDown(self):self.db.close();self.tmp.cleanup()
 def test_extract_and_cache_keeps_lead(self):
  calls=[]
  def fetch(url):calls.append(url);return HTML,url
  result=news.collect(self.db,self.tmp.name,'VPG',fetcher=fetch,resolver=lambda u:'https://publisher.example/article')
  self.assertEqual(result[0]['status'],'collected')
  doc=self.db.execute('SELECT * FROM disclosures WHERE id=?',(result[0]['document_id'],)).fetchone()
  self.assertEqual(doc['scope'],'excerpt');self.assertEqual(doc['published_at'],'2026-01-01')
  self.assertEqual(src.profile(self.db,doc['id'])['lead_id'],self.lead['document_id'])
  self.assertEqual(news.collect(self.db,self.tmp.name,'VPG',fetcher=fetch),[]);self.assertEqual(len(calls),1)
 def test_failure_preserves_snippet_and_cools_down(self):
  def fail(u):raise ValueError('blocked')
  result=news.collect(self.db,self.tmp.name,'VPG',resolver=fail)
  self.assertEqual(result[0]['status'],'article_failed')
  self.assertEqual(self.db.execute('SELECT count(*) FROM disclosures').fetchone()[0],1)
  self.assertEqual(news.collect(self.db,self.tmp.name,'VPG',resolver=fail),[])
 def test_paywall_rejected(self):
  raw=HTML.replace(b'</head>',b'<script type="application/ld+json">{"isAccessibleForFree":false}</script></head>')
  with self.assertRaisesRegex(ValueError,'paywalled'):news.extract(raw,'https://example.com')
 def test_wrong_article_rejected(self):
  with self.assertRaisesRegex(ValueError,'match'):news.extract(HTML,'https://example.com','Nuclear reactor permit awarded cleanup funding')
 def test_challenge_and_short_pages_rejected(self):
  for raw in [b'<title>Just a moment</title>',b'<html>Subscribe</html>']:
   with self.assertRaises(ValueError):news.extract(raw,'https://example.com')
 def test_google_destination_validated(self):
  with patch('equity_research.news_articles.app.public_url') as guard,patch('googlenewsdecoder.gnewsdecoder',return_value={'success':True,'decoded_url':'https://publisher.example/article'}):
   self.assertEqual(news.resolve('https://news.google.com/rss/articles/id'),'https://publisher.example/article')
   self.assertEqual(guard.call_count,2)
 def test_robots_disallow_stops_publisher_fetch(self):
  with patch('equity_research.news_articles.app.public_url'),patch('equity_research.news_articles.app.fetch',return_value=b'User-agent: *\nDisallow: /private'):
   client=news.PublisherClient()
   with self.assertRaisesRegex(ValueError,'disallows'):client.allowed('https://example.com/private/article')
