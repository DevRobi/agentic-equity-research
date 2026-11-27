import json,tempfile,unittest
from equity_research import app,improvement,research_sources as src,international_filings as intl
class GlobalFilingsTests(unittest.TestCase):
 def test_tdnet_exact_issuer(self):
  raw=b'<table><tr><td class="kjCode">74090</td><td><a href="a.pdf">Results</a></td></tr><tr><td class="kjCode">62680</td><td><a href="b.pdf">Results</a></td></tr></table>'
  self.assertEqual([x['url'] for x in intl.tdnet_links(raw,'https://www.release.tdnet.info/inbs/x.html','74090')],['https://www.release.tdnet.info/inbs/a.pdf'])
 def test_cnmv_excludes_navigation_reports(self):
  raw=b'<a href="/annual-regulator.pdf">Annual</a><a href="/webservices/verdocumento/ver?e=abc">Issuer report</a>'
  self.assertEqual(len(intl.links(raw,'https://www.cnmv.es/portal/x','cnmv')),1)
 def test_twse_exact_code_and_excerpt(self):
  saved=[]
  def get(url):
   if 'openapi' in url:return json.dumps([{'公司代號':'3006','公司名稱':'ESMT'},{'公司代號':'9999','公司名稱':'Other'}]).encode()
   return b'<html></html>'
  intl.collect('3006.TW',get,lambda *args:saved.append(args),limit=1)
  self.assertEqual(len(saved),1);self.assertNotIn('Other',saved[0][0].decode());self.assertEqual(saved[0][-1],'excerpt')
 def test_non_us_routes_without_sec_request_or_email(self):
  with tempfile.TemporaryDirectory() as root:
   db=app.connect(root);improvement.initialize(db)
   def get(*args):raise AssertionError('Should not fetch SEC for mapped global issuer')
   out=improvement.collect(db,root,'3006.TW','',fetcher=get)
   self.assertEqual(out[0]['status'],'routed');self.assertEqual(src.sources(db,'3006.TW')[0]['kind'],'exchange')
   intl.register(db,'3006.TW');self.assertEqual(len(src.sources(db,'3006.TW')),1)
   db.close()
