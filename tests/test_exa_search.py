from datetime import date
import json
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from equity_research import credentials,exa_search,web_research as web


class ExaTests(unittest.TestCase):
    def test_private_credentials_preserve_anthropic_and_environment_override(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(credentials,'PATH',Path(folder)/'private'/'credentials.json'),patch.dict(os.environ,{},clear=True):
            credentials.save_anthropic_key('anthropic-test');credentials.save_exa_key('exa-test')
            self.assertEqual(credentials.anthropic_key(),'anthropic-test');self.assertEqual(credentials.exa_key(),'exa-test')
            self.assertEqual(stat.S_IMODE(credentials.PATH.stat().st_mode),0o600)
            with patch.dict(os.environ,{'EXA_API_KEY':'environment-test'}):self.assertEqual(credentials.exa_key(),'environment-test')
            credentials.PATH.chmod(0o644)
            with self.assertRaises(ValueError):credentials.exa_key()

    def test_minimal_live_search_and_no_auth_in_audit(self):
        with tempfile.TemporaryDirectory() as folder:
            sdk=Mock();sdk.search.return_value=SimpleNamespace(results=[SimpleNamespace(url='https://journal.example/paper',title='Cohort study',published_date='2025-01-01',highlights=['Original study lead.'])],statuses=[],api_key='DO_NOT_LOG')
            client=exa_search.Client(folder,key='DO_NOT_LOG',sdk=sdk)
            value,urls=client.search({'query':'transplant associated TMA prospective cohorts'},'2026-11-04',False,'test')
            sdk.search.assert_called_once_with('transplant associated TMA prospective cohorts',type='auto',contents={'highlights':True})
            self.assertEqual(urls,{'https://journal.example/paper'})
            self.assertEqual(value['sources'][0]['published_at'],'2025-01-01')
            for path in Path(folder).glob('*.json'):self.assertNotIn('DO_NOT_LOG',path.read_text())

    def test_historical_window_and_snapshot_shape(self):
        self.assertFalse(exa_search.snapshot_available('2026-06-01',date(2026,11,4)))
        self.assertTrue(exa_search.snapshot_available('2026-10-01',date(2026,11,4)))
        with tempfile.TemporaryDirectory() as folder:
            sdk=Mock();sdk.search.return_value={'results':[],'statuses':[]}
            client=exa_search.Client(folder,key='test',sdk=sdk)
            with patch.object(exa_search,'snapshot_available',return_value=True):client.search({'query':'clinical incidence cohorts'},'2026-10-01',True,'old')
            kwargs=sdk.search.call_args.kwargs
            self.assertEqual(kwargs['contents'],dict(highlights=True,snapshot_as_of='2026-10-01T23:59:59Z'))
            self.assertEqual(kwargs['end_published_date'],'2026-10-01T23:59:59Z')
            self.assertNotIn('category',kwargs);self.assertNotIn('include_domains',kwargs)

    def test_contents_checks_per_url_errors_and_requests_text_only(self):
        with tempfile.TemporaryDirectory() as folder:
            sdk=Mock();sdk.get_contents.return_value={'results':[{'url':'https://journal.example/paper','text':'Original text.'}],
                'statuses':[{'id':'https://journal.example/paper','status':'error','tag':'CONTENT_NOT_CACHED'}]}
            client=exa_search.Client(folder,key='test',sdk=sdk)
            with patch.object(exa_search,'snapshot_available',return_value=True):
                with self.assertRaises(exa_search.ExaFailure):client.contents('https://journal.example/paper','2026-10-01',True,'content')
            sdk.get_contents.assert_called_once_with(['https://journal.example/paper'],text=True,snapshot_as_of='2026-10-01T23:59:59Z')

    def test_answered_filings_never_call_exa(self):
        with tempfile.TemporaryDirectory() as folder:
            exa=Mock();gate=Mock(return_value=dict(status='answered',answer='The filing discloses cash.',citations=[{'passage_id':'F1','quote':'Cash was reported.'}]))
            search=web.Search(folder,'TEST','2026-06-01',Mock(),exa_client=exa,filing_check=gate)
            result=search.run([dict(question='How much cash?',query='issuer cash',allowed_domains=[])])
            self.assertEqual(result,[]);exa.search.assert_not_called();exa.contents.assert_not_called()
            self.assertEqual(search.state['calls'],0)
            self.assertEqual(search.state['attempts'][0]['provider'],'filings')

    def test_partial_filing_question_routes_only_missing_portion_to_exa_and_reads_original(self):
        with tempfile.TemporaryDirectory() as folder:
            url='https://journal.example/paper'
            exa=Mock();exa.search.return_value=({'sources':[dict(url=url,title='Original clinical cohort',published_at='2025-05-01')],'unresolved':[]},{url})
            gate=Mock(return_value=dict(status='partial',answer='The filing gives transplant volume.',citations=[],missing_question='What is diagnosed eligible incidence?',search_query='TA-TMA diagnosed eligible patients prospective multicentre cohort'))
            body=b'<meta property="article:published_time" content="2025-05-01"><body>'+b'Original cohort clinical methods and dated eligibility criteria. '*8+b'</body>'
            ingest=Mock();search=web.Search(folder,'TEST','2026-06-01',ingest,exa_client=exa,filing_check=gate,fetcher=Mock(return_value=body),api_fetcher=Mock(side_effect=AssertionError('No OpenAI search')))
            search.run([dict(query='cash and incidence',question='Cash and incidence?',allowed_domains=[])])
            self.assertEqual(exa.search.call_args.args[0]['query'],'TA-TMA diagnosed eligible patients prospective multicentre cohort')
            self.assertEqual(ingest.call_args.args[0],body)
            self.assertEqual(search.state['attempts'][0]['provider'],'exa')
            self.assertEqual(search.state['sources'][0]['retrieval_method'],'publisher_original')

    def test_provider_errors_do_not_echo_key(self):
        with tempfile.TemporaryDirectory() as folder:
            sdk=Mock();sdk.search.side_effect=RuntimeError('header x-api-key SECRET')
            client=exa_search.Client(folder,key='SECRET',sdk=sdk)
            with self.assertRaises(exa_search.ExaFailure) as error:client.search({'query':'cohort study'},'2026-11-04',False,'bad')
            self.assertNotIn('SECRET',str(error.exception))

    def test_missing_unread_or_failed_filing_coverage_never_spends_exa_credits(self):
        for result in (dict(status='coverage_incomplete'),dict(status='unknown'),dict(status='partial')):
            with tempfile.TemporaryDirectory() as folder:
                exa=Mock();search=web.Search(folder,'TEST','2026-06-01',Mock(),exa_client=exa,filing_check=Mock(return_value=result))
                search.run([dict(query='external question')])
                exa.search.assert_not_called();self.assertEqual(search.state['calls'],0)
        with tempfile.TemporaryDirectory() as folder:
            exa=Mock();search=web.Search(folder,'TEST','2026-06-01',Mock(),exa_client=exa,filing_check=Mock(side_effect=RuntimeError('reader failed')))
            search.run([dict(query='external question')])
            exa.search.assert_not_called();self.assertEqual(search.state['calls'],0)

    def test_known_post_cutoff_revision_cannot_escape_through_live_exa_text(self):
        raw=b'<meta property="article:published_time" content="2025-05-01"><meta property="article:modified_time" content="2026-09-01">'+b'Original text. '*30
        with tempfile.TemporaryDirectory() as folder:
            exa=Mock();search=web.Search(folder,'TEST','2026-06-01',Mock(),exa_client=exa,fetcher=Mock(return_value=raw))
            with patch.object(exa_search,'snapshot_available',return_value=False):
                with self.assertRaises(web.DateViolation):search.original('https://journal.example/paper',{},'test',allow_exa=True)
            exa.contents.assert_not_called()

    def test_failed_filing_check_can_recover_without_restarting_job(self):
        with tempfile.TemporaryDirectory() as folder:
            exa=Mock();exa.search.return_value=({'sources':[],'unresolved':[]},set())
            gate=Mock(side_effect=[RuntimeError('temporary reader failure'),dict(status='unresolved',answer='Not established.',citations=[],missing_question='Eligible patients?',search_query='disease eligible population study')])
            search=web.Search(folder,'TEST','2026-06-01',Mock(),exa_client=exa,filing_check=gate)
            task=dict(query='patient opportunity')
            search.run([task]);exa.search.assert_not_called()
            search.run([task]);exa.search.assert_called_once()
            self.assertEqual(search.state['calls'],1)

    def test_pubmed_original_abstract_identity_and_conservative_date(self):
        from equity_research.medical_sources import original_abstract
        raw=b'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article><ArticleTitle>Cohort</ArticleTitle><Journal><JournalIssue><PubDate><Year>2025</Year><Month>Feb</Month></PubDate></JournalIssue></Journal><Abstract><AbstractText>Original eligible population observations.</AbstractText></Abstract></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>'
        result=original_abstract('https://pubmed.ncbi.nlm.nih.gov/123/',Mock(return_value=raw))
        self.assertEqual(result['published_at'],'2025-02-28');self.assertEqual(result['scope'],'excerpt')
        self.assertIn(b'not the full paper',result['raw'])
        with self.assertRaisesRegex(ValueError,'identity mismatch'):original_abstract('https://pubmed.ncbi.nlm.nih.gov/124/',Mock(return_value=raw))


if __name__=='__main__':unittest.main()
