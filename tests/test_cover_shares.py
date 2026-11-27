import sqlite3
import unittest
from unittest import mock

from equity_research import autonomous_valuation as av


def db_with(texts):
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE disclosure_chunks(id, document_id, ordinal, locator, content)')
    for doc_id, text in texts.items():
        db.execute('INSERT INTO disclosure_chunks VALUES(?,?,?,?,?)', (doc_id + '-0', doc_id, 0, '', text))
    return db


def doc(doc_id, title, published):
    return {'id': doc_id, 'title': title, 'url': f'https://sec.gov/{doc_id}', 'published_at': published, 'relation': 'company'}


class CoverShareTests(unittest.TestCase):
    def run_on(self, docs, texts, as_of='2026-11-24'):
        with mock.patch.object(av.research, 'documents', return_value=docs):
            return av.cover_share_note(db_with(texts), 'TEST', as_of)

    def test_shares_outstanding_of_the_registrant_phrasing(self):
        note = self.run_on([doc('q', 'TEST 10-Q filed 2026-11-09', '2026-11-09')],
                           {'q': 'Header\nAt November 2, 2026, there were\xa019,881,761 shares outstanding of the registrant’s voting common stock, par value $0.01 per share.\nTable'})
        obs = note['observations'][0]
        self.assertTrue(obs['statement'].startswith('19,881,761 shares outstanding as of November 2, 2026'))
        self.assertIn('19,881,761 shares outstanding', obs['support'].replace('\xa0', ' '))
        self.assertEqual(note['url'], 'https://sec.gov/q')

    def test_shares_of_common_stock_outstanding_phrasing_and_latest_filing_wins(self):
        texts = {'k': 'As of February 20, 2026, the registrant had 18,500,000 shares of common stock outstanding.',
                 'q': 'As of October 31, 2026, 18,900,123 shares of Class A common stock were outstanding.'}
        note = self.run_on([doc('k', 'TEST 10-K filed 2026-03-01', '2026-03-01'), doc('q', 'TEST 10-Q filed 2026-11-05', '2026-11-05')], texts)
        self.assertIn('18,900,123', note['observations'][0]['statement'])

    def test_filings_after_cutoff_or_without_a_count_are_ignored(self):
        texts = {'late': 'As of December 1, 2026, 20,000,000 shares of common stock were outstanding.',
                 'none': 'This 8-K reports an event.'}
        docs = [doc('late', 'TEST 10-Q filed 2026-12-05', '2026-12-05'), doc('none', 'TEST 8-K filed 2026-11-01', '2026-11-01')]
        self.assertIsNone(self.run_on(docs, texts))


if __name__ == '__main__':
    unittest.main()
