"""A delayed commercial ramp must survive beyond the old five-period cutoff."""
from copy import deepcopy
import tempfile
import unittest
from unittest.mock import patch
from equity_research import agentic_profile,agentic_valuation,autonomous_valuation,document_research,driver_dcf,investment_memo
from tests.test_agentic_strategy import spec,market
from equity_research import valuation_audit


def delayed_improvement():
    value=spec();value['periods']=driver_dcf.periods('2026-06-01',10)
    path=dict(mechanism='Capacity commissioning creates a new revenue base.',
        adoption_and_scale='Customer qualification takes five years; volume then scales.',
        margin_and_reinvestment='Fixed costs remain while contribution margin expands with volume.',
        funding_and_dilution='Cash trough requires assumed equity funding and dilution; no double deduction of burn.',
        competitive_and_duration='Competition reduces peak economics; ongoing maintenance capex is required.',
        terminal_basis='Final year represents normalized contribution economics with maintenance capex.',
        no_positive_cash_flow_reason='')
    for label,case in list(value['cases'].items())+[('No improvement',value['failure_case'])]:
        for key in ('cogs_ratio','annual_fixed_opex','annual_depreciation','annual_capex','working_capital_ratio'):
            case[key]=[case[key][-1]]*10
        case.update(annual_fixed_opex=[100]*10,annual_capex=[10]*10,annual_depreciation=[0]*10,
            opening_working_capital=0,working_capital_ratio=[0]*10,nonoperating_value=0,net_claims_adjustment=0,
            forward_path=deepcopy(path))
        for driver in case['drivers']:
            for key in ('annual_market_units','incidence','eligible_share','penetration','net_revenue_per_unit','approval_probability','economic_share'):
                driver[key]=[driver[key][-1]]*10
            late={'Bear':50,'Base':100,'Bull':150,'No improvement':1}[label]
            driver.update(annual_market_units=[1]*5+[late]*5,incidence=[1]*10,eligible_share=[1]*10,
                penetration=[1]*10,net_revenue_per_unit=[10]*10,approval_probability=[1]*10,economic_share=[1]*10)
        if label=='No improvement':case['forward_path']['no_positive_cash_flow_reason']='Capacity fails to qualify; low unit sales never cover fixed operating costs.'
    for case in value['return_assumptions']['cases'].values():case['dividends_per_share']=[0]*10
    return value


