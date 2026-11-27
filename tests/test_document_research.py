import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from equity_research import app,disclosures,document_research as research,improvement,investment_memo,valuation


class DocumentResearchTests(unittest.TestCase):
 @staticmethod
 def market():
  rows=[dict(period_end=str(2025-i)+'-12-31',revenue=sales,operating_income=sales*.15,depreciation_amortization=sales*.05,
             capex=sales*.07,working_capital_cash_effect=-sales*.01,effective_tax_rate=.25,
             net_income=sales*.09,ebitda=sales*.20,fcf_after_capex=sales*.11)
        for i,sales in enumerate((1000,900,800))]
  snapshot=dict(price_date='2026-10-28',retrieved_at='2026-10-29T12:00:00+00:00',price=100,
                currency='USD',historical=rows,market_cap=1000,
                enterprise_value=1100,equity_bridge=100,shares_outstanding=10,balance_date='2026-06-30')
  snapshot['ratios']=valuation.ratios(snapshot)
  snapshot['dcf']=valuation.dcf_cases(snapshot)
  return snapshot

 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.db=app.connect(self.tmp.name)
  research.initialize(self.db)
 def tearDown(self):
  self.db.close();self.tmp.cleanup()

 def test_source_registration_ids_are_not_treated_as_collection_results(self):
  jid=research.enqueue(self.db,['TEST'],profile='standard')[0]
  with patch.object(research.free_news,'register',return_value=['saved-source-id']),patch.object(research.improvement,'collect',return_value=[]),patch.object(research.research_sources,'discover_registered',return_value=[]),patch.object(research.research_sources,'collect_registered',return_value=[]),patch.object(research.news_articles,'collect',return_value=[]):
   self.assertEqual(research.collect_sources(self.db,self.tmp.name,'TEST',jid),[])

 def test_visual_pdf_note_survives_unavailable_local_text_checker(self):
  raw=dict(summary='Chart note',observations=[dict(kind='management',statement='Reported capacity chart requires checking.',support='Capacity 200',page=4)],questions=[],limitations=[])
  note=research.validate_note(raw,[],True)
  self.assertEqual(note['observations'][0]['page'],4)
  self.assertEqual(note['observations'][0]['evidence_status'],'visual_needs_check')

 def test_memo_drops_mistyped_note_id_only_if_valid_support_remains(self):
  memo=dict(title='TEST',sections=[dict(heading=h,body='Supported paragraph.',note_ids=['Nvalid','Ntypo']) for h in research.HEADINGS])
  checked=research.validate_memo(memo,{'Nvalid'})
  self.assertEqual(checked['sections'][0]['note_ids'],['Nvalid'])
  self.assertEqual(research.clean_note_markers('Profit rose. (N07b7580d5342, N0165b533fe67)'), 'Profit rose.')

 def test_full_thesis_requires_detailed_dcf_and_multiple_ratios(self):
  snapshot=self.market()
  self.assertIs(research.require_publishable_valuation(snapshot),snapshot)
  snapshot['dcf'][1]['forecast']=[]
  with self.assertRaisesRegex(ValueError,'complete forecast DCF'):
   research.require_publishable_valuation(snapshot)
  with self.assertRaisesRegex(ValueError,'snapshot unavailable'):
   research.require_publishable_valuation(None)

 def test_export_includes_annual_dcf_arithmetic_and_ratios(self):
  snapshot=self.market()
  result=dict(title='TEST',as_of='2026-10-29',valuation=snapshot,
              sections=[dict(heading=h,body='Evidence-backed analysis.',note_ids=[]) for h in research.HEADINGS])
  exported=investment_memo.markdown(result)
  self.assertIn('P / annual earnings',exported)
  self.assertIn('DCF starting inputs and equity bridge',exported)
  self.assertIn('Bear case annual DCF',exported)
  self.assertIn('Base case annual DCF',exported)
  self.assertIn('Bull case annual DCF',exported)
  self.assertIn('Present value of FCFF',exported)
  with self.assertRaises(ValueError):research.validate_memo(dict(title='TEST',sections=[dict(heading=h,body='Claim.',note_ids=['Ntypo']) for h in research.HEADINGS]),{'Nvalid'})

 def test_synthesis_withholds_an_answer_when_all_note_ids_are_invalid(self):
  drivers=[dict(driver=name,causal_chain='Customer demand could improve the issuer economics.',
                dcf_levers='Could change the duration of cash flows.',multiple_logic='A premium remains unproven.',
                counterevidence_or_unknown='Customer retention is unknown.',note_ids=['Nvalid'])
           for name in ('Customer need','Competitive response')]
  result=research.validate_synthesis(dict(thesis='Test',valuation_drivers=drivers,
      questions=[dict(question='What changed?',answer='Sales doubled.',note_ids=['Nwrong'])]),{'Nvalid'})
  self.assertEqual(result['questions'][0]['note_ids'],[])
  self.assertIn('Not established',result['questions'][0]['answer'])

 def test_synthesis_requires_supported_qualitative_valuation_logic(self):
  packet=dict(thesis='Test',questions=[dict(question='Why?',answer='Unclear.',note_ids=[])])
  with self.assertRaisesRegex(ValueError,'qualitative valuation drivers'):
   research.validate_synthesis(packet,{'Nvalid'})
  packet['valuation_drivers']=[dict(driver=name,causal_chain='Unit economics may improve.',
      dcf_levers='Margin persistence.',multiple_logic='No rerating assumed.',
      counterevidence_or_unknown='Competition may respond.',note_ids=['Nvalid'])
      for name in ('Pricing power','Customer retention')]
  packet['valuation_drivers'][0]['note_ids']=['Nwrong']
  with self.assertRaisesRegex(ValueError,'valid supporting note IDs'):
   research.validate_synthesis(packet,{'Nvalid'})

 def test_duplicate_edgar_url_reuses_completed_document_note(self):
  url='https://www.sec.gov/Archives/edgar/data/1/2/report.htm'
  first=disclosures.ingest(self.db,self.tmp.name,issuer_id=improvement.issuer('TEST'),title='SEC report',url=url,published_at='2025-01-01',raw=b'<html><body>Annual results and financial details were disclosed.</body></html>',allow_ai=True)
  disclosures.ingest(self.db,self.tmp.name,issuer_id=improvement.issuer('TEST'),title='SEC report refreshed',url=url,published_at='2025-01-01',raw=b'<html><body>Annual results and financial details were disclosed with new navigation.</body></html>',allow_ai=True)
  with self.db:self.db.execute('INSERT INTO document_notes VALUES(?,?,?,?,?,?)',(first['document_id'],research.VERSION,'complete','{}',None,app.now()))
  chosen=research.documents(self.db,'TEST')
  self.assertEqual(len(chosen),1)
  self.assertEqual(chosen[0]['id'],first['document_id'])

 def test_pdf_and_text_are_read_separately_then_memo_uses_saved_notes(self):
  writer=PdfWriter();writer.add_blank_page(width=600,height=800)
  buffer=io.BytesIO();writer.write(buffer)
  pdf=disclosures.ingest(self.db,self.tmp.name,issuer_id=improvement.issuer('TEST'),title='Annual report',url='https://example.com/annual.pdf',published_at='2025-01-01',raw=buffer.getvalue(),allow_ai=True)
  text=disclosures.ingest(self.db,self.tmp.name,issuer_id=improvement.issuer('TEST'),title='Earnings release',url='https://example.com/results.txt',published_at='2025-02-01',raw=b'Revenue rose 12 percent on improved utilization.',allow_ai=True)
  payloads=[]
  def model(db,issuer,payload,evidence_ids,validator):
   payloads.append(payload)
   prompt=payload['messages'][0]['content']
   content=payload['messages'][1]['content']
   if prompt==research.READ_PROMPT:
    if isinstance(content,list):value=dict(summary='Chart in annual report.',observations=[dict(kind='management',statement='A visual-only chart may show growth; verify the plotted value.',support='Chart 100',page=1)],questions=[],limitations=[])
    else:value=dict(summary='Utilization improved.',observations=[dict(kind='reported',statement='Revenue rose 12 percent on improved utilization.',support='Revenue rose 12 percent on improved utilization.',page=None)],questions=[],limitations=[])
   elif prompt==research.SYNTHESIS_PROMPT:
    notes=json.loads(content)['notes'];ids=[item['note_id'] for note in notes for item in note['observations']]
    drivers=[dict(driver=name,causal_chain='Higher utilization could spread fixed costs and lift margins.',
                  dcf_levers='Year-five margin and cash-flow duration.',multiple_logic='A premium remains unproven.',
                  counterevidence_or_unknown='Demand persistence needs verification.',note_ids=ids[:1])
             for name in ('Utilization','Demand durability')]
    value=dict(thesis='Possible utilization improvement.',mechanisms=['Higher utilization could improve margin.'],valuation_drivers=drivers,questions=[dict(question='Is the growth durable?',answer='The release reports improvement; durability is unproven.',note_ids=ids[:1])],base_case='Conditional improvement',bull_case='More volume',thesis_failure='Demand fades',valuation_gaps=['Price missing'],milestones=['Next quarter'])
   elif prompt==research.MEMO_PROMPT:
    notes=json.loads(content)['notes'];ids=[item['note_id'] for note in notes for item in note['observations']]
    value=dict(title='TEST investment memo',sections=[dict(heading=h,body='A conditional evidence-based assessment.',note_ids=ids[:1]) for h in research.HEADINGS])
   elif prompt==research.REVIEW_PROMPT:value=dict(feedback=[])
   else:raise AssertionError('Unexpected prompt')
   return validator(value)
  jid=research.enqueue(self.db,['TEST'],profile='standard')[0]
  with patch.object(research,'collect_sources',return_value=[]),patch.object(research,'market_snapshot',return_value=self.market()),patch.object(research.app,'call_model',side_effect=model),patch('equity_research.retrieval.index',side_effect=AssertionError('RAG must not run')),patch('equity_research.document_pipeline.prepare_company',side_effect=AssertionError('Docling must not run')):
   research.run_job(self.db,self.tmp.name,jid)
  job=self.db.execute('SELECT * FROM document_research_jobs WHERE id=?',(jid,)).fetchone()
  self.assertEqual(job['status'],'complete',job['message'])
  self.assertEqual(job['total'],2)
  self.assertEqual(len([p for p in payloads if p['messages'][0]['content']==research.READ_PROMPT]),2)
  self.assertTrue(any(isinstance(p['messages'][1]['content'],list) and p['messages'][1]['content'][0]['type']=='document' for p in payloads))
  saved=self.db.execute('SELECT result FROM document_notes WHERE document_id=? AND version=?',(pdf['document_id'],research.VERSION)).fetchone()
  self.assertEqual(json.loads(saved[0])['observations'][0]['evidence_status'],'visual_needs_check')
  saved=self.db.execute('SELECT result FROM document_notes WHERE document_id=? AND version=?',(text['document_id'],research.VERSION)).fetchone()
  self.assertEqual(json.loads(saved[0])['observations'][0]['evidence_status'],'verified_text')
  self.assertTrue((Path(self.tmp.name)/'research_notes'/'TEST.md').exists())
  self.assertTrue(self.db.execute("SELECT 1 FROM investment_memos WHERE ticker='TEST'").fetchone())


if __name__=='__main__':unittest.main()


class ReadingCapTests(unittest.TestCase):
    def test_large_archives_read_key_documents_in_full(self):
        import tempfile
        from unittest import mock
        from equity_research import document_research as d
        docs = [dict(doc_type=kind, published_at=f'2026-{1 + i % 12:02d}-01', id=f'{kind}{i}')
                for kind in ('annual', 'interim', 'results', 'announcement', 'other') for i in range(12)]
        with mock.patch.object(d, '_all_documents', return_value=docs):
            chosen = d.documents(None, 'ACME')
            counts = {k: sum(1 for x in chosen if x['doc_type'] == k) for k in ('annual', 'interim', 'results', 'announcement', 'other')}
            self.assertEqual(counts, {'annual': 2, 'interim': 4, 'results': 6, 'announcement': 3, 'other': 0})
            self.assertEqual(len(d.documents(None, 'ACME', full=True)), 60)
        with mock.patch.object(d, '_all_documents', return_value=docs[:30]):
            self.assertEqual(len(d.documents(None, 'ACME')), 30)
