import tempfile
import unittest
from pathlib import Path
from unittest import mock

from equity_research import agentic_profile, llm


class ExemplarTests(unittest.TestCase):
    def test_lessons_are_cached_and_same_company_write_ups_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'PESI_vic.md').write_text('Perma-Fix write-up')
            (folder / 'NVR_writeup.txt').write_text('NVR write-up')
            (folder / 'README.md').write_text('instructions')
            calls = []
            def complete(request):
                calls.append(request['messages'][0]['content'])
                return llm.Completion('- build volume from the customer\'s capacity')
            with mock.patch.object(agentic_profile, 'EXEMPLAR_DIR', folder), mock.patch.object(llm, 'complete', complete):
                text = agentic_profile.exemplar_methods('PESI')
                self.assertIn("From 'NVR_writeup'", text)
                self.assertNotIn('PESI_vic', text)
                self.assertEqual(calls, ['NVR write-up'])
                agentic_profile.exemplar_methods('AMRZ')  # PESI is summarized once; NVR comes from the cache
                self.assertEqual(sorted(calls), ['NVR write-up', 'Perma-Fix write-up'])
                self.assertNotIn('instructions', agentic_profile.exemplar_methods('AMRZ'))
