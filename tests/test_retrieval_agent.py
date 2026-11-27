import json,tempfile,unittest
from unittest.mock import patch
import numpy as np
from urllib.error import HTTPError
from equity_research import app,disclosures,improvement,retrieval as rag,research_agent as agent
from equity_research.financial_math import fcf

def embed(texts,root):
 result=[]
 for text in texts:
  vector=np.array([1+int('capacity' in text.lower()),1+int('cash' in text.lower()),1],dtype='float32');result.append(vector/np.linalg.norm(vector))
 return np.array(result)

class RetrievalTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.db=app.connect(self.tmp.name);agent.initialize(self.db)
 def tearDown(self):self.db.close();self.tmp.cleanup()
 def ingest(self,ticker='TEST',text='Customer qualification completed. Production capacity doubled.',url='a',day='2025-01-01'):
  return disclosures.ingest(self.db,self.tmp.name,issuer_id=improvement.issuer(ticker),title='Annual capacity report',url='https://example.com/'+url,published_at=day,raw=text.encode(),allow_ai=True)
 def indexed(self):
  self.ingest();return rag.index(self.db,self.tmp.name,'TEST',embed)
 def test_incremental_index_no_repeat_embeddings(self):
  self.indexed()
  with patch.object(rag,'embed',side_effect=AssertionError):
   result=rag.index(self.db,self.tmp.name,'TEST',lambda *a:(_ for _ in ()).throw(AssertionError()))
  self.assertEqual(result['added'],0);self.assertEqual(result['status'],'ready')
 def test_company_permission_retirement_and_time_filters(self):
  one=self.ingest();self.ingest('OTHER',url='other');self.ingest(url='future',day='2099-01-01')
  rag.index(self.db,self.tmp.name,'TEST',embed);rag.index(self.db,self.tmp.name,'OTHER',embed)
  hits=rag.search(self.db,self.tmp.name,'TEST','production capacity',embedder=embed)
  self.assertTrue(hits);self.assertTrue(all(h['document_id']==one['document_id'] for h in hits))
  with self.db:self.db.execute('UPDATE disclosures SET llm_allowed=0 WHERE id=?',(one['document_id'],))
  self.assertEqual(rag.search(self.db,self.tmp.name,'TEST','capacity',embedder=embed),[])
 def test_related_company_sources_require_explicit_opt_in(self):
  doc=self.ingest()
  with self.db:self.db.execute("UPDATE disclosures SET relation='industry' WHERE id=?",(doc['document_id'],))
  rag.index(self.db,self.tmp.name,'TEST',embed)
  self.assertEqual(rag.search(self.db,self.tmp.name,'TEST','capacity',embedder=embed),[])
  self.assertTrue(rag.search(self.db,self.tmp.name,'TEST','capacity',embedder=embed,include_related=True))
 def test_retired_chunks_removed_on_index_refresh(self):
  self.indexed()
  chunk=self.db.execute('SELECT chunk_id FROM rag_passages LIMIT 1').fetchone()[0]
  with self.db:self.db.execute('INSERT INTO retired_disclosure_chunks VALUES(?,?)',(chunk,app.now()))
  self.assertEqual(rag.search(self.db,self.tmp.name,'TEST','capacity',embedder=embed),[])
  rag.index(self.db,self.tmp.name,'TEST',embed)
  self.assertEqual(self.db.execute('SELECT count(*) FROM rag_passages').fetchone()[0],0)
 def test_exact_original_spans(self):
  self.indexed()
  for h in rag.search(self.db,self.tmp.name,'TEST','capacity',embedder=embed):
   original=disclosures.get_chunk(self.db,h['chunk_id'])
   self.assertIn(h['text'],original['content'])
 def test_lexical_fallback_explicit(self):
  self.ingest();result=rag.index(self.db,self.tmp.name,'TEST',lambda *a:(_ for _ in ()).throw(RuntimeError('offline')))
  self.assertEqual(result['status'],'lexical_only')
  self.assertEqual(rag.search(self.db,self.tmp.name,'TEST','capacity',embedder=embed)[0]['retrieval'],'keyword')
 def test_request_cap_includes_retries(self):
  self.indexed();jid=agent.enqueue(self.db,['TEST'],'discover',1)[0];calls=[]
  def fetch(*args):calls.append(1);return b'{"content":null}'
  with patch('equity_research.credentials.anthropic_key',return_value='test'),patch('equity_research.app.time.sleep'):
   agent.run_job(self.db,self.tmp.name,jid,fetcher=fetch,embedder=embed)
  job=self.db.execute('SELECT * FROM research_jobs WHERE id=?',(jid,)).fetchone()
  self.assertEqual(len(calls),1);self.assertEqual(job['status'],'budget_reached');self.assertEqual(job['requests_used'],1)
 def fake(self,request):
  packet=json.loads(request['messages'][0]['content']);pid=packet['source_passages'][0]['passage_id']
  card=dict(summary='Qualification may lead to a ramp.',decision='investigate',notes=[dict(kind='observed',statement='Qualification completed.',evidence_ids=[pid])],hypotheses=['A qualified ramp could improve utilization.'],questions=['How material is contracted demand?'],milestones=['First shipment'],financial_facts=[])
  return json.dumps(dict(content=[dict(type='text',text=json.dumps(card))],stop_reason='end_turn')).encode()
 def test_discovery_persists_notebook_monitor_skips_seen(self):
  self.indexed();jid=agent.enqueue(self.db,['TEST'],'discover',2)[0]
  with patch('equity_research.credentials.anthropic_key',return_value='test'):
   agent.run_job(self.db,self.tmp.name,jid,fetcher=self.fake,embedder=embed)
  self.assertEqual(self.db.execute('SELECT status FROM research_jobs WHERE id=?',(jid,)).fetchone()[0],'complete')
  self.assertEqual(len(agent.notebook(self.db,'TEST')),1)
  jid=agent.enqueue(self.db,['TEST'],'monitor',2)[0]
  with patch('equity_research.app.call_model') as model:agent.run_job(self.db,self.tmp.name,jid,embedder=embed);model.assert_not_called()
 def test_payment_error_not_retried(self):
  self.indexed();jid=agent.enqueue(self.db,['TEST'],'discover',4)[0];calls=[]
  def fetch(*args):
   from equity_research.llm import LLMError
   calls.append(1);raise LLMError('No credits','quota')
  with patch('equity_research.credentials.anthropic_key',return_value='test'):
   with self.assertRaises(agent.FundingRequired):agent.run_job(self.db,self.tmp.name,jid,fetcher=fetch,embedder=embed)
  self.assertEqual(len(calls),1)
 def test_math_rejects_currency_and_period_mixing(self):
  fact=dict(company='TEST',period='FY2025',currency='USD',unit='million',value=100,citations=[])
  self.assertEqual(fcf(fact,dict(fact,value=20))['value'],80)
  for altered in (dict(fact,currency='JPY'),dict(fact,period='FY2024'),dict(fact,value=-20)):
   with self.assertRaises(ValueError):fcf(fact,altered)
 def test_full_research_resumes_failed_stock_and_other_stock_completes(self):
  ids=agent.enqueue(self.db,['TEST','OTHER'],'full',20)
  calls=[];fail_once={'TEST':True}
  def collect(db,root,ticker,contact,**kwargs):
   self.ingest(ticker,url=ticker)
   return []
  def stage(db,root,jid,**kwargs):
   ticker=db.execute('SELECT ticker FROM research_jobs WHERE id=?',(jid,)).fetchone()[0]
   mode=kwargs['mode_override'];calls.append((ticker,mode))
   if ticker=='TEST' and mode=='investigate' and fail_once['TEST']:
    fail_once['TEST']=False;agent.status(db,jid,'retry_needed','Simulated provider error');return
   if mode=='memo':
    with db:db.execute('INSERT OR REPLACE INTO investment_memos VALUES(?,?,?)',(ticker,'{}',app.now()))
   agent.status(db,jid,'running',mode+' finished')
  with patch('equity_research.improvement.collect',side_effect=collect),patch('equity_research.free_news.register'),patch('equity_research.research_sources.discover_registered',return_value=[]),patch('equity_research.research_sources.collect_registered',return_value=[]),patch('equity_research.news_articles.collect',return_value=[]),patch('equity_research.document_pipeline.available',return_value=False),patch.object(agent,'run_job',side_effect=stage):
   agent.run_pipeline(self.db,self.tmp.name,ids[0])
   self.assertEqual(self.db.execute('SELECT status FROM research_jobs WHERE id=?',(ids[0],)).fetchone()[0],'retry_needed')
   agent.run_pipeline(self.db,self.tmp.name,ids[1])
   self.assertEqual(self.db.execute('SELECT status FROM research_jobs WHERE id=?',(ids[1],)).fetchone()[0],'complete')
   self.assertEqual(agent.enqueue(self.db,['TEST'],'full',20),[ids[0]])
   agent.run_pipeline(self.db,self.tmp.name,ids[0])
  self.assertEqual(self.db.execute('SELECT status FROM research_jobs WHERE id=?',(ids[0],)).fetchone()[0],'complete')
  self.assertEqual(calls.count(('TEST','index')),1)
  self.assertEqual(calls.count(('TEST','discover')),1)
  self.assertEqual(calls.count(('TEST','investigate')),2)
  self.assertEqual(calls.count(('TEST','memo')),1)

if __name__=='__main__':unittest.main()
