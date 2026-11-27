import json
import io
import tempfile
import unittest
from unittest.mock import patch

from equity_research import app, clinical_discovery, disclosures


class ClinicalDiscoveryTest(unittest.TestCase):
    def test_pubmed_original_study_is_saved_as_dated_excerpt(self):
        xml = b'''<PubmedArticleSet><PubmedArticle><MedlineCitation>
        <PMID>40300075</PMID><Article><ArticleTitle>Prospective TA-TMA screening</ArticleTitle>
        <Journal><JournalIssue><PubDate><Year>2025</Year><Month>Jul</Month><Day>31</Day></PubDate></JournalIssue><Title>Blood</Title></Journal>
        <Abstract><AbstractText>Severe TA-TMA incidence was 21.8 percent after active screening.</AbstractText></Abstract>
        <PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList>
        </Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1182/example</ArticleId></ArticleIdList></PubmedData>
        </PubmedArticle></PubmedArticleSet>'''
        def fetch(url, agent):
            if 'esearch.fcgi' in url:
                self.assertIn('2018', url)
                return json.dumps({'esearchresult':{'idlist':['40300075']}}).encode()
            return xml
        with tempfile.TemporaryDirectory() as tmp:
            db = app.connect(tmp)
            disclosures.initialize(db)
            try:
                items = clinical_discovery.collect(db,tmp,'OMER',
                    ['transplant associated thrombotic microangiopathy prospective severe incidence'],
                    fetcher=fetch)
                self.assertEqual(items[0]['published_at'],'2025-07-31')
                row = db.execute('SELECT scope,published_at,url FROM disclosures WHERE url=?',
                    ('https://pubmed.ncbi.nlm.nih.gov/40300075/',)).fetchone()
                self.assertEqual((row['scope'],row['published_at']),('excerpt','2025-07-31'))
            finally:
                db.close()

    def test_historical_search_cannot_fetch_live_abstracts(self):
        with self.assertRaisesRegex(ValueError,'frozen manifest'):
            clinical_discovery.collect(None,None,'OMER',['TA-TMA incidence'],cutoff='2026-06-01')

    def test_market_search_reads_original_instead_of_model_number(self):
        answer = json.dumps({'sources':[{'url':'https://example.org/price','title':'Drug price sheet','reason':'WAC'},
                                        {'url':'https://example.org/invented','title':'Not from the tool','reason':'?'}]})
        def api_fetch(prompt, max_uses):
            self.assertIn('YARTEMLEA',prompt)
            return answer,{'https://example.org/price'}
        with tempfile.TemporaryDirectory() as tmp:
            db=app.connect(tmp)
            disclosures.initialize(db)
            try:
                rows=clinical_discovery.collect_market_sources(db,tmp,'OMER','YARTEMLEA TA-TMA','YARTEMLEA',
                    api_fetcher=api_fetch,
                    document_fetcher=lambda url,agent:b'YARTEMLEA drug price sheet. Wholesale acquisition cost is $36,000 per vial.')
                self.assertEqual(rows[0]['status'],'ready')
                self.assertTrue(rows[0]['price_language_found'])
                self.assertEqual(rows[1]['status'],'rejected')
                saved=db.execute('SELECT published_at,scope FROM disclosures WHERE url=?',
                                 ('https://example.org/price',)).fetchone()
                self.assertIsNone(saved['published_at'])
                self.assertEqual(saved['scope'],'full_text')
            finally:
                db.close()


if __name__ == '__main__':
    unittest.main()
