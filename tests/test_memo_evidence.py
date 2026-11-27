import unittest
from equity_research.memo_evidence import encode,decode

class EvidenceTests(unittest.TestCase):
 def test_complete_source_text_preserved(self):
  text='Line one with exact amounts $12.4 million.\n'*200
  packet,registry=encode('read',{'sections':[{'id':'source','content':text}]})
  self.assertEqual(''.join(p['text'] for p in packet['sections'][0]['passages']),text)
  ref=packet['sections'][0]['passages'][0]['passage_id']
  value=decode({'claims':[{'statement':'Fact','evidence_ids':[ref]}]},registry)
  self.assertIn(value['claims'][0]['citations'][0]['quote'],text)
 def test_never_accept_handwritten_quotes_or_unknown_ids(self):
  registry={'P1':dict(chunk_id='s',quote='Original passage')}
  for value in ({'evidence_ids':['P2']},{'evidence_ids':[]},{'citations':[{'quote':'invented'}]}):
   with self.assertRaises(ValueError):decode(value,registry)
 def test_reduction_roundtrip_and_dedup(self):
  ref=dict(chunk_id='s',quote='Original quotation')
  packet={'digests':[dict(claims=[dict(statement='Fact',citations=[ref,ref])])]}
  encoded,registry=encode('reduce',packet)
  self.assertEqual(len(registry),1)
  decoded=decode({'claims':[{'statement':'Fact','evidence_ids':['P1','P1']}]},registry)
  self.assertEqual(decoded['claims'][0]['citations'],[ref])
  self.assertIn('citations',packet['digests'][0]['claims'][0])
 def test_unanswered_question_can_have_no_citation(self):
  value={'question':'What is the current price?','status':'not_found_in_retrieved_evidence','answer':'No price in selected passages.','evidence_ids':[]}
  self.assertEqual(decode(value,{'P1':dict(chunk_id='s',quote='Original passage')})['citations'],[])
