from contextlib import ExitStack
from copy import deepcopy
import unittest
from unittest.mock import Mock,patch

from equity_research import filing_gate as gate


class FilingGateTests(unittest.TestCase):
    def run_gate(self,value,*,documents=None,hits=None,read=True):
        docs=documents if documents is not None else [dict(id='filing',relation='company',doc_type='annual',url='https://issuer.example/report'),dict(id='paper',relation='industry',doc_type='other',url='https://journal.example/study')]
        passages=hits if hits is not None else [dict(chunk_id='original-section-9',text='Cash and equivalents were 100 million at year end.',metadata=dict(url='https://issuer.example/report',published_at='2025-12-31'))]
        db=Mock();db.execute.return_value.fetchone.return_value=(1,) if read else None
        with ExitStack() as stack:
            stack.enter_context(patch.object(gate.research,'documents',return_value=docs))
            stack.enter_context(patch.object(gate.research,'notes_packet',return_value=[]))
            indexed=stack.enter_context(patch.object(gate.retrieval,'index'))
            retrieved=stack.enter_context(patch.object(gate.retrieval,'search',return_value=passages))
            called=stack.enter_context(patch.object(gate.research,'cached_output',side_effect=lambda db,ticker,stage,packet,prompt,validate,budget:validate(deepcopy(value))))
            result=gate.check(db,'/tmp','TEST','2026-06-01',dict(question='Cash and eligible patients?',query='cash patients'),True)
            return result,indexed,retrieved,called

    def test_gate_retrieves_only_filings_and_preserves_original_citation_identity(self):
        result,_,retrieved,_=self.run_gate(dict(status='partial',answer='Cash is disclosed; eligible patients are not established.',citations=[dict(passage_id='F1',quote='Cash and equivalents were 100 million')],missing_question='Annual eligible patients?',search_query='disease eligible patient incidence cohort'))
        self.assertEqual(retrieved.call_args.kwargs['document_ids'],{'filing'})
        self.assertTrue(retrieved.call_args.kwargs['require_dated'])
        self.assertEqual(result['citations'][0]['source_chunk_id'],'original-section-9')
        self.assertEqual(result['citations'][0]['source']['url'],'https://issuer.example/report')

    def test_no_filings_unread_filings_or_no_original_hits_blocks_model_and_exa_eligibility(self):
        for options in (dict(documents=[]),dict(read=False),dict(hits=[])):
            result,_,_,called=self.run_gate({},**options)
            self.assertEqual(result['status'],'coverage_incomplete');called.assert_not_called()

    def test_resolved_claims_require_exact_original_quotes(self):
        for value in (
            dict(status='answered',answer='Disclosed.',citations=[]),
            dict(status='partial',answer='Partly disclosed.',citations=[],missing_question='Incidence?',search_query='disease incidence'),
            dict(status='answered',answer='Disclosed.',citations=[dict(passage_id='F1',quote='Cash and equivalents were 999 million')]),
            dict(status='answered',answer='Disclosed.',citations=[None]),
        ):
            with self.assertRaises(ValueError):self.run_gate(value)

    def test_unresolved_question_needs_specific_missing_scope(self):
        with self.assertRaises(ValueError):self.run_gate(dict(status='unresolved',answer='Not established.',citations=[]))
        result,_,_,_=self.run_gate(dict(status='unresolved',answer='Not established by retrieved filings.',citations=[],missing_question='Eligible annual patient count?',search_query='disease annual eligible population registry'))
        self.assertEqual(result['status'],'unresolved')


if __name__=='__main__':unittest.main()
