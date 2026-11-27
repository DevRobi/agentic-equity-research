import unittest

import pandas as pd

from equity_research import valuation


class ValuationTests(unittest.TestCase):
    def test_cash_capex_includes_separate_intangible_purchases_once(self):
        frame = pd.DataFrame({pd.Timestamp('2025-12-31'): {
            'PurchaseOfPPE': -80, 'PurchaseOfIntangibles': -10,
            'CapitalExpenditure': -80,
        }})
        amount, basis = valuation.cash_capex(frame, frame.columns[0])
        self.assertEqual(amount, 90)
        self.assertIn('intangible', basis)

    def test_operating_dcf_reconciles_to_equity_value_and_price(self):
        rows = [
            dict(revenue=1000, operating_income=150, depreciation_amortization=50,
                 capex=70, working_capital_cash_effect=-10, effective_tax_rate=.25,
                 fcf_after_capex=110, net_income=90, ebitda=200),
            dict(revenue=900, operating_income=125, depreciation_amortization=45,
                 capex=60, working_capital_cash_effect=-9, effective_tax_rate=.24),
            dict(revenue=800, operating_income=100, depreciation_amortization=40,
                 capex=50, working_capital_cash_effect=-8, effective_tax_rate=.23),
        ]
        snapshot = dict(historical=rows, equity_bridge=100, shares_outstanding=10,
                        market_cap=1000, enterprise_value=1100)
        cases = valuation.dcf_cases(snapshot)
        self.assertEqual([c['case'] for c in cases], ['Bear', 'Base', 'Bull'])
        self.assertTrue(all(len(c['forecast']) == valuation.FORECAST_YEARS for c in cases))
        self.assertLess(cases[0]['value_per_share'], cases[1]['value_per_share'])
        self.assertLess(cases[1]['value_per_share'], cases[2]['value_per_share'])
        for case in cases:
            self.assertAlmostEqual(case['equity_value'], case['enterprise_value'] - 100)
            self.assertAlmostEqual(case['value_per_share'], case['equity_value'] / 10)
            self.assertAlmostEqual(case['upside'], case['equity_value'] / 1000 - 1)
            year = case['forecast'][0]
            self.assertAlmostEqual(year['fcff'], year['nopat'] + year['depreciation_amortization']
                                   - year['capex'] + year['working_capital_cash_effect'])
        reverse=valuation.reverse_dcf(snapshot)
        self.assertEqual(reverse['status'],'illustrative')
        assumed=reverse['assumptions'] | {'target_ebit_margin':reverse['required_target_ebit_margin']}
        implied=valuation.dcf_cases(snapshot,{'Price-implied':assumed})[0]
        self.assertAlmostEqual(implied['equity_value'],snapshot['market_cap'],places=6)
        sensitivity=valuation.dcf_sensitivity(snapshot)
        self.assertEqual(len(sensitivity),5)
        self.assertEqual(len(sensitivity[0]['values']),5)
        self.assertAlmostEqual(sensitivity[2]['values'][2]['value_per_share'],cases[1]['value_per_share'])
        self.assertLess(sensitivity[4]['values'][2]['value_per_share'],cases[1]['value_per_share'])
        self.assertLess(sensitivity[2]['values'][0]['value_per_share'],cases[1]['value_per_share'])

    def test_missing_cash_or_invalid_terminal_rate_withholds_value(self):
        snapshot = dict(historical=[], equity_bridge=None, shares_outstanding=10, market_cap=100)
        case = valuation.dcf_cases(snapshot, {'Base': dict(revenue_growth=.03,
            target_ebit_margin=.10, capex_ratio=.05, wc_cash_ratio=-.01,
            discount_rate=.02, terminal_growth=.03)})[0]
        self.assertEqual(case['status'], 'unavailable')
        self.assertIsNone(case['value_per_share'])

    def test_loss_year_dcf_does_not_book_immediate_tax_refund(self):
        snapshot = dict(historical=[dict(revenue=100, operating_income=-50)],
                        equity_bridge=0, shares_outstanding=10, market_cap=100)
        assumption = dict(starting_revenue=100, starting_ebit_margin=-.5,
                          depreciation_ratio=.01, tax_rate=.25, revenue_growth=.2,
                          target_ebit_margin=.2, capex_ratio=.01, wc_cash_ratio=0,
                          discount_rate=.12, terminal_growth=.02)
        result = valuation.dcf_cases(snapshot, {'Base': assumption})[0]
        first = result['forecast'][0]
        self.assertLess(first['ebit'], 0)
        self.assertEqual(first['nopat'], first['ebit'])

    def test_ratios_do_not_invent_a_positive_fcf_multiple(self):
        snapshot = dict(market_cap=100, enterprise_value=120,
                        historical=[dict(net_income=10, fcf_after_capex=-2,
                                         revenue=50, ebitda=20, operating_income=15)])
        result = valuation.ratios(snapshot)
        self.assertIsNone(result['P / annual FCF'])
        self.assertEqual(result['Annual FCF yield'], -.02)


