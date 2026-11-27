import tempfile
import unittest
from equity_research import app,panic,quotes

class Column(dict):pass
class Annual:
    empty=False
    columns=['2024-12-31','2025-12-31']
    def __getitem__(self,key):return Column(OperatingCashFlow=20,CapitalExpenditure=-5)
class Stock:
    def get_info(self):return dict(quoteType='EQUITY',marketCap=140,currency='USD',financialCurrency='USD',regularMarketTime=1767225600,longName='Test')
    def get_cashflow(self,freq):
        assert freq=='yearly'
        return Annual()
class QuotesTests(unittest.TestCase):
    def test_annual_fcf_and_latest_period(self):
        row=quotes.lookup(' abc ',lambda s:Stock())
        self.assertEqual(row['fcf'],15)
        self.assertEqual(row['fy_end'],'2025-12-31')
        self.assertEqual(row['ticker'],'ABC')
    def test_currency_conversion(self):
        from unittest.mock import patch
        stock=Stock();stock.get_info=lambda:dict(quoteType='EQUITY',marketCap=100,currency='USD',financialCurrency='JPY')
        with patch('equity_research.quotes.exchange_rate',return_value=(150,'2026-10-20','USDJPY=X')):
            row=quotes.lookup('ABC',lambda s:stock)
        self.assertEqual(row['market_cap'],15000)
        self.assertEqual(row['currency'],'JPY')
        self.assertEqual(row['fcf'],15)
    def test_missing_fx_does_not_produce_multiple(self):
        from unittest.mock import patch
        stock=Stock();stock.get_info=lambda:dict(quoteType='EQUITY',marketCap=100,currency='USD',financialCurrency='JPY')
        with patch('equity_research.quotes.exchange_rate',side_effect=ValueError('No FX')):
            row=quotes.lookup('ABC',lambda s:stock)
        self.assertIsNone(row['fcf'])
        self.assertIsNone(panic.evaluate(row)['multiple'])
    def test_bank_saved_without_false_fcf(self):
        stock=Stock();stock.get_info=lambda:dict(quoteType='EQUITY',marketCap=100,currency='USD',financialCurrency='USD',industry='Banks - Diversified')
        row=quotes.lookup('BAC',lambda s:stock)
        self.assertEqual(panic.evaluate(row)['status'],'Not applicable')
        self.assertIsNone(row['fcf'])
    def test_refresh_continues_after_failure(self):
        with tempfile.TemporaryDirectory() as root:
            db=app.connect(root);panic.initialize(db)
            panic.save(db,[dict(issuer_id='A',name='A',ticker='AAA'),dict(issuer_id='B',name='B',ticker='BBB')])
            def factory(symbol):
                if symbol=='AAA':raise ValueError('Offline')
                return Stock()
            results=quotes.refresh_all(db,factory)
            self.assertEqual([r['status'] for r in results],['failed','updated'])
            rows=panic.load(db)
            self.assertIsNone(rows[0]['fcf']);self.assertEqual(rows[1]['fcf'],15)
            db.close()
    def test_reuses_imported_id(self):
        with tempfile.TemporaryDirectory() as root:
            db=app.connect(root);panic.initialize(db)
            panic.save(db,[dict(issuer_id='CIQ:123',name='Test',ticker='ABC')])
            row=quotes.add_or_update(db,'ABC',lambda s:Stock())
            self.assertEqual(row['issuer_id'],'CIQ:123')
            self.assertEqual(len(panic.load(db)),1)
            self.assertEqual(panic.load(db)[0]['data_source'],'Yahoo Finance')
            db.close()
    def test_ev_currency_conversion(self):
        from unittest.mock import patch
        stock=Stock();stock.get_info=lambda:dict(quoteType='EQUITY',marketCap=100,enterpriseValue=-999,totalCash=1000,totalDebt=4000,currency='USD',financialCurrency='JPY')
        with patch('equity_research.quotes.exchange_rate',side_effect=lambda a,b,f:(1 if a==b else 150,'2026-10-20','USDJPY=X')):
            row=quotes.lookup('ABC',lambda s:stock)
        self.assertEqual(row['enterprise_value'],18000)
        self.assertEqual(row['native_enterprise_value'],-999)
