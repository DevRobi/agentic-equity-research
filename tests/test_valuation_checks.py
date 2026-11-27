"""Valued three ways, demand completeness, each risk counted once, margin calibration, mandatory comp searches."""
from copy import deepcopy
import sqlite3
import unittest
from equity_research import agentic_valuation, driver_dcf, research_committee, valuation_checks, web_research
from tests.test_agentic_strategy import market


def with_method_checks(value):
    value['cross_checks'] = dict(
        normalized_year=value['periods'][-1]['year'], metric='ebit',
        comparables=[dict(name='Peer A', kind='peer', multiple=14, metric='ebit', date='2026-05-01'),
                     dict(name='Peer B', kind='peer', multiple=18, metric='ebit', date='2026-05-01'),
                     dict(name='Peer A acquires Target C', kind='transaction', multiple=22, metric='ebit', date='2024-01-01')],
        comparables_status='found', multiples=dict(Bear=10, Base=15, Bull=20),
        multiple_basis='Below the peer median for smaller scale and customer concentration.',
        weights=dict(dcf=0.5, multiples=0.5), weight_basis='Equal weights; the DCF leans on its terminal value.',
        replacement_cost=dict(value=500, money_unit='units', basis='Cost to rebuild permitted capacity.'))
    names = [d['name'] for d in value['cases']['Base']['drivers']]
    value['demand_inventory'] = [dict(stream=n, status='modeled', driver=n, size_basis='Customer volumes') for n in names] + [
        dict(stream='Export market', status='excluded', reason='No permit to sell outside the home market yet.')]
    value['risk_placement'] = [dict(risk='Contract award', applied_at=['drivers/0/approval_probability']),
                               dict(risk='Execution', applied_at=['Bear case']),
                               dict(risk='Financing', applied_at=['share_count_multiplier'])]
    value['margin_calibration'] = dict(evidence='Contribution margin from eight reported quarters and segment disclosures.',
                                       base_contribution_margin=0.6)
    return value


def checked(value, evidence=None, searched=True):
    from tests.test_forward_valuation import delayed_improvement
    return agentic_valuation.validate_spec(value, market(), [], value['periods'], require_forward_path=True,
                                           checks=dict(evidence=evidence, comparables_searched=searched))


def base_value():
    from tests.test_forward_valuation import delayed_improvement
    return with_method_checks(delayed_improvement())


