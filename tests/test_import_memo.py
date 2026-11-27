"""import-memo: a memo written in Claude Code passes the same quote, cutoff and DCF checks as the API path."""
import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from equity_research import import_memo, memo_report
from equity_research.document_research import HEADINGS

SPEC = Path(__file__).resolve().parents[1] / '.claude/skills/research-memo/example_valuation_spec.json'
SOURCE = ('Omeros Corporation quarterly report. YARTEMLEA net sales were $9.9 million for the three months ended '
          'March 31, 2026. As of March 31, 2026, we had cash and investments of $135.3 million. '
          'There were 71,996,171 shares of common stock outstanding as of March 27, 2026.')


def memo(**changes):
    value = {
        'ticker': 'OMER', 'as_of': '2026-06-01', 'title': 'Omeros: launch is early',
        'opportunity': {'opportunity_type': 'material_improvement', 'rationale': 'Launch underway.',
                        'realization_path': 'Repeat demand.', 'capital_allocation': 'Funding needed.',
                        'no_improvement_judgment': 'Losses continue.', 'downside_protection': 'unsupported', 'note_ids': ['N1']},
        'sources': [{'id': 'S1', 'url': 'https://www.sec.gov/omer-10q.htm', 'title': 'OMER 10-Q', 'published_at': '2026-05-13',
                     'relation': 'company', 'file': 'sources/10q.txt'}],
        'notes': [{'id': 'N1', 'source': 'S1', 'kind': 'reported', 'statement': 'Q1 net sales were $9.9 million.',
                   'quote': 'YARTEMLEA net sales were $9.9 million for the three months ended March 31, 2026'},
                  {'id': 'N2', 'source': 'S1', 'kind': 'reported', 'statement': 'Cash was $135.3 million.',
                   'quote': 'we had cash and investments of $135.3 million'}],
        'sections': [{'heading': h, 'body': f'{h} prose (N1).', 'note_ids': ['N1'] if i % 2 == 0 else ['N2']} for i, h in enumerate(HEADINGS)],
        'market': {'price': 10.72, 'price_date': '2026-06-01', 'currency': 'USD', 'shares_outstanding': 71996171,
                   'shares_date': '2026-03-27', 'shares_source': 'S1', 'debt': 70785000, 'cash': 135316000,
                   'balance_date': '2026-03-31', 'balance_source': 'S1'},
        'valuation_spec': json.loads(SPEC.read_text()),
        'review': {'unresolved': ['Patient starts are undisclosed.']},
    }
    value.update(changes)
    return value


class ImportMemoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'work' / 'sources').mkdir(parents=True)
        (self.root / 'work' / 'sources' / '10q.txt').write_text(SOURCE)
        self.data = self.root / 'data'
        self.data.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def run_import(self, value):
        path = self.root / 'work' / 'memo.json'
        path.write_text(json.dumps(value))
        return import_memo.import_memo('OMER', path, self.data, self.root / 'outputs', today=date(2026, 11, 24))

    def test_valid_memo_is_validated_valued_and_saved_where_the_app_finds_it(self):
        report = self.run_import(memo())
        self.assertEqual(report['verified'], 2)
        self.assertEqual([c['case'] for c in report['cases']], ['Bear', 'Base', 'Bull', 'No improvement'])
        found = memo_report.discover([self.data / 'research.sqlite3', self.root / 'outputs'])
        self.assertEqual(len(found), 2)
        self.assertTrue(all(item['forecast_years'] == 10 for item in found))
        _, saved, _ = memo_report.load_memo(self.data / 'research.sqlite3', 'OMER')
        self.assertEqual(saved['research_profile'], 'claude-code-v1')
        self.assertEqual(saved['valuation']['operating_dcf']['schema_version'], 3)
        self.assertNotIn('(N1)', saved['sections'][0]['body'])
        self.assertTrue(all(item['evidence_status'] == 'verified_text' for item in saved['source_index'].values()))
        # Same Python DCF as the API path: the Bull case for this spec is the known OMER replay value.
        bull = next(c for c in saved['valuation']['dcf'] if c['case'] == 'Bull')
        self.assertAlmostEqual(bull['value_per_share'], 4.064, places=2)

    def test_fabricated_quote_is_rejected_and_nothing_is_saved(self):
        bad = memo()
        bad['notes'][1]['quote'] = 'we had cash and investments of $935.3 million'
        with self.assertRaises(import_memo.MemoRejected) as caught:
            self.run_import(bad)
        self.assertTrue(any('N2' in p and 'not found verbatim' in p for p in caught.exception.problems))
        self.assertFalse((self.data / 'research.sqlite3').exists())

    def test_post_cutoff_source_missing_sections_and_bad_spec_are_all_reported(self):
        bad = memo(sections=memo()['sections'][:3])
        bad['sources'][0]['published_at'] = '2026-07-01'
        bad['valuation_spec'] = dict(bad['valuation_spec'], assumptions=[])
        with self.assertRaises(import_memo.MemoRejected) as caught:
            self.run_import(bad)
        text = ' | '.join(caught.exception.problems)
        self.assertIn('after the 2026-06-01 cutoff', text)
        self.assertIn('sections must be exactly', text)
        self.assertIn('valuation_spec', text)

    def test_quote_matching_tolerates_only_whitespace_and_typography(self):
        ok = memo()
        ok['notes'][0]['quote'] = 'YARTEMLEA  net sales were\n$9.9 million for the three months ended March 31, 2026'
        self.assertEqual(self.run_import(ok)['verified'], 2)

    def test_cli_prints_rejections_and_exit_code(self):
        bad = memo()
        bad['notes'][0]['quote'] = 'YARTEMLEA net sales were $99 million in the quarter'
        path = self.root / 'work' / 'memo.json'
        path.write_text(json.dumps(bad))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = import_memo.main(['--data-dir', str(self.data), 'import-memo', 'OMER', str(path), '--output-root', str(self.root / 'o')])
        self.assertEqual(code, 1)
        printed = json.loads(out.getvalue())
        self.assertEqual(printed['status'], 'rejected')
        self.assertIn('N1', printed['problems'][0])

    def test_source_text_falls_back_to_collected_documents(self):
        db = sqlite3.connect(':memory:')
        db.executescript("""CREATE TABLE disclosures(id TEXT, url TEXT); CREATE TABLE disclosure_chunks(document_id TEXT, ordinal INT, content TEXT);
                            INSERT INTO disclosures VALUES('d','https://x.example/a'); INSERT INTO disclosure_chunks VALUES('d',1,'Part one.'),('d',2,'Part two.');""")
        self.assertEqual(import_memo.source_text({'url': 'https://x.example/a'}, '.', db), 'Part one.\n\nPart two.')
        self.assertIsNone(import_memo.source_text({'url': 'https://x.example/missing'}, '.', db))


if __name__ == '__main__':
    unittest.main()
