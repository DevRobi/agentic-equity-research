import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from equity_research import app, disclosures, document_research, historical_test, improvement


class HistoricalTestValidation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'source.txt').write_text('Company report, released January 2, 2025.', encoding='utf-8')
        digest = hashlib.sha256((self.root / 'source.txt').read_bytes()).hexdigest()
        self.url = 'https://example.org/filing'
        self.doc = {'file': 'source.txt', 'title': 'Report', 'published_at': '2025-01-02',
                    'url': self.url, 'sha256': digest}
        self.payload = {'ticker': 'TEST', 'as_of': '2025-01-03', 'documents': [self.doc],
                        'market': {'price': 10, 'price_date': '2025-01-03', 'price_source_url': 'https://example.org/quote',
                                   'currency': 'USD', 'financial_currency': 'USD',
                                   'shares_outstanding': 100, 'shares_date': '2025-01-02', 'shares_source_url': self.url,
                                   'balance_date': '2025-01-02', 'balance_filed_at': '2025-01-02',
                                   'balance_source_url': self.url, 'debt': 20, 'cash': 5,
                                   'historical': [{'period_end': '2024-12-31', 'filed_at': '2025-01-02',
                                                   'source_url': self.url, 'revenue': 200, 'operating_income': 20,
                                                   'ebitda': 30, 'fcf_after_capex': 15}],
                                   'dcf_assumptions': {name: {'starting_revenue': 200, 'starting_ebit_margin': .1,
                                                              'depreciation_ratio': .05, 'tax_rate': .25,
                                                              'revenue_growth': .03, 'target_ebit_margin': .12,
                                                              'capex_ratio': .04, 'wc_cash_ratio': 0,
                                                              'discount_rate': .1, 'terminal_growth': .02}
                                                       for name in ('Bear', 'Base', 'Bull')}}}

    def prepare(self):
        path = self.root / 'manifest.json'
        path.write_text(json.dumps(self.payload), encoding='utf-8')
        return historical_test.prepare(path)

    def test_new_packet_is_available_without_editing_ui(self):
        self.prepare()
        self.assertEqual(historical_test.available_packets(self.root),
                         {'TEST · 2025-01-03': self.root / 'manifest.json'})

    def test_saved_replay_finds_newest_completed_matching_cli_run(self):
        audit = {'ticker': 'TEST', 'as_of': '2025-01-03', 'manifest_sha256': 'a' * 64}
        name = 'TEST_2025-01-03_' + 'a' * 10
        canonical = self.root / 'runs' / name
        self.assertEqual(historical_test.saved_run_root(self.root, audit), canonical)
        canonical.mkdir(parents=True)
        older = canonical / 'status.json'
        older.write_text(json.dumps(dict(audit, job_status='complete')))
        cli = self.root / 'requested-date' / name
        cli.mkdir(parents=True)
        newer = cli / 'status.json'
        newer.write_text(json.dumps(dict(audit, job_status='complete')))
        import os
        os.utime(older, ns=(100, 100))
        os.utime(newer, ns=(200, 200))
        self.assertEqual(historical_test.saved_run_root(self.root, audit), cli)
        # A later incomplete or mismatched run must not hide a valid memo.
        newer.write_text(json.dumps(dict(audit, job_status='running')))
        self.assertEqual(historical_test.saved_run_root(self.root, audit), canonical)
        newer.write_text(json.dumps(dict(audit, manifest_sha256='b' * 64, job_status='complete')))
        self.assertEqual(historical_test.saved_run_root(self.root, audit), canonical)

    def test_dated_packet_valued_without_current_market_lookup(self):
        _, _, market, audit = self.prepare()
        self.assertEqual(market['market_cap'], 1000)
        self.assertEqual(market['enterprise_value'], 1015)
        self.assertTrue(audit['valuation_ready'])
        self.assertTrue(all(case['status'] == 'illustrative' for case in market['dcf']))

    def test_future_document_rejected(self):
        self.doc['published_at'] = '2025-01-04'
        with self.assertRaisesRegex(ValueError, 'after the historical cutoff'):
            self.prepare()

    def test_undated_document_rejected(self):
        self.doc.pop('published_at')
        with self.assertRaisesRegex(ValueError, 'verified YYYY-MM-DD'):
            self.prepare()

    def test_future_financial_filing_rejected(self):
        self.payload['market']['historical'][0]['filed_at'] = '2025-01-04'
        with self.assertRaisesRegex(ValueError, 'after the historical cutoff'):
            self.prepare()

    def test_future_market_price_rejected(self):
        self.payload['market']['price_date'] = '2025-01-04'
        with self.assertRaisesRegex(ValueError, 'after the historical cutoff'):
            self.prepare()

    def test_modified_source_rejected(self):
        (self.root / 'source.txt').write_text('Later revision', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.prepare()

    def test_untraceable_financial_row_rejected(self):
        self.payload['market']['historical'][0]['source_url'] = 'https://example.org/another'
        with self.assertRaisesRegex(ValueError, 'frozen source document'):
            self.prepare()

    def test_historical_job_uses_frozen_market_without_live_vendor(self):
        _, _, market, _ = self.prepare()
        db = app.connect(self.root / 'run')
        try:
            jid = document_research.enqueue_historical(db, 'TEST', '2025-01-03', market, 'manifest')
            with patch('equity_research.valuation.fetch_snapshot', side_effect=AssertionError('live vendor called')):
                frozen = document_research.market_snapshot(db, 'TEST', as_of='2025-01-03', historical_job_id=jid)
            self.assertEqual(frozen['price_date'], '2025-01-03')
            self.assertEqual(frozen['market_cap'], 1000)
            self.assertEqual(db.execute('SELECT stage FROM document_research_jobs WHERE id=?', (jid,)).fetchone()[0], 1)
        finally:
            db.close()

    def test_document_reader_excludes_future_and_undated_rows(self):
        root = self.root / 'isolated'
        db = app.connect(root)
        try:
            document_research.initialize(db)
            for title, day in (('Before', '2025-01-02'), ('After', '2025-01-04'), ('Undated', None)):
                disclosures.ingest(db, root, issuer_id=improvement.issuer('TEST'), title=title,
                                   url='https://example.org/' + title, published_at=day,
                                   raw=(title + ' material disclosure').encode(), allow_ai=True)
            found = document_research.documents(db, 'TEST', as_of='2025-01-03')
            self.assertEqual([doc['title'] for doc in found], ['Before'])
        finally:
            db.close()