class ValuationCheckTests(unittest.TestCase):
    def test_complete_specification_passes_and_triangulates(self):
        value = checked(base_value())
        m = market()
        cases = valuation_checks.triangulate(m, value, driver_dcf.cases(m, value))
        base = cases[1]
        t = base['triangulation']
        self.assertAlmostEqual(base['value_per_share'], 0.5 * t['dcf_value_per_share'] + 0.5 * t['exit_multiple_value_per_share'])
        self.assertAlmostEqual(base['upside'], base['value_per_share'] / m['price'] - 1)
        self.assertEqual(t['exit_multiple'], 15)
        self.assertIsNotNone(t['dcf_implied_multiple'])
        self.assertAlmostEqual(t['replacement_cost_value_per_share'], max(0, 500 - base['net_claims']) / base['valuation_shares'])
        # Applying twice must not blend twice.
        again = valuation_checks.triangulate(m, value, cases)
        self.assertAlmostEqual(again[1]['value_per_share'], base['value_per_share'])

    def test_missing_cross_checks_and_one_method_weighting_are_rejected(self):
        value = base_value(); del value['cross_checks']
        with self.assertRaisesRegex(ValueError, 'cross_checks'): checked(value)
        value = base_value(); value['cross_checks']['weights'] = dict(dcf=1, multiples=0)
        with self.assertRaisesRegex(ValueError, 'between 0.2 and 0.8'): checked(value)
        value = base_value(); value['cross_checks']['comparables'] = value['cross_checks']['comparables'][:2]
        with self.assertRaisesRegex(ValueError, 'precedent transactions'): checked(value)

    def test_not_found_comparables_only_after_searching(self):
        value = base_value(); value['cross_checks'].update(comparables=[], comparables_status='searched_not_found')
        checked(deepcopy(value), searched=True)
        with self.assertRaisesRegex(ValueError, 'only allowed after'): checked(value, searched=False)

    def test_modeled_stream_must_be_a_driver_and_exclusion_needs_reason(self):
        value = base_value(); value['demand_inventory'][0]['driver'] = 'Merged lump'
        with self.assertRaisesRegex(ValueError, 'not a Base driver'): checked(value)
        value = base_value(); value['demand_inventory'][-1]['reason'] = ''
        with self.assertRaisesRegex(ValueError, 'excluded without a reason'): checked(value)

    def test_risk_in_several_places_needs_reason(self):
        value = base_value()
        value['risk_placement'][0]['applied_at'] = ['drivers/0/approval_probability', 'drivers/0/economic_share', 'discount_rate']
        with self.assertRaisesRegex(ValueError, 'applied in 3 places'): checked(value)
        value['risk_placement'][0]['not_double_counted_because'] = 'Award risk versus share of an awarded contract are different risks.'
        checked(value)

    def test_margin_far_from_measured_contribution_needs_reason(self):
        evidence = dict(quarterly=dict(observations=8, r_squared=0.8, contribution_margin=0.7))
        value = base_value()
        for case in value['cases'].values(): case['cogs_ratio'] = [0.55] * 10
        with self.assertRaisesRegex(ValueError, 'differs from the 70%'): checked(deepcopy(value), evidence)
        value['margin_calibration']['reason_for_difference'] = ('Segment disclosures show the measured margin includes a one-off '
                                                                'high-margin quarter and a mix that will not repeat as grout ramps.')
        result = checked(value, evidence)
        self.assertAlmostEqual(result['margin_calibration']['measured_contribution_margin'], 0.7)
        # A poor fit does not bind the model.
        weak = dict(quarterly=dict(observations=8, r_squared=0.2, contribution_margin=0.7))
        value = base_value()
        for case in value['cases'].values(): case['cogs_ratio'] = [0.55] * 10
        checked(value, weak)

    def test_operating_leverage_fits_contribution_margin(self):
        db = sqlite3.connect(':memory:')
        for table in ('pl_quarterly', 'pl_financials'):
            db.execute(f'CREATE TABLE {table}(ticker,period_end,field,value,source)')
        for i, revenue in enumerate([10, 12, 15, 11, 14, 18, 13, 16]):
            period = f'2025-{i + 1:02d}-28'
            db.execute("INSERT INTO pl_quarterly VALUES('T',?,?,?,'sec')", (period, 'revenue', revenue))
            db.execute("INSERT INTO pl_quarterly VALUES('T',?,?,?,'sec')", (period, 'operating_income', 0.7 * revenue - 9))
        result = valuation_checks.operating_leverage(db, 'T')
        self.assertAlmostEqual(result['quarterly']['contribution_margin'], 0.7)
        self.assertAlmostEqual(result['quarterly']['implied_fixed_costs_per_year'], 36)
        self.assertAlmostEqual(result['quarterly']['r_squared'], 1)
        self.assertEqual(valuation_checks.reliable_margin(result), ('quarterly', result['quarterly']['contribution_margin']))


class SearchAndReconcileTests(unittest.TestCase):
    def test_first_round_must_search_peers_and_transactions(self):
        plan = dict(queries=[dict(query='q', question='q', purpose='financials')])
        with self.assertRaisesRegex(ValueError, 'peer_multiples, precedent_transactions'):
            web_research.validate_plan(plan, 4, web_research.REQUIRED_PURPOSES)
        plan['queries'] += [dict(query='peers', question='peers', purpose='peer_multiples'),
                            dict(query='deals', question='deals', purpose='precedent_transactions')]
        result = web_research.validate_plan(plan, 4, web_research.REQUIRED_PURPOSES)
        self.assertEqual([q['purpose'] for q in result['queries']], ['financials', 'peer_multiples', 'precedent_transactions'])

    def test_double_count_pattern(self):
        for text in ('The award risk is double-counted', 'stacked haircuts on grout', 'same risk appears in the discount rate'):
            self.assertTrue(research_committee.DOUBLE.search(text))
        self.assertFalse(research_committee.DOUBLE.search('Raise the price per gallon'))


if __name__ == '__main__': unittest.main()
