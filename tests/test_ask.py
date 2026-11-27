import json
import unittest
from unittest import mock

from equity_research import ask
from equity_research.llm import Completion

PASSAGES = [
    {'id': 'a', 'text': 'Gross profit margin was 38.9% compared to 41.0% in the prior year.',
     'metadata': {'title': '10-K 2025', 'url': 'https://sec.gov/x', 'published_at': '2026-02-27', 'relation': 'company'},
     'score': 0.9},
    {'id': 'b', 'text': 'Revenue grew to $300 million on higher volumes in Weighing Solutions.',
     'metadata': {'title': '10-Q Q3', 'url': 'https://sec.gov/y', 'published_at': '2026-11-01', 'relation': 'company'},
     'score': 0.5},
]


def fake_search(db, root, ticker, question, limit=8, include_related=False, embedder=None):
    return [dict(p) for p in PASSAGES]


class AskTests(unittest.TestCase):
    def test_answer_quotes_are_verified_against_passages(self):
        reply = {'answer': 'Margin fell to 38.9% [P1].', 'coverage': 'answered', 'citations': [
            {'passage': 'P1', 'quote': 'Gross profit margin was 38.9%  compared to 41.0%'},   # whitespace differs: still verified
            {'passage': 'P2', 'quote': 'Revenue grew to $900 million'},                    # not in the passage
            {'passage': 'P9', 'quote': 'A quote pointing at a passage that does not exist'}]}
        seen = {}

        def complete(request):
            seen.update(request)
            return Completion(json.dumps(reply), provider='test')

        with mock.patch.object(ask.retrieval, 'search', side_effect=fake_search):
            result = ask.ask(None, None, ['VPG'], 'What happened to gross margin?', complete=complete)
        self.assertEqual([c['verified'] for c in result['citations']], [True, False, False])
        self.assertEqual(result['coverage'], 'answered')
        self.assertEqual([p['label'] for p in result['passages']], ['P1', 'P2'])
        self.assertIn('[P1] VPG own document · 10-K 2025', seen['messages'][0]['content'])
        self.assertEqual(seen['json_schema'], ask.ANSWER_SCHEMA)

    def test_no_passages_answers_without_calling_the_model(self):
        complete = mock.Mock()
        with mock.patch.object(ask.retrieval, 'search', return_value=[]):
            result = ask.ask(None, None, ['VPG'], 'Anything?', complete=complete)
        complete.assert_not_called()
        self.assertEqual(result['coverage'], 'not_in_sources')

    def test_multiple_companies_are_searched_and_merged_by_score(self):
        with mock.patch.object(ask.retrieval, 'search', side_effect=fake_search) as search:
            passages = ask.retrieve(None, None, ['VPG', 'RBC'], 'margin', total=12)
        self.assertEqual(search.call_count, 2)
        self.assertEqual(len(passages), 4)
        self.assertEqual(passages[0]['label'], 'P1')
        self.assertGreaterEqual(passages[0]['score'], passages[-1]['score'])

    def test_requires_question_and_company(self):
        with self.assertRaises(ValueError):
            ask.ask(None, None, [], 'question')


if __name__ == '__main__':
    unittest.main()


class SourceLabelTests(unittest.TestCase):
    def test_peer_documents_are_never_labelled_as_the_company(self):
        label = ask.source_label({'ticker': 'VPG', 'relation': 'industry'})
        self.assertIn("not VPG's own filing", label)
        self.assertEqual(ask.source_label({'ticker': 'VPG', 'relation': 'company'}), 'VPG own document')

    def test_own_documents_only_by_default(self):
        with mock.patch.object(ask.retrieval, 'search', return_value=[]) as search:
            ask.retrieve(None, None, ['VPG'], 'q')
        self.assertFalse(search.call_args.kwargs['include_related'])
