import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from equity_research import document_research as research


class ParallelReadingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / 'originals').mkdir()
        (root / 'originals' / 'h1').write_bytes(b'plain text filing')
        self.root = root
        self.db = sqlite3.connect(root / 'research.sqlite3')
        self.db.row_factory = sqlite3.Row
        self.db.execute('CREATE TABLE document_notes(document_id,version,status,result,error,updated_at)')
        self.db.execute('CREATE TABLE document_note_parts(document_id,version,part,result,updated_at)')
        self.db.commit()
        self.doc = dict(id='D1', raw_hash='h1', title='10-K', url='u', published_at='2026-01-01', relation='company', scope='full_text')

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_parts_are_read_concurrently_and_kept_in_order(self):
        active, peak, lock = [0], [0], threading.Lock()

        def fake_call(conn, ticker, prompt, content, max_output, validator, as_of=None):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.2)
            with lock:
                active[0] -= 1
            part = json.loads(content)['part']
            return dict(summary=f'part {part}', observations=[], questions=[], limitations=[])

        with patch.object(research, 'text_parts', return_value=['a', 'b', 'c', 'd']), \
             patch.object(research, 'call_json', side_effect=fake_call), \
             patch.object(research, 'update'):
            start = time.time()
            result = research.read_document(self.db, self.root, 'TEST', self.doc, None)
            elapsed = time.time() - start
        self.assertGreater(peak[0], 1)               # really ran in parallel
        self.assertLess(elapsed, 0.6)                # 4 x 0.2s sequential would be 0.8s
        self.assertEqual(result['summary'], 'part 1 part 2 part 3 part 4')
        saved = self.db.execute('SELECT COUNT(*) FROM document_note_parts').fetchone()[0]
        self.assertEqual(saved, 4)                   # every part cached for resume

    def test_in_memory_database_falls_back_to_sequential(self):
        self.assertIsNone(research.database_path(sqlite3.connect(':memory:')))


if __name__ == '__main__':
    unittest.main()
