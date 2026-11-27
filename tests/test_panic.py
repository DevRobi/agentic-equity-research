import tempfile
import unittest
from datetime import date
from equity_research import panic, app

class PanicTests(unittest.TestCase):
    def row(self,**changes):
        data=dict(issuer_id='A',name='Quality A',ticker='A',market_cap='99',fcf='10',currency='USD',fy_end='2025-12-31',price_date='2026-10-20')
        data.update(changes);return panic.normalize(data,1e6)
    def test_strict_threshold(self):
        self.assertEqual(panic.evaluate(self.row(),date(2026,10,20))['status'],'Below 10×')
        self.assertEqual(panic.evaluate(self.row(market_cap='100'),date(2026,10,20))['status'],'At or above 10×')
    def test_invalid_denominators_and_missing_data(self):
        for fcf in ('0','-1',''):
            self.assertEqual(panic.evaluate(self.row(fcf=fcf))['status'],'Needs data' if fcf=='' else 'Nonpositive FCF')
        self.assertEqual(panic.evaluate(self.row(currency=''))['status'],'Needs data')
        with self.assertRaises(ValueError):self.row(fcf='inf')
    def test_scale_and_dates(self):
        result=panic.evaluate(self.row(),date(2026,11,20))
        self.assertEqual(result['threshold_market_cap'],100e6)
        self.assertAlmostEqual(result['multiple'],9.9)
        self.assertIn('older than 7 days',result['notes'])
        self.assertEqual(panic.evaluate(self.row(),date(2025,1,1))['status'],'Needs data')
    def test_transactional_import_and_update(self):
        with tempfile.TemporaryDirectory() as root:
            db=app.connect(root);panic.initialize(db)
            panic.save(db,[self.row()]);panic.save(db,[self.row(market_cap='98')])
            self.assertEqual(len(panic.load(db)),1)
            with self.assertRaises(ValueError):panic.save(db,[self.row(issuer_id='B'),self.row(price_date='2024-01-01')])
            self.assertEqual(len(panic.load(db)),1)
            db.close()
    def test_ev_multiple_optional_scaled_and_negative(self):
        r=self.row(enterprise_value='120')
        self.assertEqual(r['enterprise_value'],120e6)
        self.assertEqual(panic.evaluate(r)['ev_fcf'],12)
        self.assertEqual(panic.evaluate(self.row(enterprise_value='-20'))['ev_fcf'],-2)
        self.assertIsNone(panic.evaluate(self.row())['ev_fcf'])
        self.assertIsNone(panic.evaluate(self.row(fcf='0',enterprise_value='120'))['ev_fcf'])
    def test_negative_fcf_is_displayed_but_not_screened(self):
        r=panic.evaluate(self.row(fcf='-10',enterprise_value='120'))
        self.assertAlmostEqual(r['multiple'],-9.9)
        self.assertEqual(r['ev_fcf'],-12)
        self.assertEqual(r['status'],'Nonpositive FCF')
        self.assertEqual(panic.ratio_label(r,'multiple'),'-9.90×')
        self.assertEqual(panic.ratio_label({'specialist':True},'multiple'),'N/A — financial business')
        self.assertEqual(panic.ratio_label({'fcf':0},'multiple'),'Undefined — zero FCF')
    def test_either_multiple_qualifies(self):
        self.assertEqual(panic.evaluate(self.row(market_cap='150',enterprise_value='90'))['status'],'Below 10×')
        self.assertEqual(panic.evaluate(self.row(market_cap='100',enterprise_value='100'))['status'],'At or above 10×')
        self.assertEqual(panic.evaluate(self.row(market_cap='150',enterprise_value='-20',fcf='-10'))['status'],'Nonpositive FCF')
    def test_lists_and_removal_are_isolated(self):
        with tempfile.TemporaryDirectory() as root:
            db=app.connect(root);panic.initialize(db)
            panic.save(db,[self.row()])
            panic.save(db,[self.row(market_cap='200')],'capital_iq')
            self.assertEqual(panic.load(db)[0]['market_cap'],99e6)
            self.assertEqual(panic.load(db,'capital_iq')[0]['market_cap'],200e6)
            panic.remove_manual(db,'A')
            self.assertEqual(panic.load(db),[])
            self.assertEqual(len(panic.load(db,'capital_iq')),1)
            db.close()
