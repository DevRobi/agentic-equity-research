import unittest
from equity_research.filing_financials import annual_cashflow,OCF,PPE
from equity_research.quotes import lookup
from test_quotes import Stock

class FilingTests(unittest.TestCase):
    def data(self):
        common=dict(start='2025-01-01',end='2025-12-31',accn='0000000001-26-000001',filed='2026-03-01',form='10-K')
        return {'facts':{'us-gaap':{k:{'units':{'USD':[dict(common,val=v)]}} for k,v in [(OCF,100),(PPE,20),('PaymentsToDevelopSoftware',5)]}}}
    def test_components(self):
        r=annual_cashflow(self.data(),1)
        self.assertEqual(r['fcf'],75);self.assertEqual(r['capex'],25)
    def test_no_mixed_accessions(self):
        d=self.data();d['facts']['us-gaap'][PPE]['units']['USD'][0]['accn']='different'
        with self.assertRaises(ValueError):annual_cashflow(d,1)
    def test_tradeweb_cash_software_not_accrual_additions(self):
        d=self.data();facts=d['facts']['us-gaap']
        software=facts.pop('PaymentsToDevelopSoftware')
        facts['PaymentsForSoftware']=software
        import copy
        facts['CapitalizedComputerSoftwareAdditions']=copy.deepcopy(software)
        facts['CapitalizedComputerSoftwareAdditions']['units']['USD'][0]['val']=99
        self.assertEqual(annual_cashflow(d,1758730)['fcf'],75)
        self.assertEqual(annual_cashflow(d,1)['fcf'],80)
    def test_platforms_not_excluded_for_broker_clients(self):
        for symbol in ('MKTX','TW'):
            stock=Stock()
            stock.get_info=lambda:dict(quoteType='EQUITY',marketCap=100,currency='USD',financialCurrency='USD',industry='Capital Markets',longBusinessSummary='Trading platform for broker-dealers',regularMarketTime=1767225600)
            r=lookup(symbol,lambda s:stock,financial_loader=lambda s:annual_cashflow(self.data(),1))
            self.assertFalse(r['specialist']);self.assertEqual(r['fcf'],75)
    def test_no_quarter_as_year(self):
        d=self.data();d['facts']['us-gaap'][OCF]['units']['USD'][0]['start']='2025-10-01'
        with self.assertRaises(ValueError):annual_cashflow(d,1)
    def test_exchange_not_broker(self):
        stock=Stock();stock.get_info=lambda:dict(quoteType='EQUITY',marketCap=100,currency='USD',financialCurrency='USD',industry='Capital Markets',longBusinessSummary='Operates exchanges serving broker-dealers',regularMarketTime=1767225600)
        r=lookup('MIAX',lambda s:stock,financial_loader=lambda s:annual_cashflow(self.data(),1))
        self.assertFalse(r['specialist']);self.assertEqual(r['fcf'],75)
        self.assertEqual(r['financial_source'],'SEC XBRL annual filing')
    def test_broker_stays_excluded(self):
        r=lookup('IBKR',lambda s:Stock())
        self.assertTrue(r['specialist']);self.assertIsNone(r['fcf'])
