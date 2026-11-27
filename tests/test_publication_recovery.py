import json,tempfile,unittest
from unittest.mock import Mock,patch
from urllib.error import HTTPError
from equity_research import medical_sources as medical,web_research as web


def record(doi='10.1234/test',day='2025-03-01'):
    year,month,number=day.split('-')
    return f'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article><ArticleTitle>Original cohort</ArticleTitle><ArticleDate><Year>{year}</Year><Month>{month}</Month><Day>{number}</Day></ArticleDate><Abstract><AbstractText>Original cohort methods and patient population evidence. No stock valuation.</AbstractText></Abstract></Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">{doi}</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>'.encode()


def fetcher(doi='10.1234/test',day='2025-03-01'):
    def fetch(url,agent):
        if 'esearch.fcgi' in url:return json.dumps({'esearchresult':{'idlist':['123']}}).encode()
        if 'efetch.fcgi' in url:return record(doi,day)
        return b'<meta property="article:published_time" content="2025-03-01"><meta property="article:modified_time" content="2026-08-01">'+b'Currently revised publisher page. '*8
    return fetch


class PublicationRecoveryTests(unittest.TestCase):
    def test_nlm_transient_errors_retry_with_backoff_but_auth_errors_do_not(self):
        fetch=Mock(side_effect=[HTTPError('https://example.org',500,'temporary',{},None),HTTPError('https://example.org',429,'rate limited',{},None),b'ok'])
        with patch.object(medical.time,'sleep') as pause:
            self.assertEqual(medical.nlm_fetch(fetch,'https://example.org','test'),b'ok')
            self.assertEqual([c.args[0] for c in pause.call_args_list],[2,4])
        fetch=Mock(side_effect=HTTPError('https://example.org',403,'denied',{},None))
        with self.assertRaises(HTTPError):medical.nlm_fetch(fetch,'https://example.org','test')
        self.assertEqual(fetch.call_count,1)
    def test_identifier_parsing_and_verified_nlm_abstract(self):
        self.assertEqual(medical.identifiers('https://journal.example/articles/10.1234/test/full'),('doi','10.1234/test'))
        self.assertEqual(medical.identifiers('https://journal.example/article/S2666-6367%2822%2901783-3/fulltext'),('pii','S2666-6367(22)01783-3'))
        result=medical.resolve_abstract('https://doi.org/10.1234/test',fetcher())
        self.assertEqual(result['resolved_url'],'https://pubmed.ncbi.nlm.nih.gov/123/')
        self.assertEqual(result['scope'],'excerpt')
        with self.assertRaisesRegex(ValueError,'identifier mismatch'):medical.resolve_abstract('https://doi.org/10.1234/wrong',fetcher())

    def test_modified_page_is_not_admitted_but_separate_dated_abstract_can_be(self):
        with tempfile.TemporaryDirectory() as folder:
            search=web.Search(folder,'TEST','2026-06-01',Mock(),exa_client=Mock(),fetcher=fetcher())
            source=search.original('https://doi.org/10.1234/test',{},'test')
            self.assertEqual(source['published_at'],'2025-03-01')
            self.assertEqual(source['retrieval_method'],'pubmed_original_xml')
            self.assertNotIn(b'Currently revised publisher page',source['raw'])
            search.exa.contents.assert_not_called()

    def test_after_cutoff_abstract_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            search=web.Search(folder,'TEST','2026-06-01',Mock(),exa_client=Mock(),fetcher=fetcher(day='2026-07-01'))
            with self.assertRaisesRegex(ValueError,'after cutoff'):search.original('https://doi.org/10.1234/test',{},'test')

    def test_recovery_reuses_only_job_discovered_unresolved_question_and_keeps_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            exa=Mock();ingest=Mock();search=web.Search(folder,'TEST','2026-06-01',ingest,exa_client=exa,fetcher=fetcher())
            url='https://doi.org/10.1234/test'
            search.state['attempts']=[dict(provider='exa',question='Missing disease denominator?',filing_coverage={'status':'unresolved'},rejected=[{'url':url}])]
            result=search.recover_publications()
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]['url'],'https://pubmed.ncbi.nlm.nih.gov/123/')
            self.assertEqual(result[0]['discovered_url'],url)
            exa.search.assert_not_called();exa.contents.assert_not_called()
            self.assertEqual(search.recover_publications(),[])
            self.assertEqual(ingest.call_count,1)


if __name__=='__main__':unittest.main()
