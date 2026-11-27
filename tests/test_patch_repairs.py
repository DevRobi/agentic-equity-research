import json
import unittest
from unittest import mock

from equity_research import document_research as research


class PatchMergeTests(unittest.TestCase):
    PREV = {'answers': [{'q': 'A', 'answer': 'x', 'citations': [1]}, {'q': 'B', 'answer': 'y', 'citations': []}],
            'meta': {'k': 1, 'j': 2}}

    def test_index_keyed_patch_changes_only_that_item(self):
        out = research.preserve_missing_fields(self.PREV, {'answers': {'1': {'citations': [9]}}})
        self.assertEqual(out['answers'][0], self.PREV['answers'][0])
        self.assertEqual(out['answers'][1], {'q': 'B', 'answer': 'y', 'citations': [9]})
        self.assertEqual(out['meta'], self.PREV['meta'])

    def test_full_array_and_explicit_null_still_replace(self):
        self.assertEqual(research.preserve_missing_fields(self.PREV, {'answers': [{'q': 'A'}]})['answers'], [{'q': 'A'}])
        self.assertIsNone(research.preserve_missing_fields(self.PREV, {'meta': {'j': None}})['meta']['j'])


class CallJsonPatchTests(unittest.TestCase):
    def test_repair_asks_for_a_patch_and_merges_it(self):
        replies = [
            {'answers': [{'q': 'A', 'ok': True}, {'q': 'B', 'ok': False}], 'summary': 'long text kept'},
            {'answers': {'1': {'ok': True}}},          # the model returns only the fix
        ]
        seen = []

        def fake_call(db, issuer, payload, ids, validator):
            seen.append(json.loads(json.dumps(payload['messages'])))
            return replies[len(seen) - 1]

        def validator(value):
            if not all(a['ok'] for a in value['answers']):
                raise ValueError('answer 2 is not ok')
            return value

        with mock.patch.object(research.app, 'call_model', side_effect=fake_call), \
             mock.patch.object(research, 'research_model', return_value='claude-haiku-5-5'):
            result = research.call_json(None, 'TEST', 'prompt', 'content', validator=validator)
        self.assertEqual(result['summary'], 'long text kept')
        self.assertTrue(all(a['ok'] for a in result['answers']))
        self.assertIn('Return ONLY the JSON fields', seen[1][-1]['content'])


if __name__ == '__main__':
    unittest.main()
