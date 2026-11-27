import json
import unittest
from equity_research.model_json import parse

class ModelJSONTests(unittest.TestCase):
 def test_redundant_brace_in_gaps(self):
  value,edits=parse('{"claims":[],"gaps":["Margin (2.4)% versus (8.7)%."}]}')
  self.assertEqual(value,{'claims':[],'gaps':['Margin (2.4)% versus (8.7)%.']});self.assertTrue(edits)
 def test_missing_and_trailing_commas_preserve_values(self):
  value,edits=parse('{"amount":-12.50 "quote":"$1,000 \\"exact\\"", "ids":["P1" "P2",],}')
  self.assertEqual(value,{'amount':-12.5,'quote':'$1,000 "exact"','ids':['P1','P2']})
  self.assertEqual(len(edits),4)
 def test_unclosed_strings_and_truncation_not_guessed(self):
  for text in ('{"x":"unfinished','{"x":12','{"x":[1,2','{"x":NaN garbage}'):
   with self.assertRaises((json.JSONDecodeError,ValueError)):parse(text)
 def test_delimiters_inside_strings_unchanged(self):
  text='{"quote":"[},] $50,000, (3.0)%"}'
  value,edits=parse(text);self.assertEqual(value['quote'],'[},] $50,000, (3.0)%');self.assertEqual(edits,[])
 def test_code_fence_without_commentary(self):
  self.assertEqual(parse('```json\n{"x":1}\n```')[0],{'x':1})
  with self.assertRaises(json.JSONDecodeError):parse('Here is JSON: {"x":1}')


class TrailingDataTests(__import__('unittest').TestCase):
    def test_complete_value_followed_by_text_is_kept(self):
        value, edits = parse('{"cases": {"Base": 1}}\nAssumptions are illustrative.')
        self.assertEqual(value, {'cases': {'Base': 1}})
        self.assertTrue(any('trailing' in e for e in edits))

    def test_incomplete_json_is_still_rejected(self):
        import json
        with self.assertRaises(json.JSONDecodeError):
            parse('{"cases": {"Base": ')
