import csv
import json
import os
from pathlib import Path
import tempfile
import unittest
from datetime import date
from unittest.mock import patch
from equity_research.app import (connect, load_csv, latest, screen, parse_feed, poll,
    save_evidence, analyze, validate_analysis, report, COMPANY_REQUIRED, FIN_REQUIRED)

class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.db=connect(self.root)
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def write(self,name,rows):
        path=self.root/name
        with path.open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        return path
    def company(self,**changes):
        return dict(issuer_id='DEMO1',name='Fictional Test Manufacturing',ticker='TEST',exchange='TEST',country='US',industry='Industrials',snapshot_date='2026-10-19',price_currency='USD',financial_currency='USD',price='70',high_52w='100',price_basis='split_adjusted',**changes)
    def financials(self):
        return [dict(issuer_id='DEMO1',period_end=f'{year}-12-31',period_type='FY',currency='USD',unit_scale='1000000',revenue=str(rev),operating_income=str(op),operating_cash_flow='20',capex='5') for year,rev,op in [(2023,100,10),(2024,110,11),(2025,120,18)]]
    def seed(self):
        load_csv(self.db,self.root,'companies',self.write('companies.csv',[self.company()]))
        load_csv(self.db,self.root,'financials',self.write('financials.csv',self.financials()))
    def evidence(self,content='Customer qualification is complete.',allow=True):
        item={'title':'Fictional test disclosure','url':'https://example.com/disclosure','published_at':'2026-10-19','content':content}
        with self.db:save_evidence(self.db,self.root,item,{'id':'manual','issuer_id':'DEMO1','llm_allowed':allow,'content_scope':'excerpt'},content.encode())
        return dict(self.db.execute('SELECT * FROM evidence').fetchone())
    def test_import_screen_and_idempotence(self):
        self.seed()
        row=screen(self.db,date(2026,10,19))[0]
        self.assertEqual(row['lane_a'],'panic_review')
        self.assertEqual(row['lane_b'],'improvement_review')
        self.assertIn('quality_financial_proxy',row['triggers'])
        self.assertAlmostEqual(row['metrics']['margin_change_pp'],5)
        self.assertEqual(latest(self.db,'financials')[-1]['revenue'],120000000)
        result=load_csv(self.db,self.root,'companies',self.root/'companies.csv')
        self.assertEqual(result['status'],'already_imported')
    def test_reject_negative_capex_atomically(self):
        rows=self.financials();rows[-1]['capex']='-5'
        with self.assertRaisesRegex(ValueError,'capex'):
            load_csv(self.db,self.root,'financials',self.write('bad.csv',rows))
        self.assertEqual(self.db.execute('SELECT count(*) FROM records').fetchone()[0],0)
    def test_currency_and_missing_period_do_not_create_improvement(self):
        self.seed()
        rows=self.financials();rows[-1]['currency']='EUR'
        load_csv(self.db,self.root,'financials',self.write('restated.csv',rows))
        result=screen(self.db,date(2026,10,19))[0]
        self.assertNotIn('observed_improvement_trigger',result['triggers'])
        self.assertTrue(any('currencies' in s for s in result['gaps']))
    def test_missing_value_not_zero(self):
        self.seed();rows=self.financials();rows[-1]['operating_income']=''
        load_csv(self.db,self.root,'financials',self.write('missing.csv',rows))
        self.assertNotIn('quality_financial_proxy',screen(self.db,date(2026,10,19))[0]['triggers'])
    def test_older_snapshot_does_not_replace_new(self):
        self.seed();row=self.company();row['snapshot_date']='2026-09-01';row['price']='10'
        load_csv(self.db,self.root,'companies',self.write('old.csv',[row]))
        self.assertEqual(latest(self.db,'companies')[0]['price'],70)
    def test_specialist_sector(self):
        row=self.company(specialist_sector='yes')
        load_csv(self.db,self.root,'companies',self.write('special.csv',[row]))
        self.assertEqual(screen(self.db,date(2026,10,19))[0]['lane_a'],'specialist_template_required')
    def test_mapping_and_bad_units(self):
        row=self.company();row['Company ID']=row.pop('issuer_id')
        load_csv(self.db,self.root,'companies',self.write('map.csv',[row]),{'issuer_id':'Company ID'})
        self.assertEqual(latest(self.db,'companies')[0]['issuer_id'],'DEMO1')
        rows=self.financials();rows[0]['unit_scale']='millions'
        with self.assertRaises(ValueError):load_csv(self.db,self.root,'financials',self.write('badunits.csv',rows))
    def test_feed_and_duplicate_poll(self):
        raw=b'<rss><channel><item><title>Capacity</title><link>https://example.com/1</link><pubDate>Mon, 19 Oct 2026 12:00:00 GMT</pubDate><description>More output</description></item></channel></rss>'
        self.assertEqual(parse_feed(raw)[0]['content'],'More output')
        registry=self.root/'sources.json';registry.write_text(json.dumps({'sources':[{'id':'test','issuer_id':'DEMO1','kind':'rss','url':'https://example.com/feed','enabled':True}]}))
        self.assertEqual(poll(self.db,self.root,registry,'Test',lambda *args:raw)[0]['added'],1)
        self.assertEqual(poll(self.db,self.root,registry,'Test',lambda *args:raw)[0]['added'],0)
        bad=poll(self.db,self.root,registry,'Test',lambda *args:b'not xml')
        self.assertIn('error',bad[0])
        self.assertEqual(self.db.execute('SELECT status FROM source_health').fetchone()[0],'error')
    def test_atom_and_entity_rejection(self):
        raw=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>A</title><link href="https://example.com/a"/><summary>Body</summary></entry></feed>'
        self.assertEqual(parse_feed(raw)[0]['url'],'https://example.com/a')
        with self.assertRaises(ValueError):parse_feed(b'<!DOCTYPE x><rss/>')
    def test_quote_validation(self):
        event=self.evidence()
        result={'lane':'pre_improvement','summary':'A lead','claims':[{'claim':'Qualification complete','kind':'reported_fact','evidence_id':event['id'],'quote':'qualification is complete'}],'questions':[],'falsifiers':[]}
        validate_analysis(result,[event])
        result['claims'][0]['quote']='Guaranteed revenue growth'
        with self.assertRaises(ValueError):validate_analysis(result,[event])
    def test_no_unapproved_data_sent(self):
        self.seed();self.evidence(allow=False)
        with self.assertRaises(ValueError):analyze(self.db,'DEMO1',True)
        self.db.execute('UPDATE evidence SET llm_allowed=1');self.db.commit()
        packet=analyze(self.db,'DEMO1',True)
        self.assertNotIn('120000000',json.dumps(packet))
        self.assertEqual(packet['model'],'claude-sonnet-5-5')
    def test_mock_ai_and_budget(self):
        event=self.evidence()
        result={'lane':'pre_improvement','summary':'Qualification is a lead.','claims':[{'claim':'Qualification complete','evidence_id':event['id'],'quote':'qualification is complete','kind':'reported_fact'}],'questions':['Will orders follow?'],'falsifiers':['No orders.']}
        response=json.dumps({'content':[{'type':'text','text':json.dumps(result)}],'stop_reason':'end_turn','usage':{}}).encode()
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'test','EQUITY_RESEARCH_MONTHLY_AI_CAP':'0.007','EQUITY_RESEARCH_LLM_MODEL':'claude-haiku-5-5'}):  # cap sized for Haiku prices
            self.assertTrue(analyze(self.db,'DEMO1',fetcher=lambda *a:response)['_review_required'])
            with self.assertRaisesRegex(ValueError,'allowance'):analyze(self.db,'DEMO1',fetcher=lambda *a:response)
    def test_incomplete_ai_rejected_and_budget_retained(self):
        self.evidence()
        response=json.dumps({'content':[{'type':'text','text':'{}'}],'stop_reason':'max_tokens'}).encode()
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'test'}):
            with self.assertRaisesRegex(ValueError,'incomplete'):analyze(self.db,'DEMO1',fetcher=lambda *a:response)
        self.assertEqual(self.db.execute('SELECT status FROM model_runs').fetchone()[0],'failed')
        self.assertGreater(self.db.execute('SELECT cost FROM model_runs').fetchone()[0],0)
    def test_report_escapes_untrusted_text(self):
        self.evidence('<script>alert(1)</script>')
        target=self.root/'report.html';report(self.db,target)
        self.assertNotIn('<script>',target.read_text())
        self.assertIn('&lt;script&gt;',target.read_text())

if __name__=='__main__':unittest.main()
