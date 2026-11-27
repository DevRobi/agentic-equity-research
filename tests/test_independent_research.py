import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from equity_research import app, disclosures, document_research as research, historical_test
from equity_research import independent_profile, patient_dcf, investment_memo


class IndependentResearchTest(unittest.TestCase):
    def test_independent_missing_valuation_is_explicit_and_standard_gate_stays_strict(self):
        snapshot=dict(research_profile='independent-v1',valuation_status='insufficient_evidence',
            valuation_gaps=['Observed treatment uptake is unavailable.'],historical=[{}],
            price_date='2025-01-02',price=10,currency='USD',market_cap=100,
            shares_outstanding=10,shares_date='2025-01-01',ratios={'P / sales':2},dcf=[])
        self.assertIs(research.require_publishable_valuation(snapshot),snapshot)
        text=investment_memo.markdown(dict(title='Independent research',as_of='2025-01-02',
            historical_test=True,valuation=snapshot,sections=[dict(heading='Investment thesis',
            body='Evidence does not establish value.',note_ids=[])]))
        self.assertIn('valuation not established',text)
        self.assertIn('Observed treatment uptake is unavailable.',text)
        self.assertNotIn('Base case annual DCF',text)
        with self.assertRaisesRegex(ValueError,'bear, base and bull'):
            research.require_publishable_valuation(dict(snapshot,research_profile='standard'))

    def test_profile_is_used_for_reading_synthesis_draft_and_review(self):
        with tempfile.TemporaryDirectory() as directory:
            db = app.connect(directory)
            try:
                research.initialize(db)
                disclosures.ingest(db, directory, issuer_id='IMPROVE:TEST', title='Public results',
                    url='https://example.org/results', published_at='2025-01-01',
                    raw=b'Revenue increased on customer demand.', allow_ai=True)
                market = dict(research_profile='independent-v1', price_date='2025-01-02',
                    currency='USD', historical=[{}], ratios={'P / sales': 2, 'EV / sales': 3},
                    dcf=[dict(case=name, status='illustrative', forecast=[{}]*5, value_per_share=1)
                         for name in ('Bear', 'Base', 'Bull')])
                jid = research.enqueue_historical(db, 'TEST', '2025-01-02', market, 'fresh-independent')
                prompts = []

                def model(db, ticker, prompt, content, max_output=8192, validator=lambda x:x, as_of=None):
                    prompts.append(prompt)
                    self.assertEqual(as_of, '2025-01-02')
                    if prompt == independent_profile.READ:
                        return validator(dict(summary='Demand grew.', observations=[dict(kind='reported',
                            statement='Revenue increased.', support='Revenue increased', page=None)], questions=[], limitations=[]))
                    packet = json.loads(content)
                    ids = [obs['note_id'] for note in packet['notes'] for obs in note['observations']]
                    if prompt == independent_profile.SYNTHESIS:
                        return validator(dict(thesis='Conditional growth.', questions=[dict(question='Why?',answer='Demand.',note_ids=ids)],
                            valuation_drivers=[dict(driver=name,causal_chain='Demand raises sales.',dcf_levers='Revenue.',
                                multiple_logic='Uncertain.',counterevidence_or_unknown='Competition.',note_ids=ids)
                                for name in ('Demand','Cash conversion')]))
                    if prompt == independent_profile.REVIEW:
                        return validator(dict(feedback=[]))
                    return validator(dict(title='Fresh independent memo', sections=[dict(heading=h,
                        body='An assessment supported by the supplied public document.',note_ids=ids) for h in research.HEADINGS]))

                with patch.object(research, 'call_json', side_effect=model):
                    research.run_job(db, directory, jid)
                self.assertEqual(prompts, [independent_profile.READ, independent_profile.SYNTHESIS,
                                          independent_profile.MEMO, independent_profile.REVIEW])
                self.assertEqual(db.execute('SELECT status FROM document_research_jobs WHERE id=?',(jid,)).fetchone()[0], 'complete')
            finally:
                db.close()

    def test_standard_and_independent_same_date_are_both_selectable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for suffix, profile in (('original','standard'),('independent','independent-v1')):
                (root/(suffix+'.json')).write_text(json.dumps(dict(ticker='TEST',as_of='2025-01-02',research_profile=profile)))
            choices = historical_test.available_packets(root)
            self.assertEqual(set(choices), {'TEST · 2025-01-02','TEST · 2025-01-02 · Independent'})

    def test_patient_stub_uses_remaining_period_capacity_and_discount_time(self):
        snapshot = dict(equity_bridge=0, shares_outstanding=10, price=1)
        scenario = dict(incidence=.1,annual_transplant_growth=0,treated_patients=[10]*5,
            net_revenue_per_course=100,cogs_ratio=.1,fixed_opex=[100]*5,
            depreciation_amortization=[0]*5,capex=[0]*5,working_capital_investment_ratio=0,
            tax_rate=0,discount_rate=.1,terminal_growth=0)
        spec = dict(annual_us_transplants=1000,transplant_baseline_year=2025,first_forecast_year=2025,
            first_period_years=.5,list_price_per_course=100,cases={n:dict(scenario) for n in ('Bear','Base','Bull')})
        case = patient_dcf.cases(snapshot,spec)[0]
        self.assertEqual(case['forecast'][0]['transplants'], 500)
        self.assertEqual(case['forecast'][0]['discount_years'], .5)
        self.assertAlmostEqual(case['forecast'][0]['present_value'],800/1.1**.5)
        expected = sum(r['present_value'] for r in case['forecast'])+case['terminal_value']/1.1**4.5
        self.assertAlmostEqual(case['enterprise_value'],expected)
        spec['cases']['Bear']['treated_patients']=[51]*5
        with self.assertRaisesRegex(ValueError,'exceed modeled incident cases'):
            patient_dcf.cases(snapshot,spec)


if __name__ == '__main__':
    unittest.main()
