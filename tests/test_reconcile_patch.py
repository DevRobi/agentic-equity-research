import tempfile
import unittest
from unittest import mock

from equity_research import document_research as research
from equity_research import research_committee as committee


class ReconcilePatchTests(unittest.TestCase):
    def test_patch_is_merged_and_untouched_parts_carry_forward(self):
        spec = {'cases': {'Base': {'discount_rate': 0.10, 'terminal_growth': 0.02}, 'Bear': {'discount_rate': 0.12}},
                'assumptions': [{'parameter': 'growth'}] * 8,
                'failure_case': {'discount_rate': 0.12}, 'failure_assumptions': [{'parameter': 'x'}] * 8}
        patch = {'cases': {'Base': {'discount_rate': 0.11}},
                 'reconciliation': [{'issue': 'WACC too low', 'resolution': 'raised to 11%', 'status': 'changed'}]}
        roles = {'roles': [{'verdict': 'revise', 'feedback': [], 'unresolved': []}], 'feedback': [], 'unresolved': []}

        def fake_cached(db, ticker, kind, request, prompt, validator, max_output):
            self.assertIn('JSON PATCH', prompt)
            return validator(patch)

        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(committee, 'review', return_value=roles), \
             mock.patch.object(research, 'cached_output', side_effect=fake_cached):
            revised, _ = committee.reconcile_model(None, root, 'TEST', {}, spec, lambda v: v, set())
        self.assertEqual(revised['cases']['Base'], {'discount_rate': 0.11, 'terminal_growth': 0.02})
        self.assertEqual(revised['cases']['Bear'], {'discount_rate': 0.12})
        self.assertEqual(len(revised['failure_assumptions']), 8)
        self.assertEqual(revised['reconciliation'][0]['status'], 'changed')


if __name__ == '__main__':
    unittest.main()


class ReconcileFailSafeTests(unittest.TestCase):
    def test_no_patch_reply_keeps_model_and_marks_challenges_unresolved(self):
        spec = {'cases': {'Base': {'discount_rate': 0.10}}}
        roles = {'roles': [{'verdict': 'revise', 'feedback': [], 'unresolved': []}],
                 'feedback': ['Discount rate looks low for a tobacco company', 'Dilution from the ATM is ignored'],
                 'unresolved': []}
        reply = {'status': 'no_patch', 'reason': 'Cannot verify numbers without recomputing.'}

        def fake_cached(db, ticker, kind, request, prompt, validator, max_output):
            return validator(reply)

        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(committee, 'review', return_value=roles), \
             mock.patch.object(research, 'cached_output', side_effect=fake_cached):
            revised, _ = committee.reconcile_model(None, root, 'TEST', {}, spec, lambda v: v, set())
        self.assertEqual(revised['cases'], spec['cases'])
        self.assertNotIn('status', revised)
        self.assertEqual([i['status'] for i in revised['reconciliation']], ['unresolved', 'unresolved'])
        self.assertIn('proposed no changes', revised['reconciliation_note'])
