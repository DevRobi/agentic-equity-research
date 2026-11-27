from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from equity_research import app,autonomous_profile,autonomous_research,autonomous_valuation
from equity_research import document_research,driver_dcf,investment_memo


def specification():
    driver=dict(name='Treatment',unit_type='procedures',population_stage='upstream',unit_definition='Annual procedures before disease incidence',price_unit='units',annual_market_units=[1000]*5,incidence=[.2]*5,
        eligible_share=[.5]*5,penetration=[.4]*5,net_revenue_per_unit=[100]*5,
        approval_probability=[.5]*5,economic_share=[.8]*5)
    case=dict(money_unit='units',discount_rate=.1,terminal_growth=.02,tax_rate=.25,opening_working_capital=50,
        share_count_multiplier=1.2,net_claims_adjustment=10,nonoperating_value=20,
        cogs_ratio=[.2]*5,annual_fixed_opex=[100]*5,annual_depreciation=[10]*5,
        annual_capex=[20]*5,working_capital_ratio=[.1]*5,drivers=[driver])
    paths=['drivers/0/annual_market_units','drivers/0/incidence','drivers/0/eligible_share',
        'drivers/0/penetration','drivers/0/net_revenue_per_unit','annual_fixed_opex','discount_rate','share_count_multiplier']
    assumptions=[dict(parameter='Input '+str(i),paths=[paths[i]],units='currency or fraction',bear=1,base=2,bull=3,
        rationale='A model estimate, not a published forecast.',source_note_ids=[],
        uncertainty='Low confidence.',falsifier='Observed unit economics differ.') for i in range(8)]
    return dict(periods=[dict(year=2026+i,period_years=.5 if i==0 else 1,
                             discount_years=.5+i) for i in range(5)],
                cases={name:deepcopy(case) for name in ('Bear','Base','Bull')},assumptions=assumptions)


