import json
import tempfile
import unittest
from unittest.mock import patch
from equity_research import app, disclosures, improvement as imp

class ImprovementTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=app.connect(self.tmp.name);imp.initialize(self.db)
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def ingest(self):
        return disclosures.ingest(self.db,self.tmp.name,issuer_id=imp.issuer('TEST'),title='Annual results',url='https://example.com/results',published_at='2025-01-01',raw=b'Customer qualification completed. Production starts next year.',doc_type='annual',allow_ai=True)
    def test_universe_is_separate_and_atomic(self):
        imp.save_universe(self.db,[{'ticker':'mu'}]);self.assertEqual(imp.universe(self.db)[0]['ticker'],'MU')
        with self.assertRaises(ValueError):imp.save_universe(self.db,[{'ticker':'WDC'},{'ticker':'bad ticker'}])
        self.assertEqual(len(imp.universe(self.db)),1)
    def test_filing_limits_and_future(self):
        d={'filings':{'recent':{'form':['10-K','10-Q','8-K','10-K'],'filingDate':['2025-01-01','2025-04-01','2025-05-01','2099-01-01'],'accessionNumber':['1','2','3','4'],'primaryDocument':['a.htm']*4}}}
        self.assertEqual(len(imp.recent_filings(d)),3)
    def test_fabricated_quote_rejected(self):
        with self.assertRaises(ValueError):imp.validate_citations([{'statement':'growth','citations':[{'chunk_id':'x','quote':'invented evidence'}]}],{'x':'real evidence'})
    def test_missing_key_and_evidence_do_not_make_rank(self):
        with patch.dict('os.environ',{},clear=True), patch('equity_research.credentials.research_key',return_value=False):
            self.assertEqual(imp.research(self.db,'TEST')['status'],'missing_data')
            self.ingest()
            self.assertEqual(imp.research(self.db,'TEST')['status'],'configuration_needed')
        self.assertEqual(imp.reports(self.db),[])
    def test_collect_nonsec_keeps_coverage_gap(self):
        def fetch(url,agent):return b'{}'
        out=imp.collect(self.db,self.tmp.name,'9999.T','person@example.com',fetcher=fetch)
        self.assertEqual(out[0]['status'],'unmapped')
        self.assertFalse(imp.coverage(self.db,'6479.T')['complete'])
    def test_end_to_end_and_resume(self):
        self.ingest();calls=[]
        def call(db,issuer,payload,ids,validator,fetcher,api_key=None):
            calls.append(payload)
            if 'current' in json.loads(payload['messages'][1]['content']):
                c=json.loads(payload['messages'][1]['content'])['current'];ref={'chunk_id':c['id'],'quote':'Customer qualification completed.'}
                m=dict(title='Qualification ramp',category='capacity',segment='Core',change='Qualified production',operating_kpi='Volume',earnings_effect='Utilization improves margin',capital_effect='Capex required',per_share_effect='Dilution unknown',materiality='unquantified',materiality_basis='Unknown scale',timing='Next year',dependencies=['Demand'],counterevidence=[],falsifiers=['Production delayed'],next_check='First shipment',citations=[ref],mechanism_id=None,prior_state=None,prior_citations=[],stage='qualified',direction='positive',lane='pre_improvement',novelty='unknown')
                return validator(dict(disposition='relevant',rationale='Qualification signal',facts=[],mechanisms=[m],questions=['Materiality?']))
            packet=json.loads(payload['messages'][1]['content']);ref=packet['evidence'][0]['passages'][0];ref={'chunk_id':ref['chunk_id'],'quote':ref['quote']}
            if 'thesis' in packet:
                return validator(dict(verdict='watch',critique='Scale is unknown',unsupported_claims=[],counterevidence=[],priority_cap=60,next_checks=['Verify scale']))
            return validator(dict(cases={k:'Conditional operating path; scale unknown' for k in ('base','bull','thesis_fails','severe_downside')},downside=dict(status='unverified',assessment='Need financials',valuation_as_of='unknown',existing_business='unknown',balance_sheet='unknown',cash_conversion='unknown',dilution='unknown',evidence=[],missing_evidence=['Valuation']),thesis='Qualification may lead to ramp',stage='early_signal',mechanism_chain='Qualification → volume → margin',structural_vs_cyclical='Unknown',market_expectations='Unknown',horizon='2–3 years',scores={k:4 for k in ['evidence','materiality','durability','execution','early_signal']},claims=[dict(statement='Qualification completed',citations=[ref])],risks=['Demand'],falsifiers=['No shipments'],milestones=[dict(indicator='Shipments',expected_window='Next year',disconfirming_outcome='Delayed')],research_gaps=['Scale'],next_sources=['Customer reports']))
        with patch('equity_research.app.call_model',side_effect=call):
            r=imp.research(self.db,'TEST',api_key='test')
            self.assertEqual(r['priority'],60);self.assertEqual(len(calls),3)
            imp.research(self.db,'TEST',api_key='test')
            self.assertEqual(len(calls),3) # extraction, thesis and review all resume from checkpoints
        self.assertTrue(imp.coverage(self.db,'TEST')['complete'])
        self.assertEqual(len(imp.reports(self.db)),1)
        with self.db:self.db.execute("DELETE FROM improvement_checkpoints WHERE stage='review'")
        before=len(calls)
        def fail_review(*args,**kwargs):raise TimeoutError('Provider temporarily unavailable')
        with patch('equity_research.app.call_model',side_effect=fail_review):
            self.assertEqual(imp.research(self.db,'TEST',api_key='test')['status'],'retry_needed')
        with patch('equity_research.app.call_model',side_effect=call):
            self.assertIn('thesis',imp.research(self.db,'TEST',api_key='test'))
        self.assertEqual(len(calls),before+1) # only the failed review is called again
    def test_invalid_citation_retries_once_and_retains_failed_section(self):
        self.ingest();calls=[]
        def call(db,issuer,payload,ids,validator,fetcher,api_key=None):
            calls.append(payload)
            c=json.loads(payload['messages'][1]['content'])['current']
            return validator(dict(disposition='relevant',rationale='test',facts=[dict(category='capacity',statement='Unsupported',citations=[dict(chunk_id=c['id'],quote='Invented passage absent from source')])],mechanisms=[],questions=[]))
        with patch('equity_research.app.call_model',side_effect=call):
            self.assertEqual(imp.research(self.db,'TEST',max_sections=1,api_key='test')['status'],'needs_more_evidence')
        self.assertEqual(len(calls),2)
        self.assertIn('previous response failed validation',calls[1]['messages'][-1]['content'])
        self.assertEqual(imp.coverage(self.db,'TEST')['failed'],1)
    def test_failed_collection_is_recorded(self):
        def fetch(url,agent):raise ValueError('offline')
        out=imp.collect(self.db,self.tmp.name,'MU','person@example.com',fetcher=fetch)
        self.assertEqual(out[0]['status'],'failed')
        self.assertEqual(self.db.execute('SELECT count(*) FROM improvement_collection').fetchone()[0],1)

if __name__=='__main__':unittest.main()
