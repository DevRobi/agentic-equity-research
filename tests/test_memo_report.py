import contextlib
import importlib.util
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from equity_research import memo_report as report


def case(name, value, raw=None, forecast=(), **extra):
    return dict(case=name, value_per_share=value, raw_equity_value=raw, discount_rate=0.12, terminal_growth=0.02,
                forecast=[dict(year=2026 + i, fcff=f) for i, f in enumerate(forecast)], **extra)


def sample_memo():
    return {
        'title': 'Acme <script>alert(1)</script> & Co',
        'as_of': '2026-06-01', 'research_profile': 'agentic-v3', 'historical_test': True,
        'valuation': {
            'currency': 'USD', 'price': 10.0, 'price_date': '2026-06-01', 'market_cap': 772e6, 'ticker': 'ACME',
            'dcf': [case('Bull', 15.0, 1.5e8, (-5e6, 2e6, 9e6)), case('Bear', 0.0, -3e8, (-9e6, -8e6, -7e6)),
                    case('Base', 12.5, 1.2e8, (-6e6, 1e6, 4e6), first_positive_fcff_year=2027)],
            'no_improvement_case': case('No improvement', None, forecast=(), reason='Revenue path not established'),
            'warnings': ['All forward scenario parameters are assumptions.'],
        },
        'opportunity': {'opportunity_type': 'material_improvement', 'downside_protection': 'not_demonstrated',
                        'rationale': 'Launch is early (Nabcdef123456).'},
        'sections': [
            {'heading': 'Investment thesis', 'body': 'Sales grew (Nabcdef123456, N111111111111).\nSecond paragraph.',
             'note_ids': ['Nabcdef123456', 'N111111111111', 'Nmissing00000', 'Nabcdef123456']},
            {'heading': 'Valuation', 'body': 'Value is assumption driven.', 'note_ids': ['N111111111111']},
        ],
        'source_index': {
            'Nabcdef123456': dict(title='10-Q', url='https://www.sec.gov/x.htm', published_at='2026-05-13', page=4,
                                  evidence_status='verified_text', statement='Net sales were $9.9 million.'),
            'N111111111111': dict(title='Bad link', url='javascript:alert(1)', published_at=None, page=None,
                                  evidence_status='text_not_verified', statement='Unverified <b>claim</b>.'),
        },
        'review': {'unresolved': ['Patient demand is undisclosed.']},
    }


class ScenarioDataTests(unittest.TestCase):
    def test_cases_are_ordered_and_upside_is_recomputed(self):
        rows = report.scenario_rows(sample_memo()['valuation'])
        self.assertEqual([r['case'] for r in rows], ['Bear', 'Base', 'Bull', 'No improvement'])
        base = rows[1]
        self.assertAlmostEqual(base['upside'], 0.25)
        self.assertEqual(base['first_positive_fcff_year'], 2027)

    def test_negative_equity_is_flagged_as_floored_and_missing_value_keeps_reason(self):
        rows = {r['case']: r for r in report.scenario_rows(sample_memo()['valuation'])}
        self.assertTrue(rows['Bear']['floored_at_zero'])
        self.assertFalse(rows['Base']['floored_at_zero'])
        self.assertIsNone(rows['No improvement']['upside'])
        self.assertEqual(rows['No improvement']['reason'], 'Revenue path not established')

    def test_missing_price_or_valuation_does_not_raise(self):
        self.assertEqual(report.scenario_rows(None), [])
        rows = report.scenario_rows({'dcf': [case('Base', 5.0)]})
        self.assertIsNone(rows[0]['upside'])

    def test_fcff_rows_are_long_format_per_case_and_year(self):
        rows = report.fcff_rows(sample_memo()['valuation'])
        self.assertEqual(len(rows), 9)
        self.assertEqual(rows[0], dict(case='Bear', year=2026, fcff=-9e6, revenue=None, ebit=None))

    def test_evidence_rows_join_source_index_and_skip_unknown_or_duplicate_ids(self):
        rows = report.evidence_rows(sample_memo())
        self.assertEqual([(r['section'], r['note_id']) for r in rows],
                         [('Investment thesis', 'Nabcdef123456'), ('Investment thesis', 'N111111111111'), ('Valuation', 'N111111111111')])
        self.assertEqual(report.evidence_summary(sample_memo()), {'verified_text': 1, 'text_not_verified': 1})

    def test_excerpt_verification_counts_as_verified_and_long_quotes_are_shortened(self):
        self.assertEqual(report.verified_count({'verified_text': 2, 'verified_excerpt': 1, 'unlocated': 4}), 3)
        long = 'word ' * 200
        self.assertLessEqual(len(report.shorten(long)), 422)
        self.assertTrue(report.shorten(long).endswith('…'))

    def test_inline_note_markers_are_removed(self):
        self.assertEqual(report.clean('Sales grew (Nabcdef123456, N111111111111).'), 'Sales grew.')
        self.assertEqual(report.clean('Kept (not a marker).'), 'Kept (not a marker).')


