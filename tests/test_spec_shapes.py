import unittest
from unittest import mock

from equity_research import autonomous_valuation as av
from equity_research import document_research as research


class SpecShapeTests(unittest.TestCase):
    def spec(self, cases):
        return {'cases': cases, 'assumptions': [{}] * 8}

    def test_missing_scenario_is_a_clear_repairable_error(self):
        with self.assertRaisesRegex(ValueError, 'complete objects for: Bear'):
            av.validate_spec(self.spec({'Bear': None, 'Base': {}, 'Bull': {}}), {}, [], [])

    def test_null_placeholder_case_is_ignored(self):
        # Passes the shape check and fails later, on the first real case field: not on the placeholder.
        with self.assertRaisesRegex(ValueError, 'money_unit'):
            av.validate_spec(self.spec({'Bear': {}, 'Base': {}, 'Bull': {}, 'failure_case_placeholder': None}), {}, [], [])


class RepairOnCrashTests(unittest.TestCase):
    def test_attribute_error_in_validator_triggers_a_repair(self):
        replies = [{'x': None}, {'x': {'ok': True}}]
        calls = []

        def fake_call(db, issuer, payload, ids, validator):
            calls.append(1)
            return replies[len(calls) - 1]

        with mock.patch.object(research.app, 'call_model', side_effect=fake_call), \
             mock.patch.object(research, 'research_model', return_value='claude-haiku-5-5'):
            result = research.call_json(None, 'T', 'p', 'c', validator=lambda v: v if v['x'].get('ok') else None)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result, {'x': {'ok': True}})


if __name__ == '__main__':
    unittest.main()
