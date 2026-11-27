import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from equity_research import document_research as research
from equity_research import research_committee as committee


class CommitteeParallelTests(unittest.TestCase):
    def test_roles_run_concurrently_in_fixed_order(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = sqlite3.connect(Path(tmp.name) / 'r.sqlite3')
        active, peak, lock = [0], [0], threading.Lock()

        def fake(conn, ticker, kind, request, prompt, validator, max_output):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.2)
            with lock:
                active[0] -= 1
            return {'role': request['analyst_role'], 'verdict': 'retain', 'feedback': [], 'unresolved': []}

        with mock.patch.object(research, 'cached_output', side_effect=fake):
            start = time.time()
            out = committee.review(db, 'TEST', 'model', {'ticker': 'TEST'}, {'cases': {}}, set())
            elapsed = time.time() - start
        self.assertEqual([r['role'] for r in out['roles']], list(committee.ROLES))
        self.assertGreater(peak[0], 1)
        self.assertLess(elapsed, 0.2 * len(committee.ROLES) - 0.05)


if __name__ == '__main__':
    unittest.main()