class AutonomousResearchTest(unittest.TestCase):
    def test_publication_identity_ignores_retrieval_time_but_preserves_financial_changes(self):
        value=dict(ticker='TEST',generated_at='2026-11-04T10:00:00Z',market=dict(retrieved_at='2026-11-04T10:00:00Z',price=10))
        later=deepcopy(value);later['generated_at']='2026-11-04T11:00:00Z';later['market']['retrieved_at']=later['generated_at']
        self.assertEqual(autonomous_research.publication_key(value),autonomous_research.publication_key(later))
        later['market']['price']=11
        self.assertNotEqual(autonomous_research.publication_key(value),autonomous_research.publication_key(later))

    def test_driver_waterfall_stub_cash_flow_and_equity_bridge_reconcile(self):
        market=dict(price=10,shares_outstanding=100,equity_bridge=30)
        spec=specification();case=driver_dcf.cases(market,spec)[0];row=case['forecast'][0]
        self.assertEqual(row['revenue'],800)
        self.assertEqual(row['drivers'][0]['served_units'],20)
        self.assertEqual(row['working_capital_balance'],160)
        self.assertEqual(row['working_capital_cash_effect'],-110)
        self.assertEqual(row['ebit'],590)
        self.assertEqual(row['fcff'],327.5)
        self.assertAlmostEqual(row['present_value'],327.5/1.1**.5)
        expected_ev=sum(item['present_value'] for item in case['forecast'])+case['terminal_value']/1.1**4.5
        self.assertAlmostEqual(case['enterprise_value'],expected_ev)
        self.assertAlmostEqual(case['value_per_share'],max(0,expected_ev-40+20)/120)
        self.assertEqual(case['forecast'][1]['working_capital_cash_effect'],0)

    def test_low_information_forward_assumptions_are_allowed_but_refusal_is_not(self):
        market=dict(price=10,shares_outstanding=100,equity_bridge=30)
        spec=specification()
        self.assertEqual(len(autonomous_valuation.validate_spec(spec,market,[],spec['periods'])['cases']),3)
        with self.assertRaisesRegex(ValueError,'numerical bear/base/bull'):
            autonomous_valuation.validate_spec({'missing_inputs':['No reported future uptake.']},market,[],spec['periods'])
        unsupported=deepcopy(spec);unsupported['assumptions'][0]['source_note_ids']=['Ninvented']
        repaired=autonomous_valuation.validate_spec(unsupported,market,[],spec['periods'])
        self.assertEqual(repaired['assumptions'][0]['source_note_ids'],[])
        self.assertEqual(repaired['assumptions'][0]['unverified_source_note_ids'],['Ninvented'])
        self.assertIn('unsupported analyst assumption',repaired['assumptions'][0]['uncertainty'])
        self.assertEqual(repaired['cases']['Base']['annual_fixed_opex'],spec['cases']['Base']['annual_fixed_opex'])
        self.assertEqual(repaired['cases']['Base']['drivers'][0]['net_revenue_per_unit'],spec['cases']['Base']['drivers'][0]['net_revenue_per_unit'])
        self.assertEqual(repaired['assumptions'][0]['base'],spec['cases']['Base']['drivers'][0]['annual_market_units'])
        proxy=deepcopy(spec)
        for case in proxy['cases'].values():case['drivers'][0]['unit_type']='revenue';case['drivers'][0]['net_revenue_per_unit']=[1]*5
        with self.assertRaisesRegex(ValueError,'procedure/patient'):
            autonomous_valuation.validate_spec(proxy,market,[],spec['periods'],biomedical=True)
        scaled=deepcopy(spec)
        for case in scaled['cases'].values():
            driver=case['drivers'][0];driver['net_revenue_per_unit']=[.1]*5;driver['price_unit']='thousands'
        normalized=autonomous_valuation.validate_spec(scaled,market,[],spec['periods'],biomedical=True)
        self.assertEqual(normalized['cases']['Base']['drivers'][0]['net_revenue_per_unit'],[100]*5)
        self.assertEqual(normalized['cases']['Base']['drivers'][0]['original_price_unit'],'thousands')
        duplicated=deepcopy(spec)
        duplicated['cases']['Base']['drivers'][0]['population_stage']='incident'
        with self.assertRaisesRegex(ValueError,'already counts incident'):
            autonomous_valuation.validate_spec(duplicated,market,[],spec['periods'],biomedical=True)
        invalid=deepcopy(spec);invalid['cases']['Base']['drivers'][0]['penetration'][0]=1.1
        with self.assertRaisesRegex(ValueError,'cannot exceed one'):driver_dcf.cases(market,invalid)
        invalid=deepcopy(spec);invalid['cases']['Base']['discount_rate']=.02
        with self.assertRaisesRegex(ValueError,'(?i)exceed terminal growth'):driver_dcf.cases(market,invalid)

    def test_calendar_periods_start_after_cutoff_and_preserve_stub(self):
        periods=driver_dcf.periods('2026-06-01')
        self.assertEqual([item['year'] for item in periods],[2026,2027,2028,2029,2030])
        self.assertGreater(periods[0]['period_years'],.58)
        self.assertLess(periods[0]['period_years'],.59)
        self.assertEqual(driver_dcf.periods('2026-12-31')[0]['year'],2027)

    def test_default_live_job_uses_autonomous_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            db=app.connect(directory)
            try:
                job=document_research.enqueue(db,['TEST'])[0]
                self.assertEqual(db.execute('SELECT research_profile FROM document_research_jobs WHERE id=?',(job,)).fetchone()[0],'agentic-v3')
                prompts=document_research.research_prompts('agentic-v3')
                self.assertIn('Missing future observations are valuation assumptions',prompts['memo'])
                self.assertNotIn('NVR',prompts['read'])
                self.assertIn('No improvement',prompts['memo'])
                self.assertIn('NVR',prompts['memo'])
                self.assertNotIn('NVR',document_research.research_prompts('autonomous-v2')['memo'])
            finally:db.close()

    def test_source_collection_selects_pre_cutoff_filings_without_ticker_specific_urls(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(autonomous_research,'HISTORY',Path(directory)/'history'):
            run=autonomous_research.Run('TEST','2026-06-01',Path(directory)/'job')
            calls=[]
            metadata=dict(filings=dict(recent=dict(form=['10-Q','10-Q','10-K'],
                filingDate=['2026-08-01','2026-05-01','2026-03-01'],
                accessionNumber=['0001-26-3','0001-26-2','0001-26-1'],
                primaryDocument=['future.htm','quarter.htm','annual.htm']),files=[]))
            def fetch(url):
                calls.append(url)
                if url.endswith('company_tickers.json'):return json.dumps({'0':dict(ticker='TEST',cik_str=1)}).encode()
                if '/submissions/' in url:return json.dumps(metadata).encode()
                return b'<html><body><p>'+b'Reported financial information from the original document. '*10+b'</p></body></html>'
            run.get=fetch
            try:
                run.sec()
                self.assertEqual(len(run.docs),2)
                self.assertFalse(any(url.endswith('future.htm') for url in calls))
                self.assertTrue(any(url.endswith('annual.htm') for url in calls))
                self.assertTrue(all(item['published_at']<='2026-06-01' for item in run.docs))
            finally:run.db.close()

    def test_actual_operating_model_and_assumption_register_are_rendered(self):
        market=dict(price=10,price_date='2026-06-01',currency='USD',market_cap=1000,
            shares_outstanding=100,shares_date='2026-05-01',balance_date='2026-03-31',
            balance_filed_at='2026-05-01',equity_bridge=30,ratios={})
        market['operating_dcf']=specification();market['dcf']=driver_dcf.cases(market,market['operating_dcf'])
        text=investment_memo.markdown(dict(title='Autonomous TEST',valuation=market,sections=[],source_index={}))
        self.assertIn('Assumption register',text)
        self.assertIn('Treatment',text)
        self.assertIn('327.50',text)
        self.assertIn('Valuation shares',text)

    def test_empty_literature_query_is_broadened_without_a_human_article_list(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(autonomous_research,'HISTORY',Path(directory)/'history'):
            run=autonomous_research.Run('TEST','2026-06-01',Path(directory)/'job')
            searches=[]
            xml=b'''<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>77</PMID><Article>
<ArticleTitle>A public clinical study</ArticleTitle><ArticleDate><Year>2025</Year><Month>5</Month><Day>1</Day></ArticleDate>
<Abstract><AbstractText>This published abstract describes the clinical population, observation methods and uncertainty in estimating disease incidence in a transplant cohort.</AbstractText></Abstract>
</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>'''
            def fetch(url):
                if 'esearch' in url:
                    searches.append(url)
                    return json.dumps({'esearchresult':{'idlist':[] if len(searches)==1 else ['77']}}).encode()
                return xml
            run.get=fetch
            try:
                with patch.object(document_research,'call_json',return_value={'query':'"transplant-associated thrombotic microangiopathy"'}) as model:
                    run.pubmed(['an overly restrictive query'])
                self.assertEqual(model.call_count,1)
                self.assertEqual(len(searches),2)
                self.assertEqual([item['url'] for item in run.docs],['https://pubmed.ncbi.nlm.nih.gov/77/'])
                self.assertTrue((run.root/'query_repairs.jsonl').exists())
            finally:run.db.close()


if __name__=='__main__':unittest.main()
