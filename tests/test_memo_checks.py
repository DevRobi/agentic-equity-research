import unittest
from equity_research import memo_checks


class MemoChecksTests(unittest.TestCase):
    def snapshot(self):
        return dict(operating_dcf={'cases':{}},cash=135,debt=70,equity_bridge=-65,
            dcf=[dict(case='Bull',forecast=[{'present_value':20}],enterprise_value=100,
                      terminal_value=150,terminal_share=.8,value_per_share=10)])

    def memo(self,body):return dict(sections=[dict(body=body)])

    def test_facts_distinguish_discounted_terminal_value_and_net_cash_sign(self):
        snapshot=self.snapshot();snapshot['operating_dcf']['cases']['Bull']={}
        facts=memo_checks.facts(snapshot)
        self.assertEqual(facts['reported_net_claims'],-65)
        self.assertEqual(facts['cash_less_debt'],65)
        self.assertEqual(facts['cases'][0]['discounted_terminal_value'],80)
        self.assertEqual(facts['cases'][0]['terminal_share_percent'],80)
        self.assertFalse(facts['cases'][0]['terminal_share_exceeds_100_percent'])

    def test_contradictory_bridge_and_terminal_explanations_are_rejected(self):
        snapshot=self.snapshot();snapshot['operating_dcf']['cases']['Bull']={}
        with self.assertRaisesRegex(ValueError,'Cash less debt is positive'):
            memo_checks.validate(self.memo('The bridge is cash less debt, or negative $65 million.'),snapshot)
        with self.assertRaisesRegex(ValueError,'cannot exceed'):
            memo_checks.validate(self.memo('Bull terminal value has a share of 80% of EV. This ratio exceeds 100% because early cash flows are negative.'),snapshot)
        memo_checks.validate(self.memo('Debt minus cash is negative $65 million. Discounted terminal value is 80% of EV.'),snapshot)
        memo_checks.validate(self.memo('Discounted terminal value divided by EV is 80%, not more than 100%.'),snapshot)
        snapshot['cash']=20;snapshot['debt']=85
        memo_checks.validate(self.memo('Cash less debt is negative $65 million.'),snapshot)


if __name__=='__main__':unittest.main()
