import unittest

from equity_research import results_view


def item(ticker, created, base_upside, company=None, **extra):
    row = dict(ticker=ticker, company=company or ticker, created_at=created, as_of=created[:10], currency='USD', price=10.0,
               bear=5.0, base=10 * (1 + base_upside) if base_upside is not None else None, bull=20.0, bear_upside=-0.5,
               base_upside=base_upside, bull_upside=1.0, classification=None, forecast_years=10, historical=False,
               floored_cases=[], path='p', profile='agentic-v3')
    row.update(extra)
    return row


class ResultsViewTests(unittest.TestCase):
    def test_latest_run_per_ticker_unless_all_runs(self):
        memos = [item('AAA', '2026-01-01', 0.1), item('AAA', '2026-03-01', 0.3), item('BBB', '2026-02-01', -0.2)]
        latest = results_view.frame(memos)
        self.assertEqual(list(latest['ticker']), ['AAA', 'BBB'])
        self.assertEqual(latest.loc[0, 'base_upside'], 0.3)
        self.assertEqual(len(results_view.frame(memos, all_runs=True)), 3)

    def test_sorting_and_missing_values_last(self):
        memos = [item('AAA', '2026-01-01', 0.1, 'zeta'), item('BBB', '2026-02-01', None, 'Alpha'), item('CCC', '2026-03-01', 0.5, 'beta')]
        self.assertEqual(list(results_view.frame(memos)['ticker']), ['CCC', 'AAA', 'BBB'])
        self.assertEqual(list(results_view.frame(memos, sort='Company')['company']), ['Alpha', 'beta', 'zeta'])
        self.assertEqual(list(results_view.frame(memos, sort='Date')['ticker']), ['CCC', 'BBB', 'AAA'])

    def test_flags_label_floored_and_missing_values_without_inventing_numbers(self):
        floored = item('AAA', '2026-01-01', -1.0, floored_cases=['Bear', 'Base', 'No improvement'], historical=True)
        self.assertEqual(results_view.flags(floored), 'Bear/Base: equity < 0, shown as 0 · Historical replay')
        missing = item('BBB', '2026-01-01', None, bear=None)
        self.assertEqual(results_view.flags(missing), 'Bear/Base: not valued')
        none = item('CCC', '2026-01-01', None, bear=None, bull=None)
        self.assertEqual(results_view.flags(none), 'No valuation (evidence only)')
        self.assertTrue(results_view.frame([none])['base'].isna().all())

    def test_empty(self):
        self.assertTrue(results_view.frame([]).empty)


if __name__ == '__main__':
    unittest.main()
