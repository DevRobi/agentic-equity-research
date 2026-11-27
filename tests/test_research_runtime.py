import json,tempfile,unittest
from unittest.mock import patch
from equity_research import app,improvement as imp,disclosures as d,research_sources as src
class RuntimeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.db=app.connect(self.tmp.name);imp.initialize(self.db)
 def tearDown(self):self.db.close();self.tmp.cleanup()
 def ingest(self,text,url='https://example.com/one'):
  return d.ingest(self.db,self.tmp.name,issuer_id=imp.issuer('TEST'),title='Report',url=url,published_at=None,raw=text.encode(),allow_ai=True)
 def test_no_docs_or_unreadable_docs_do_not_call_model(self):
  with patch('equity_research.app.call_model') as model:
   self.assertEqual(imp.research(self.db,'TEST')['status'],'missing_data')
   self.ingest('')
   self.assertEqual(imp.research(self.db,'TEST')['status'],'missing_data')
   model.assert_not_called()
  self.assertEqual(imp.reports(self.db),[])
 def test_section_failure_does_not_abort_next_section(self):
  self.ingest('First document with material information.')
  self.ingest('Second document with other information.','https://example.com/two')
  calls=[]
  def model(db,issuer,payload,ids,validator,fetcher,api_key=None):
   calls.append(payload)
   if len(calls)==1:raise TimeoutError('Temporary network failure')
   return validator(dict(disposition='routine',rationale='No relevant evidence',facts=[],mechanisms=[],questions=[]))
  with patch('equity_research.app.call_model',side_effect=model):
   result=imp.research(self.db,'TEST',api_key='test')
  self.assertEqual(result['status'],'needs_more_evidence');self.assertNotIn('priority',result)
  cov=imp.coverage(self.db,'TEST');self.assertEqual(cov['read'],1);self.assertEqual(cov['failed'],1)
 def test_missing_nested_model_fields_give_validation_errors(self):
  for scores in (None,[],42,'unknown'):
   with self.assertRaises(ValueError):imp.validate_report(dict(stage='unclear',scores=scores),{})
 def test_broken_provenance_has_explicit_fallback(self):
  doc=self.ingest('Source document.')
  with self.db:self.db.execute('INSERT INTO disclosure_provenance VALUES(?,?)',(doc['document_id'],'null'))
  self.assertIn('coverage_gap',src.profile(self.db,doc['document_id']))
 def test_running_company_is_not_started_twice(self):
  import fcntl
  from pathlib import Path
  self.ingest('Source text.')
  path=Path(self.tmp.name)/('.research-'+app.digest(b'TEST')+'.lock')
  with path.open('a') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
   with patch('equity_research.app.call_model') as model:
    self.assertEqual(imp.research(self.db,'TEST',api_key='test')['status'],'busy');model.assert_not_called()
 def test_malformed_provider_envelope_retries_then_stops(self):
  fetch=unittest.mock.Mock(return_value=b'{"content":null}')
  with patch('equity_research.app.time.sleep'):
   with self.assertRaises(app.ModelResponseError):app.call_model(self.db,'TEST',dict(messages=[dict(role='user',content='x')]),[],lambda x:x,fetcher=fetch,api_key='test')
  self.assertEqual(fetch.call_count,2)
