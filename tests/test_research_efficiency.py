from copy import deepcopy
import tempfile,unittest
from unittest.mock import patch
from equity_research import app,document_research as research,research_memory


class ResearchEfficiencyTests(unittest.TestCase):
    def test_compaction_preserves_all_cited_originals_once_and_full_saved_inputs(self):
        notes=[dict(title='Issuer',observations=[dict(note_id='N1',kind='reported',statement='Reported cost baseline.',support='Original financial statement.')])]
        for ref in ('R1','R2'):
            notes.append(dict(title='Passage '+ref,observations=[dict(note_id=ref,kind='source_excerpt',statement='Exact original '+ref,support='Exact original '+ref)]))
        diligence=dict(passages=[dict(note_id='R1',text='Exact original R1'),dict(note_id='R2',text='Exact original R2')],questions=['Cost?'],answers=[dict(question='Cost?',note_ids=['N1','R1'])])
        before=deepcopy((notes,diligence));selected,compact=research_memory.valuation_context(notes,diligence)
        self.assertEqual((notes,diligence),before)
        ids={o['note_id'] for n in selected for o in n['observations']}
        self.assertEqual(ids,{'N1','R1'})
        self.assertNotIn('passages',compact);self.assertNotIn('questions',compact)
        self.assertEqual(selected[1]['observations'][0]['support'],'Exact original R1')
        self.assertNotEqual(selected[1]['observations'][0]['statement'],selected[1]['observations'][0]['support'])

    def test_retrieval_error_logs_do_not_regenerate_identical_forecasts(self):
        with tempfile.TemporaryDirectory() as folder:
            db=app.connect(folder);research.initialize(db)
            try:
                packet=dict(as_of='2026-06-01',historical_test=True,notes=[{'fact':'unchanged'}],source_retrieval_gaps=['server error 1'])
                with patch.object(research,'call_json',return_value={'ok':True}) as paid:
                    research.cached_output(db,'TEST','autonomous_assumptions',packet,'forecast policy',lambda x:x,100)
                    packet['source_retrieval_gaps']=['server error 2']
                    research.cached_output(db,'TEST','autonomous_assumptions',packet,'forecast policy',lambda x:x,100)
                    self.assertEqual(paid.call_count,1)
                    packet['notes']=[{'fact':'new source evidence'}]
                    research.cached_output(db,'TEST','autonomous_assumptions',packet,'forecast policy',lambda x:x,100)
                    self.assertEqual(paid.call_count,2)
            finally:db.close()
