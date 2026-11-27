import json
from pathlib import Path
import unittest
from unittest.mock import patch

from equity_research import historical_test, investment_memo, web_discovery


PACKET = Path(__file__).resolve().parents[1] / 'outputs/historical-tests/packets/OMER_2026-06-01.json'


class PatientDcfTest(unittest.TestCase):
    @unittest.skipUnless(PACKET.exists(), 'needs the local OMER replay packet under outputs/ (not in the public copy)')
    def test_omer_waterfall_is_bounded_and_arithmetic_reconciles(self):
        _, _, market, audit = historical_test.prepare(PACKET)
        self.assertTrue(audit['valuation_ready'])
        for case in market['dcf']:
            for row in case['forecast']:
                self.assertLessEqual(row['treated_patients'], row['incident_cases'])
                self.assertLessEqual(row['eu_treated_patients'], row['eu_incident_cases'])
                self.assertAlmostEqual(row['revenue'], row['treated_patients'] * row['net_revenue_per_course'] + row['eu_expected_revenue'])
                self.assertAlmostEqual(row['ebit'], row['revenue'] - row['cogs'] - row['fixed_opex'])
                self.assertAlmostEqual(row['fcff'], row['nopat'] + row['depreciation_amortization'] - row['capex'] + row['working_capital_cash_effect'])
        bear, base, bull = market['dcf']
        self.assertEqual(base['forecast'][-1]['revenue'], 433_250_000)
        self.assertEqual(base['forecast'][-1]['eu_expected_revenue'], 56_250_000)
        self.assertEqual(base['forecast'][0]['working_capital_cash_effect'], -5_220_000)
        self.assertEqual(base['opening_product_revenue'], 0)
        self.assertEqual(bull['forecast'][-1]['revenue'], 820_050_000)
        self.assertEqual(bear['terminal_value'], 0)
        self.assertLess(base['value_per_share'], bull['value_per_share'])

    @unittest.skipUnless(PACKET.exists(), 'needs the local OMER replay packet under outputs/ (not in the public copy)')
    def test_unfrozen_patient_source_is_rejected(self):
        packet = json.loads(PACKET.read_text())
        packet['market']['patient_dcf']['evidence']['price'] = 'https://example.org/not-frozen'
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', dir=PACKET.parent, delete=False) as tmp:
            json.dump(packet, tmp)
            path = Path(tmp.name)
        try:
            with self.assertRaisesRegex(ValueError, 'frozen pre-cutoff sources'):
                historical_test.prepare(path)
        finally:
            path.unlink()

    def test_search_outputs_unverified_leads(self):
        import io, tempfile
        class Response(io.BytesIO):
            pass
        def fake_fetcher(prompt, max_uses):
            self.assertIn('2026-06-01', prompt)
            return '{"sources": []}', {'https://www.sec.gov/x'}
        with tempfile.TemporaryDirectory() as tmp:
            path = web_discovery.discover('OMER', '2026-06-01', Path(tmp)/'leads.json', fetcher=fake_fetcher)
            saved = json.loads(path.read_text())
            self.assertEqual(saved['status'], 'unverified_search_leads')
            self.assertEqual(saved['consulted_urls'], ['https://www.sec.gov/x'])


if __name__ == '__main__':
    unittest.main()