class HtmlMemoTests(unittest.TestCase):
    def setUp(self):
        self.page = report.render_html(sample_memo(), 'ACME', generated_at='2026-11-24')

    def test_untrusted_text_is_escaped(self):
        self.assertNotIn('<script>', self.page)
        self.assertIn('Acme &lt;script&gt;alert(1)&lt;/script&gt; &amp; Co', self.page)
        self.assertIn('Unverified &lt;b&gt;claim&lt;/b&gt;.', self.page)

    def test_only_http_links_are_rendered(self):
        self.assertIn('href="https://www.sec.gov/x.htm"', self.page)
        self.assertNotIn('javascript:', self.page)

    def test_page_contains_charts_scenarios_and_verification(self):
        self.assertEqual(self.page.count('<svg'), 2)
        self.assertIn('Price USD 10.00', self.page)
        self.assertIn('+25%', self.page)
        self.assertIn('equity &lt; 0, floored', self.page)
        self.assertIn('No improvement: not valued — Revenue path not established', self.page)
        self.assertIn('1/2', self.page)  # verified cited notes KPI
        self.assertNotIn('Nabcdef123456)', self.page)  # markers stripped from prose

    def test_memo_without_valuation_still_renders(self):
        memo = sample_memo()
        memo['valuation'] = None
        page = report.render_html(memo, 'ACME')
        self.assertNotIn('Valuation scenarios', page)
        self.assertIn('Evidence cited', page)


class LoadingTests(unittest.TestCase):
    def test_load_and_discover_read_saved_memos_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'run' / 'research.sqlite3'
            path.parent.mkdir()
            with closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE investment_memos(ticker TEXT, result TEXT, created_at TEXT)')
                db.execute('INSERT INTO investment_memos VALUES(?,?,?)', ('ACME', json.dumps(sample_memo()), '2026-11-01T00:00:00'))
                db.commit()
            before = path.stat().st_mtime_ns
            ticker, memo, created = report.load_memo(path, 'ACME')
            self.assertEqual((ticker, memo['as_of']), ('ACME', '2026-06-01'))
            found = report.discover([Path(tmp)])
            self.assertEqual(found[0]['forecast_years'], 3)
            self.assertEqual(path.stat().st_mtime_ns, before)
            with self.assertRaises(ValueError):
                report.load_memo(path, 'NOPE')

    def test_cli_writes_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'research.sqlite3'
            with closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE investment_memos(ticker TEXT, result TEXT, created_at TEXT)')
                db.execute('INSERT INTO investment_memos VALUES(?,?,?)', ('ACME', json.dumps(sample_memo()), '2026-11-01'))
                db.commit()
            out = Path(tmp) / 'memo.html'
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(report.main(['ACME', '--db', str(path), '-o', str(out)]), 0)
            self.assertIn('<!doctype html>', out.read_text())


@unittest.skipUnless(importlib.util.find_spec('streamlit') and importlib.util.find_spec('altair'), 'web extras not installed')
class ChartTests(unittest.TestCase):
    def test_altair_specs_include_price_rule_and_all_cases(self):
        from equity_research import memo_viewer_ui as ui
        valuation = sample_memo()['valuation']
        spec = ui.scenario_chart(valuation).to_dict()
        self.assertEqual(len(spec['layer']), 4)  # bars, labels, price rule, price label
        path = ui.fcff_chart(valuation).to_dict()
        self.assertEqual(len(path['layer']), 2)
        self.assertIsNone(ui.scenario_chart({'dcf': [case('Base', None)]}))
        self.assertIsNone(ui.fcff_chart({'dcf': []}))


if __name__ == '__main__':
    unittest.main()