if __name__ == '__main__':
    unittest.main()


class CompanyAnchoredDefaultsTests(unittest.TestCase):
    """Default scenarios follow the company's own history, not one template for everyone."""

    def snapshot(self, revenues, currency='USD', debt=0):
        rows = [dict(revenue=r, operating_income=r * .2, depreciation_amortization=r * .04, capex=r * .04,
                     working_capital_cash_effect=-(r - revenues[i + 1]) * .3 if i + 1 < len(revenues) else -1,
                     effective_tax_rate=.21, net_income=r * .15, diluted_eps=r * .15 / 10, fcff=r * .14)
                for i, r in enumerate(revenues)]
        mcap = revenues[0] * 4
        return dict(historical=rows, currency=currency, financial_currency=currency, price=mcap / 10,
                    market_cap=mcap, debt=debt, equity_bridge=debt, shares_outstanding=10,
                    enterprise_value=mcap + debt)

    def test_base_growth_is_the_company_revenue_cagr(self):
        snap = self.snapshot([1464.1, 1331, 1210, 1100, 1000])  # 10% a year
        cases = valuation.default_cases(snap)
        self.assertAlmostEqual(cases['Base']['revenue_growth'], 0.10, places=6)
        self.assertLess(cases['Bear']['revenue_growth'], 0.10)
        self.assertGreater(cases['Bull']['revenue_growth'], 0.10)

    def test_working_capital_scales_with_revenue_growth_not_revenue(self):
        snap = self.snapshot([1464.1, 1331, 1210, 1100, 1000])
        self.assertAlmostEqual(valuation.incremental_wc_ratio(snap['historical']), -0.3, places=6)
        flat = dict(valuation.default_cases(snap)['Base'], revenue_growth=0.0)
        year1 = valuation.dcf_cases(snap, {'Flat': flat})[0]['forecast'][0]
        self.assertAlmostEqual(year1['working_capital_cash_effect'], 0.0)  # no growth, no WC drain

    def test_ten_year_horizon_fades_growth_to_terminal(self):
        snap = self.snapshot([1464.1, 1331, 1210, 1100, 1000])
        base = valuation.dcf_cases(snap)[1]
        self.assertEqual(len(base['forecast']), 10)
        sales = [y['revenue'] for y in base['forecast']]
        last_growth = sales[-1] / sales[-2] - 1
        self.assertAlmostEqual(last_growth, base['terminal_growth'], places=6)

    def test_low_rate_currency_discount_and_terminal_guardrails(self):
        cases = valuation.default_cases(self.snapshot([1100, 1000, 900], currency='JPY'))
        for name, case in cases.items():
            self.assertGreaterEqual(case['discount_rate'] - case['terminal_growth'], valuation.MIN_SPREAD - 1e-9, name)
        self.assertGreaterEqual(cases['Base']['discount_rate'], valuation.MIN_DISCOUNT)
        self.assertGreater(cases['Bear']['discount_rate'], cases['Base']['discount_rate'])

    def test_debt_lowers_the_discount_rate_below_cost_of_equity(self):
        unlevered = valuation.wacc_for(self.snapshot([1100, 1000, 900]))
        levered = valuation.wacc_for(self.snapshot([1100, 1000, 900], debt=2000))
        self.assertLess(levered, unlevered)

    def test_forward_multiples_use_year_three(self):
        snap = self.snapshot([1464.1, 1331, 1210, 1100, 1000])
        base = valuation.dcf_cases(snap)[1]
        fwd = base['forward']
        self.assertEqual(fwd['year'], 3)
        self.assertAlmostEqual(fwd['ev_fcf'], snap['enterprise_value'] / base['forecast'][2]['fcff'])
        self.assertLess(fwd['pe'], valuation.current_multiples(snap)['pe'])  # earnings grow, P/E falls

    def test_implied_growth_reproduces_the_price(self):
        snap = self.snapshot([1464.1, 1331, 1210, 1100, 1000])
        g = valuation.implied_growth(snap)
        self.assertIsNotNone(g)
        base = dict(valuation.default_cases(snap)['Base'], revenue_growth=g)
        value = valuation.dcf_cases(snap, {'Implied': base})[0]['value_per_share']
        self.assertAlmostEqual(value, snap['price'], delta=snap['price'] * 1e-6)