class ForwardValuationTests(unittest.TestCase):
    def test_economic_diagnostics_preserve_inputs_and_calculate_sensitivities(self):
        m=market();s=delayed_improvement();original=deepcopy(s)
        result=valuation_audit.diagnostics(m,s)
        self.assertEqual(s,original)
        self.assertEqual(len(result['sensitivities']),6)
        base=result['case_economics'][1]
        self.assertEqual(base['operating_break_even_revenue'],100/.8)
        self.assertEqual(base['same_funnel_revenue_at_full_penetration'],1000)
        lower=result['sensitivities'][0]['values_per_share']['Base']
        higher=result['sensitivities'][1]['values_per_share']['Base']
        self.assertLess(lower,higher)

    def test_delayed_improvement_generates_value_after_five_loss_years(self):
        m=market();m['historical']=[dict(fcf_after_capex=-1000)]
        value=delayed_improvement()
        normalized=agentic_valuation.validate_spec(value,m,[],value['periods'],require_forward_path=True)
        base=driver_dcf.cases(m,normalized)[1]
        self.assertTrue(all(row['fcff']<0 for row in base['forecast'][:5]))
        self.assertEqual(base['first_positive_fcff_year'],2031)
        self.assertGreater(base['value_per_share'],0)
        self.assertGreater(base['terminal_value'],0)
        self.assertEqual(base['forecast_years'],10)
        self.assertEqual(base['peak_cumulative_cash_deficit'],-sum(row['fcff'] for row in base['forecast'][:5]))
        self.assertEqual(base['indicative_funding_gap'],base['peak_cumulative_cash_deficit']-m['cash'])
        self.assertAlmostEqual(base['revenue_growth'],(1000/10)**(1/9)-1)
        # Demonstrate the old cutoff's actual economic loss, rather than assert a label.
        short=deepcopy(value);short['periods']=short['periods'][:5]
        for case in short['cases'].values():
            for key,item in case.items():
                if isinstance(item,list) and key!='drivers':case[key]=item[:5]
            for driver in case['drivers']:
                for key,item in driver.items():
                    if isinstance(item,list):driver[key]=item[:5]
        self.assertEqual(driver_dcf.cases(m,short)[1]['value_per_share'],0)

    def test_new_forward_spec_requires_transition_and_economic_failure_explanation(self):
        value=delayed_improvement();m=market()
        value['cases']['Base'].pop('forward_path')
        with self.assertRaisesRegex(ValueError,'forward_path'):agentic_valuation.validate_spec(value,m,[],value['periods'],require_forward_path=True)
        value=delayed_improvement();value['failure_case']['forward_path']['no_positive_cash_flow_reason']=''
        with self.assertRaisesRegex(ValueError,'no positive cash flow'):agentic_valuation.validate_spec(value,m,[],value['periods'],require_forward_path=True)

    def test_ten_period_publication_and_cash_generation_export(self):
        m=market();value=delayed_improvement()
        value=agentic_valuation.validate_spec(value,m,[],value['periods'],require_forward_path=True)
        m.update(operating_dcf=value,dcf=driver_dcf.cases(m,value),no_improvement_case=agentic_valuation.no_improvement(m,value),research_profile='agentic-v3',historical=[dict(revenue=10)])
        m['investment_returns']=agentic_valuation.returns(m,value)
        document_research.require_publishable_valuation(m)
        text=investment_memo.operating_model_markdown(m)
        self.assertIn('Forward cash generation and funding',text)
        self.assertIn('2035',text)
        self.assertIn('Capacity commissioning',text)
        self.assertEqual(value['schema_version'],3)
        self.assertEqual(m['investment_returns'][0]['exit_year'],2028)

    def test_array_lengths_follow_horizon_and_legacy_five_periods_remain_valid(self):
        value=delayed_improvement();value['cases']['Base']['annual_capex']=[10]*5
        with self.assertRaisesRegex(ValueError,'10 annual values'):driver_dcf.cases(market(),value)
        old=spec();self.assertEqual(len(driver_dcf.cases(market(),old)[0]['forecast']),5)
        for years in (4,11,True):
            with self.assertRaises(ValueError):driver_dcf.periods('2026-06-01',years)

    def test_calculator_feedback_repairs_all_missing_loss_explanations_in_one_pass(self):
        value=delayed_improvement()
        for name in ('Base','Bull'):
            value['cases'][name]['drivers'][0]['annual_market_units']=[1]*10
        repaired=deepcopy(value)
        for name in ('Base','Bull'):
            repaired['cases'][name]['forward_path']['no_positive_cash_flow_reason']='Assumed low customer volume fails to cover fixed costs throughout the horizon.'
        requests=[]
        def provider(db,issuer,payload,evidence,validator):
            requests.append(deepcopy(payload))
            answer=deepcopy(value if len(requests)==1 else repaired)
            if len(requests)>1:
                # A correction must not accidentally delete an unchanged counterfactual.
                answer.pop('failure_case');answer.pop('failure_assumptions');answer.pop('failure_basis')
            return answer
        check=lambda candidate:agentic_valuation.validate_spec(candidate,market(),[],candidate['periods'],require_forward_path=True)
        with patch('equity_research.document_research.app.call_model',side_effect=provider):
            result=document_research.call_json(None,'TEST','Choose scenarios','Source notes',32000,check)
        self.assertEqual(len(requests),2)
        feedback=requests[1]['messages'][-1]['content']
        self.assertIn('forecast_economics_review',feedback)
        self.assertIn('"cases_missing_explanation": ["Base", "Bull"]',feedback)
        self.assertIn('"fcff":',feedback)
        self.assertIn('Do not force profitability',feedback)
        self.assertEqual(driver_dcf.cases(market(),result)[1]['value_per_share'],0)
        self.assertIn('failure_case',result)
        explicit=document_research.preserve_missing_fields({'rate':.1,'drivers':[1,2]},{'rate':None,'drivers':[]})
        self.assertEqual(explicit,{'rate':None,'drivers':[]})

    def test_forward_policy_is_generic_and_does_not_require_positive_outcome(self):
        self.assertNotIn('[5 numbers]',agentic_profile.ASSUMPTIONS)
        self.assertIn('Do not force positive values',agentic_profile.ASSUMPTIONS)
        self.assertIn('restructuring',agentic_profile.ASSUMPTIONS)
        self.assertIn('patent expiry',agentic_profile.ASSUMPTIONS)
        self.assertNotIn('five-year FCFF build',agentic_profile.prompts()['memo'])

    def test_app_backend_requests_ten_periods_and_validates_forward_model(self):
        url='https://issuer.example/report'
        anchors=market();anchors.update(company='Synthetic commissioning business',financial_currency='USD',
            shares_source_url=url,balance_source_url=url,
            historical=[dict(period_end='2026-03-31',filed_at='2026-05-01',source_url=url,months=3,
                revenue=0,operating_income=-100,operating_cash_flow=-100,capex=10,fcf_after_capex=-110)])
        notes=[dict(url=url,published_at='2026-05-01',observations=[])]
        quote=dict(price=10,price_date='2026-06-01',price_source_url='https://quote.example/TEST',price_basis='Synthetic test quote',currency='USD')
        def generated(db,ticker,stage,packet,prompt,validator,budget):
            if stage=='autonomous_financial_anchors':return validator(dict(market=anchors))
            if stage=='autonomous_model_classification':return validator(dict(biomedical=False))
            self.assertEqual(stage,'autonomous_assumptions')
            self.assertEqual(len(packet['forecast_periods']),10)
            from tests.test_valuation_checks import with_method_checks
            return validator(with_method_checks(delayed_improvement()))
        with tempfile.TemporaryDirectory() as folder,patch.object(document_research,'cached_output',side_effect=generated):
            result=autonomous_valuation.build(None,folder,'TEST','2026-06-01',notes,market_quote=quote,research_profile='agentic-v3',finalize=False)
            self.assertEqual(result['operating_dcf']['schema_version'],3)
            self.assertEqual(result['dcf'][1]['first_positive_fcff_year'],2031)
            self.assertEqual(len(result['dcf'][1]['forecast']),10)


if __name__=='__main__':unittest.main()
