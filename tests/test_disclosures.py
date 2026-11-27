import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from equity_research import app, disclosures as d

class DisclosureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.db=app.connect(self.root)
    def tearDown(self):
        self.db.close(); self.tmp.cleanup()
    def ingest(self,text='Capacity qualification is complete.',issuer='A',day='2025-01-01',allow=True,url=None):
        return d.ingest(self.db,self.root,issuer_id=issuer,title='Annual report',url=url or 'https://example.com/'+day,
            published_at=day,raw=text.encode(),doc_type='annual',allow_ai=allow)
    def chunk(self):
        return d.get_chunk(self.db,self.db.execute('SELECT id FROM disclosure_chunks ORDER BY rowid DESC').fetchone()[0])
    def result(self,chunk,mechanism=False):
        citation={'chunk_id':chunk['id'],'quote':chunk['content'][:50]}
        result={'disposition':'relevant','rationale':'Dated source fact','facts':[{'category':'capacity','statement':'Qualification completed','citations':[citation]}], 'mechanisms':[], 'questions':[]}
        if mechanism:
            result['mechanisms']=[dict(mechanism_id=None,title='Capacity ramp',category='capacity',segment='Main',stage='qualified',direction='positive',lane='pre_improvement',novelty='unknown',change='Qualification completed',prior_state=None,prior_citations=[],operating_kpi='Utilization',earnings_effect='Higher utilization may improve margins',capital_effect='Unknown remaining capex',per_share_effect='Depends on dilution',materiality='unquantified',materiality_basis='No quantified earnings effect',timing='Unknown',dependencies=['Customer orders'],counterevidence=[],falsifiers=['Orders fail to materialize'],next_check='Next results',citations=[citation])]
        return result
    def response(self,result):
        return json.dumps({'content':[{'type':'text','text':json.dumps(result)}],'stop_reason':'end_turn','usage':{}}).encode()
    def test_routine_with_valid_evidence_becomes_uncertain(self):
        self.ingest();chunk=self.chunk();result=self.result(chunk,mechanism=True)
        result['disposition']='routine'
        checked=d.validate(result,chunk,{'prior_chunks':[],'mechanisms':[]})
        self.assertEqual(checked['disposition'],'uncertain')
        self.assertEqual(checked['facts'],result['facts'])
        self.assertEqual(checked['_normalization']['original_disposition'],'routine')
        self.assertEqual(result['disposition'],'routine')
    def test_routine_label_cannot_bypass_citation_validation(self):
        self.ingest();chunk=self.chunk();result=self.result(chunk)
        result['disposition']='routine'
        result['facts'][0]['citations'][0]['quote']='Fabricated unsupported quotation'
        with self.assertRaisesRegex(ValueError,'Quotation not found'):
            d.validate(result,chunk,{'prior_chunks':[],'mechanisms':[]})
    def test_empty_routine_remains_routine(self):
        self.ingest();chunk=self.chunk()
        result=dict(disposition='routine',rationale='Boilerplate',facts=[],mechanisms=[],questions=[])
        self.assertEqual(d.validate(result,chunk,{'prior_chunks':[]})['disposition'],'routine')
    def test_citation_whitespace_restores_original_passage(self):
        self.ingest('Capacity qualification\n is complete.');chunk=self.chunk();result=self.result(chunk)
        result['facts'][0]['citations'][0]['quote']='Capacity qualification is complete.'
        checked=d.validate(result,chunk,{'prior_chunks':[]})
        self.assertEqual(checked['facts'][0]['citations'][0]['quote'],chunk['content'])
    def test_all_sections_and_versions(self):
        text='A'*25000+' Tail qualification completed.'
        first=self.ingest(text)
        chunks=self.db.execute('SELECT content FROM disclosure_chunks ORDER BY ordinal').fetchall()
        self.assertEqual(''.join(x[0] for x in chunks),text)
        self.assertEqual(len(chunks),3)
        self.assertEqual(self.ingest(text)['status'],'already_registered')
        self.assertNotEqual(self.ingest(text+' Revised')['document_id'],first['document_id'])
    def test_same_file_at_another_url_is_stored_once(self):
        first=self.ingest(url='https://ir.example.com/ar.pdf')
        again=self.ingest(url='https://exchange.example.com/ar.pdf')
        self.assertEqual((again['status'],again['document_id']),('already_registered',first['document_id']))
        self.assertNotEqual(self.ingest(day='2025-06-01',url='https://x.example/ar.pdf')['document_id'],first['document_id'])
    def test_html_and_unreadable(self):
        pages,warnings,_=d.extract(b'<html><body><script>secret</script><p>Factory is qualified.</p></body></html>')
        self.assertNotIn('secret',pages[0][1]);self.assertTrue(warnings)
        self.assertEqual(self.ingest('')['status'],'extraction_failed')
        self.assertEqual(d.coverage(self.db)[0]['coverage'],'incomplete')
    def test_past_only_and_permission(self):
        self.ingest(day='2024-01-01'); self.ingest(day='2024-02-01',allow=False)
        self.ingest(issuer='B',day='2024-03-01');self.ingest(day='2026-01-01')
        self.ingest(day='2025-01-01');chunk=self.chunk()
        prior=d.context_for(self.db,chunk)['prior_chunks']
        self.assertEqual(len(prior),1);self.assertEqual(prior[0]['published_at'],'2024-01-01')
    def test_fabrication_and_novelty_rejected(self):
        self.ingest();chunk=self.chunk();context=d.context_for(self.db,chunk)
        result=self.result(chunk,True);d.validate(result,chunk,context)
        result['mechanisms'][0]['novelty']='new'
        with self.assertRaisesRegex(ValueError,'prior state'):d.validate(result,chunk,context)
        result=self.result(chunk);result['facts'][0]['citations'][0]['quote']='Invented revenue number'
        with self.assertRaisesRegex(ValueError,'Quotation not found'):d.validate(result,chunk,context)
    def test_research_ledger_and_idempotence(self):
        self.ingest();chunk=self.chunk()
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'test'}):
            result=d.run_research(self.db,fetcher=lambda *a:self.response(self.result(chunk,True)))
            self.assertEqual(result['jobs'][0]['status'],'succeeded')
            self.assertEqual(d.run_research(self.db)['jobs'],[])
        self.assertEqual(len(d.mechanisms(self.db)),1)
        self.assertEqual(app.screen(self.db)[0]['lane_b'],'mechanism_review')
        self.assertEqual(len(d.baseline(self.db,'A')['facts']['capacity']),1)
        self.assertEqual(d.coverage(self.db)[0]['coverage'],'all_registered_sections_read')
    def test_failed_output_no_ledger(self):
        self.ingest()
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'test'}):
            result=d.run_research(self.db,fetcher=lambda *a:self.response({}))
        self.assertEqual(result['jobs'][0]['status'],'failed')
        self.assertEqual(d.mechanisms(self.db),[])
        self.assertEqual(self.db.execute('SELECT count(*) FROM baseline_facts').fetchone()[0],0)
    def test_permission_dryrun_and_unknown_date(self):
        self.ingest(allow=False)
        self.assertEqual(d.run_research(self.db,dry_run=True)['jobs'],[])
        doc=d.ingest(self.db,self.root,issuer_id='A',title='Undated',url='https://example.com/u',published_at=None,raw=b'Capacity qualification complete.',allow_ai=True)
        packet=d.run_research(self.db,dry_run=True)['jobs'][0]
        self.assertIn('Unknown publication date',json.dumps(packet))
        self.assertEqual(d.coverage(self.db)[0]['permission_blocked_documents'],1)
    def test_collection_retry(self):
        with self.db:
            app.save_evidence(self.db,self.root,{'title':'Report','url':'https://example.com/report','published_at':'2025-01-01','content':'Summary'}, {'id':'feed','issuer_id':'A','llm_allowed':True},b'raw')
        def fail(*args):raise OSError('offline')
        self.assertEqual(d.collect(self.db,self.root,fetcher=fail)[0]['status'],'download_failed')
        self.assertEqual(d.collect(self.db,self.root,fetcher=fail),[])
        self.assertEqual(d.collect(self.db,self.root,retry_failed=True,fetcher=lambda *a:b'Full report with qualification details.')[0]['status'],'ready')
        self.assertEqual(d.coverage(self.db)[0]['failed_documents'],0)
    def test_progress_history_and_review_reopens(self):
        from argparse import Namespace
        self.ingest(day='2024-01-01');first=self.chunk()
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'test'}):
            d.run_research(self.db,fetcher=lambda *a:self.response(self.result(first,True)))
            mid=d.mechanisms(self.db)[0]['id']
            d.dispatch(self.db,Namespace(command='review-mechanism',mechanism_id=mid,decision='reject',reason='No orders'))
            self.assertFalse(d.mechanisms(self.db)[0]['needs_review'])
            self.ingest('Customer qualification is delayed pending testing.',day='2025-01-01');current=self.chunk()
            result=self.result(current,True);item=result['mechanisms'][0]
            item.update(mechanism_id=mid,stage='delayed',direction='setback',novelty='setback',prior_state='Earlier qualification claim',prior_citations=[{'chunk_id':first['id'],'quote':first['content']}])
            outcome=d.run_research(self.db,fetcher=lambda *a:self.response(result))
        self.assertEqual(outcome['jobs'][0]['status'],'succeeded')
        ledger=d.mechanisms(self.db)[0]
        self.assertEqual(len(ledger['history']),2);self.assertTrue(ledger['needs_review'])
        self.assertEqual(ledger['latest']['stage'],'delayed')
        app.report(self.db,self.root/'report.html')
        self.assertIn('Capacity ramp',(self.root/'report.html').read_text())

    def test_sec_history_keeps_unusual_forms(self):
        recent={'form':['4'],'filingDate':['2025-01-01'],'accessionNumber':['0000000001-25-000001'],'primaryDocument':['form4.htm']}
        old={'form':['10-K'],'filingDate':['2024-01-01'],'accessionNumber':['0000000001-24-000001'],'primaryDocument':['annual.htm']}
        current={'filings':{'recent':recent,'files':[{'name':'CIK0000000001-submissions-001.json','filingTo':'2024-12-31'}]}}
        registry=self.root/'sources.json';registry.write_text(json.dumps({'sources':[{'id':'sec','issuer_id':'A','kind':'sec','cik':'1','enabled':True,'backfill_since':'2024-01-01'}]}))
        result=app.poll(self.db,self.root,registry,'test test@example.com',lambda url,*a:json.dumps(old if 'submissions-' in url else current).encode())
        self.assertEqual(result[0]['added'],2)

    def test_sec_attachments(self):
        row={'url':'https://www.sec.gov/Archives/edgar/data/1/123/main.htm','id':'parent','source_id':'sec','issuer_id':'A','relation':'company','llm_allowed':1,'published_at':'2025-01-01'}
        raw=json.dumps({'directory':{'item':[{'name':'main.htm'},{'name':'exhibit.htm'},{'name':'data.xml'},{'name':'123-index.html'}]}}).encode()
        self.assertEqual(d.register_sec_attachments(self.db,self.root,row,lambda *a:raw,'test'),1)
        self.assertEqual(d.register_sec_attachments(self.db,self.root,row,lambda *a:raw,'test'),0)
        child=dict(self.db.execute('SELECT * FROM evidence').fetchone())
        self.assertEqual(d.register_sec_attachments(self.db,self.root,child,lambda *a:None,'test'),0)

if __name__=='__main__':unittest.main()
