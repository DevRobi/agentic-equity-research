"""call_model: budget, retries and provider-failure handling, with a fake Claude completer."""
import json,tempfile,unittest,os
from unittest.mock import patch
from equity_research import app, llm


def claude(text='{"ok":true}',stop='end_turn',usage=None):
    """Raw Anthropic Messages API response body, as the real API returns it."""
    return json.dumps({'type':'message','model':'claude-sonnet-5-5','content':[{'type':'text','text':text}],
                       'stop_reason':stop,'usage':usage or {'input_tokens':10,'output_tokens':5}}).encode()


class ModelResilienceTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.db=app.connect(self.tmp.name)
 def tearDown(self):self.db.close();self.tmp.cleanup()
 def invoke(self,fetcher,payload=None):
  return app.call_model(self.db,'TEST',payload or dict(messages=[dict(role='system',content='Return JSON'),dict(role='user',content='x')],max_tokens=6000,json=True),[],lambda x:x,fetcher)

 def test_truncation_retried_with_larger_limit(self):
  calls=[]
  def fetch(request):
   calls.append(request);return claude(stop='max_tokens' if len(calls)==1 else 'end_turn')
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}),patch('equity_research.app.time.sleep'):
   self.assertTrue(self.invoke(fetch)['ok'])
  self.assertEqual(len(calls),2);self.assertEqual(calls[1]['max_tokens'],16384)
  self.assertEqual(calls[0]['model'],'claude-sonnet-5-5')
  for forbidden in ('temperature','top_p','top_k','thinking','reasoning_effort','response_format','max_completion_tokens'):
   self.assertNotIn(forbidden,calls[1])

 def test_legacy_openai_payload_is_normalized_for_claude(self):
  calls=[]
  def fetch(request):calls.append(request);return claude()
  legacy=dict(model='gpt-6-luna',messages=[dict(role='system',content='SYS'),dict(role='user',content='U')],
              response_format={'type':'json_object'},reasoning_effort='none',max_completion_tokens=7000)
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}):
   self.assertTrue(self.invoke(fetch,legacy)['ok'])
  request=calls[0]
  self.assertEqual((request['model'],request['max_tokens'],request['system'],request['json']),('claude-sonnet-5-5',7000,'SYS',True))
  self.assertEqual(request['messages'],[dict(role='user',content='U')])

 def test_model_requests_have_no_client_timeout(self):
  response=unittest.mock.MagicMock()
  response.__enter__.return_value.read.return_value=b'{}'
  opener=unittest.mock.Mock();opener.open.return_value=response
  with patch('equity_research.app.public_url'),patch('equity_research.app.build_opener',return_value=opener):
   app.fetch('https://example.com/api','test',b'{}')
   self.assertIsNone(opener.open.call_args.kwargs['timeout'])
   app.fetch('https://example.com/report','test')
   self.assertEqual(opener.open.call_args.kwargs['timeout'],30)

 def test_literal_control_characters_preserved_and_validated(self):
  checked=[]
  def validate(result):checked.append(result);return result
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}):
   result=app.call_model(self.db,'TEST',dict(messages=[dict(role='user',content='x')]),[],validate,lambda r:claude('{"quote":"First line\nSecond\tcolumn"}'))
  self.assertEqual(result['quote'],'First line\nSecond\tcolumn')
  self.assertEqual(len(checked),1)

 def test_other_malformed_json_retries_once(self):
  fetch=unittest.mock.Mock(side_effect=[claude('{"ok":'),claude()])
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}),patch('equity_research.app.time.sleep'):
   self.assertTrue(self.invoke(fetch)['ok'])
  self.assertEqual(fetch.call_count,2)

 def test_timeout_retried_once(self):
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}),patch('equity_research.app.time.sleep'):
   fetch=unittest.mock.Mock(side_effect=[TimeoutError('read timeout'),claude()])
   self.assertTrue(self.invoke(fetch)['ok']);self.assertEqual(fetch.call_count,2)

 def test_connection_error_retries_once(self):
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}),patch('equity_research.app.time.sleep'):
   fetch=unittest.mock.Mock(side_effect=[llm.LLMError('net','connection'),claude()])
   self.assertTrue(self.invoke(fetch)['ok']);self.assertEqual(fetch.call_count,2)

 def test_auth_failure_not_retried(self):
  fetch=unittest.mock.Mock(side_effect=llm.LLMError('Claude Code is not logged in.','not_logged_in'))
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}):
   with self.assertRaises(llm.LLMError) as caught:self.invoke(fetch)
  self.assertEqual(caught.exception.code,401);self.assertEqual(fetch.call_count,1)

 def test_refusal_is_surfaced_not_retried(self):
  fetch=unittest.mock.Mock(return_value=claude('',stop='refusal'))
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}):
   with self.assertRaisesRegex(llm.LLMError,'refusal'):self.invoke(fetch)
  self.assertEqual(fetch.call_count,1)

 def test_server_error_stops_with_saved_work_message_and_no_automatic_paid_retry(self):
  fetch=unittest.mock.Mock(side_effect=llm.LLMError('Anthropic API error (HTTP 529).','error',529))
  with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}):
   with self.assertRaisesRegex(RuntimeError,'No automatic paid retry'):self.invoke(fetch)
  self.assertEqual(fetch.call_count,1)

 def test_rate_limit_and_quota_are_classified_without_paid_retries(self):
  for kind,code in [('rate_limit',429),('quota',402)]:
   fetch=unittest.mock.Mock(side_effect=llm.LLMError('limit',kind,None,'30'))
   with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}):
    with self.assertRaises(app.ProviderLimitError) as caught:self.invoke(fetch)
   self.assertEqual(caught.exception.code,code)
   self.assertEqual(caught.exception.details['kind'],kind)
   self.assertEqual(caught.exception.details['retry_after'],'30')
   self.assertEqual(fetch.call_count,1)
   stored=self.db.execute('SELECT result FROM model_runs ORDER BY id DESC LIMIT 1').fetchone()[0]
   self.assertIn('provider_error',stored)

 def test_non_provider_errors_are_not_limit_errors(self):
  self.assertIsNone(app.provider_limit_error(ValueError('x')))
  self.assertIsNone(app.provider_limit_error(llm.LLMError('x','error',500)))

 def test_default_has_no_local_cap(self):
  with patch.dict(os.environ,{},clear=True):
   with self.db:self.db.execute('INSERT INTO model_runs(created_at,issuer_id,model,status,cost,evidence_ids,result) VALUES(?,?,?,?,?,?,?)',(app.now(),'TEST','model','failed',1000,'[]','{}'))
   self.assertTrue(self.invoke(lambda r:claude())['ok'])

 def test_successful_call_books_real_cost_by_provider(self):
  usage={'input_tokens':1_000_000,'output_tokens':1_000_000}
  for provider,expected in [('anthropic',12.0),('claude-code',0.0)]:
   done=llm.Completion('{"ok":true}','end_turn',usage,'claude-sonnet-5-5',provider,llm.cost(usage) if provider=='anthropic' else 0.0)
   with patch.dict(os.environ,{'EQUITY_RESEARCH_MONTHLY_AI_CAP':'0'}):
    result=self.invoke(lambda r,d=done:d)
   self.assertAlmostEqual(result['_usage']['api_equivalent_cost'],12.0)
   cost=self.db.execute('SELECT cost FROM model_runs ORDER BY id DESC LIMIT 1').fetchone()[0]
   self.assertAlmostEqual(cost,expected)
