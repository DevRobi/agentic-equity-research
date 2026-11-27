import unittest

from equity_research import research_memory as rm


def answer(q):
    return {'question': q, 'status': 'unresolved', 'answer': 'Not established by the supplied sources.',
            'note_ids': [], 'citations': []}


class DiligenceAnswerTests(unittest.TestCase):
    QS = ['What changed?', 'What is the debt?']

    def test_unrequested_extra_answers_are_dropped(self):
        value = {'answers': [answer(q) for q in self.QS] + [answer('An invented question?')] * 3}
        rm.validate_answers(value, self.QS, [], set())
        self.assertEqual([a['question'] for a in value['answers']], self.QS)
        self.assertEqual(value['extra_answers_dropped'], 3)

    def test_missing_or_reordered_answers_still_fail(self):
        for answers in ([answer(self.QS[0])], [answer(q) for q in reversed(self.QS)]):
            with self.assertRaisesRegex(ValueError, 'supplied order'):
                rm.validate_answers({'answers': answers}, self.QS, [], set())

    def test_prompt_states_one_answer_per_question(self):
        self.assertIn('exactly one answer per supplied question', rm.ANSWER)


if __name__ == '__main__':
    unittest.main()
