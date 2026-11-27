import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from equity_research import app,disclosures as d,improvement as imp,document_pipeline as p
class DocumentPipelineTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.db=app.connect(self.root);imp.initialize(self.db)
  with patch.object(d,'extract',return_value=([('page 1','Original extraction remains traceable.')],[],[])):
   self.document=d.ingest(self.db,self.root,issuer_id=imp.issuer('TEST'),title='Report',url='https://example.com/report.pdf',raw=b'%PDF fixture',published_at=None,allow_ai=True)['document_id']
  self.old=self.db.execute('SELECT id FROM disclosure_chunks').fetchone()[0]
  self.packet=dict(parser='docling',version='test',warnings=[],visual_pages=[],page_count=1,blocks=[dict(id='#/texts/1',label='text',text='Structured source with preserved context.',pages=[1],section='Results',provenance=[])])
 def tearDown(self):self.db.close();self.tmp.cleanup()
 def test_reprocess_keeps_history_and_retires_old_jobs(self):
  with patch.object(p,'parse',return_value=(self.packet,self.root)) as parser:
   self.assertEqual(p.reprocess(self.db,self.root,self.document)['status'],'reprocessed')
   self.assertEqual(p.reprocess(self.db,self.root,self.document)['status'],'cached')
   self.assertEqual(parser.call_count,1)
  self.assertEqual(d.get_chunk(self.db,self.old)['content'],'Original extraction remains traceable.')
  self.assertFalse(d.permitted(self.db,d.get_chunk(self.db,self.old)))
  self.assertEqual(imp.coverage(self.db,'TEST')['sections'],1)
  jobs=d.run_research(self.db,issuer=imp.issuer('TEST'),dry_run=True)['jobs']
  self.assertEqual(len(jobs),1);self.assertNotEqual(jobs[0]['chunk_id'],self.old)
 def test_failed_parser_retains_usable_previous_extraction(self):
  with patch.object(p,'parse',side_effect=ValueError('conversion failed')):
   self.assertEqual(p.reprocess(self.db,self.root,self.document)['status'],'failed')
  self.assertTrue(d.permitted(self.db,d.get_chunk(self.db,self.old)))
  self.assertEqual(imp.coverage(self.db,'TEST')['parsing_failures'],1)
 def test_table_retains_header_units_and_footnote(self):
  def b(i,label,text):return dict(id=str(i),label=label,text=text,pages=[1],section='Results')
  packet=dict(blocks=[b(1,'text','USD millions'),b(2,'table','| FY | Sales |\n|---|---|\n|2025|42|'),b(3,'text','Excludes discontinued operations.')])
  table=[text for loc,text in p.chunks(packet) if '|2025|42|' in text][0]
  self.assertIn('USD millions',table);self.assertIn('Excludes discontinued operations.',table)
 def test_visual_gaps_remain_until_reviewed(self):
  self.packet['visual_pages']=[dict(page=1,file='page-1.png')]
  with patch.object(p,'parse',return_value=(self.packet,self.root)):p.reprocess(self.db,self.root,self.document)
  self.assertEqual(imp.coverage(self.db,'TEST')['visual_pages_pending'],1)
  with self.db:self.db.execute('INSERT INTO visual_reviews VALUES(?,?,?,?,?)',(self.document,1,'reviewed','Verified',app.now()))
  self.assertEqual(imp.coverage(self.db,'TEST')['visual_pages_pending'],0)
