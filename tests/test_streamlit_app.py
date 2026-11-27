"""Headless render checks: every page of the Streamlit app runs without an exception."""
import importlib.util
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parents[1] / 'streamlit_app.py'


@unittest.skipUnless(importlib.util.find_spec('streamlit'), 'streamlit not installed (pip install -r requirements-web.txt)')
class StreamlitAppSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'EQUITY_RESEARCH_DATA_DIR': self.tmp.name})
        self.env.start()
        os.environ.pop('ANTHROPIC_API_KEY', None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def app(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP), default_timeout=120)
        at.run()
        self.assertEqual([e.message for e in at.exception], [])
        return at

    def test_every_page_renders(self):
        at = self.app()
        self.assertEqual(at.title[0].value, 'Research')
        self.assertEqual(at.button[0].label, 'Research these stocks') if at.button else None
        at.session_state['primary_view'] = 'Quality screen'  # the quality screen lives inside Primary screeners
        for page, expected in (('app_pages/primary_screeners.py', 'Quality universe'), ('app_pages/ask.py', None),
                               ('app_pages/results.py', None)):
            at.switch_page(page).run()
            self.assertEqual([e.message for e in at.exception], [], page)
            if expected:
                self.assertEqual(at.metric[0].label, expected)
        self.assertTrue((Path(self.tmp.name) / 'research.sqlite3').exists())

    def test_queued_screener_tickers_prefill_research_list(self):
        at = self.app()
        at.session_state['research_pasted'] = 'PESI'
        at.session_state['research_queue'] = ['CXZ.AX', 'PESI', 'TOU.TO']
        at.session_state['research_queue_source'] = 'Primary screener 1'
        at.run()
        self.assertEqual([e.message for e in at.exception], [])
        self.assertEqual(at.text_area(key='research_pasted').value, 'PESI\nCXZ.AX\nTOU.TO')
        self.assertIn('Primary screener 1', at.info[0].value)
        self.assertNotIn('research_queue', at.session_state)

    def test_screeners_show_one_table_per_screener(self):
        folder = Path(self.tmp.name) / 'screens'
        (folder / 'screener_results').mkdir(parents=True)
        (folder / 'screener_results' / '01_a.csv').write_text('ticker,pe_ratio\nAAA,9\nBBB,12\n')
        (folder / 'screeners.json').write_text(json.dumps([
            dict(id=1, slug='a', name='Screen A', script='a.py', criteria=['P/E < 15'], run='python3 a.py',
                 results='screener_results/01_a.csv', rows=2, as_of='2026-01-01', note=''),
            dict(id=2, slug='b', name='Screen B', script='b.py', criteria=['Net-net'], run='python3 b.py',
                 results='screener_results/02_b.csv', rows=0, as_of='2026-01-01', note='')]))
        runner = Path.home() / 'SynologyDrive' / 'Python_3' / 'DataScience' / 'run_screener.py'
        if runner.exists():
            (folder / 'run_screener.py').write_text(runner.read_text())
        with mock.patch.dict(os.environ, {'EQUITY_RESEARCH_SCREENERS_DIR': str(folder)}):
            at = self.app()
            at.switch_page('app_pages/screeners.py').run()
            self.assertEqual([e.message for e in at.exception], [])
            self.assertEqual(at.subheader[0].value, 'Screen A')  # first screener opens by default
            self.assertEqual(len(at.dataframe), 2)  # the clickable list, plus Screen A's results
            if runner.exists():
                self.assertEqual([x.label for x in at.button], ['Run', 'Tick names to send them to Agentic research'])  # no quick test without test_args
            at.session_state['screen_selected'] = 1
            at.run()
            self.assertEqual(at.subheader[0].value, 'Screen B')
            self.assertIn('No saved result yet', at.warning[0].value)

    def test_results_group_memos_by_date_and_open_one(self):
        from tests.test_memo_report import sample_memo
        memo = sample_memo()
        with sqlite3.connect(Path(self.tmp.name) / 'research.sqlite3') as db:
            db.execute('CREATE TABLE IF NOT EXISTS investment_memos (ticker TEXT PRIMARY KEY, result TEXT, created_at TEXT)')
            db.execute('INSERT INTO investment_memos VALUES(?,?,?)', ('ACME', json.dumps(memo), '2099-01-01T00:00:00'))
        at = self.app()
        at.switch_page('app_pages/results.py').run()
        self.assertEqual([e.message for e in at.exception], [])
        self.assertIn('2099-01-01', at.expander[0].label)
        self.assertIn('ACME', list(at.dataframe[0].value['ticker']))
        at.session_state['results_2099-01-01'] = {'selection': {'rows': [0], 'columns': [], 'cells': []}}
        at.run()
        self.assertEqual([e.message for e in at.exception], [])
        self.assertEqual([m.label for m in at.metric][:3], ['Price', 'Base value / share', 'Base vs price'])


if __name__ == '__main__':
    unittest.main()
