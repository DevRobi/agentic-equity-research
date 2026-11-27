import io
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from urllib.error import HTTPError

from equity_research import app,disclosures,document_research as research,driver_dcf,improvement,web_research as web


def original(day='2026-05-01',modified=None):
    metadata={'@type':'Article','datePublished':day}
    if modified:metadata['dateModified']=modified
    return ('<html><script type="application/ld+json">'+json.dumps(metadata)+
            '</script><body>'+('Reported observations and financial definitions from an original document. '*5)+'</body></html>').encode()


def envelope(urls,leads):
    """What llm.web_search returns: the model's JSON answer and the URLs the search tool returned."""
    return json.dumps(dict(sources=leads,unresolved=['Net price remains uncertain.'])),set(urls)


def response(answer):return answer


class WebResearchTests(unittest.TestCase):
    def setUp(self):
        self.exa_disabled=patch.object(web,'exa_key',return_value=None);self.exa_disabled.start()

    def tearDown(self):self.exa_disabled.stop()

    def test_original_metadata_overrides_search_date_but_rejects_future_and_modified_pages(self):
        raw=original()
        day,basis=web.original_date(raw,'Body','2026-04-01','2026-06-01')
        self.assertEqual(day,'2026-05-01')
        self.assertIn('metadata',basis)
        for raw in (original('2026-06-02'),original(modified='2026-08-01')):
            with self.assertRaisesRegex(ValueError,'after cutoff'):web.original_date(raw,'Body',None,'2026-06-01')
        undated=b'<html><body>Prior year 2025 results were restated on 2026-05-01.</body></html>'
        with self.assertRaisesRegex(ValueError,'No verified'):web.original_date(undated,'Prior year 2025 results were restated on 2026-05-01.','2026-05-01','2026-06-01')
        self.assertIsNone(web.original_date(undated,'Body',None,'2026-06-01',False)[0])
        self.assertEqual(web.original_date(b'%PDF','May 1, 2026\nAnnual release','2026-05-01','2026-06-01')[0],'2026-05-01')

    def test_only_consulted_downloaded_originals_enter_evidence_and_resume_deduplicates(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(web.llm,'available',return_value=True):
            good='https://issuer.example/report'
            fake='https://issuer.example/invented'
            leads=[dict(url=good+'?utm_source=search',title='Release',published_at='2026-04-30'),dict(url=fake)]
            api=Mock(return_value=response(envelope([good],leads)))
            fetch=Mock(return_value=original());saved=[]
            search=web.Search(folder,'TEST','2026-06-01',lambda raw,s:saved.append((raw,s)),fetcher=fetch,api_fetcher=api)
            result=search.run([dict(query='issuer reported revenue',question='What is reported?',allowed_domains=['issuer.example'])])
            self.assertEqual(len(result),1);self.assertEqual(saved[0][0],original())
            self.assertEqual(saved[0][1]['published_at'],'2026-05-01')
            fetch.assert_called_once_with(good,'EquityResearch original-source web research')
            self.assertEqual(api.call_args.kwargs['allowed_domains'],['issuer.example'])
            self.assertIn('not present',search.state['attempts'][0]['rejected'][0]['reason'])
            resumed=web.Search(folder,'TEST','2026-06-01',Mock(),fetcher=fetch,api_fetcher=Mock(side_effect=AssertionError('Repeated search')))
            resumed.run([dict(query='issuer reported revenue',question='What is reported?',allowed_domains=['issuer.example'])])
            self.assertEqual(resumed.state['calls'],1)
            self.assertTrue(list((Path(folder)/'web_research').glob('*.response.json')))

    def test_empty_results_are_logged_and_persisted_budget_bounds_new_queries(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(web.llm,'available',return_value=True):
            api=Mock(side_effect=lambda *a,**k:response(envelope([],[])))
            search=web.Search(folder,'TEST','2026-06-01',Mock(),api_fetcher=api)
            search.run(['question '+str(i) for i in range(20)])
            self.assertEqual(api.call_count,web.MAX_SEARCHES)
            self.assertEqual(len(search.state['attempts']),web.MAX_SEARCHES)
            self.assertIn('Net price',search.state['attempts'][0]['unresolved'][0])
            resumed=web.Search(folder,'TEST','2026-06-01',Mock(),api_fetcher=api)
            resumed.run(['another question']);self.assertEqual(api.call_count,web.MAX_SEARCHES)

    def test_authentication_failure_is_logged_and_raised(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(web.llm,'available',return_value=True):
            failure=web.llm.LLMError('Anthropic API error (HTTP 401).','auth')
            search=web.Search(folder,'TEST','2026-06-01',Mock(),api_fetcher=Mock(side_effect=failure))
            with self.assertRaises(web.llm.LLMError):search.run(['question'])
            self.assertIn('401',search.state['attempts'][0]['error'])

    @patch.object(web,'REQUIRED_PURPOSES',())  # the reading loop, not the mandatory comparable searches
    def test_failed_original_is_supplied_to_next_plan_and_valuation_can_trigger_new_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            db=app.connect(folder)
            try:
                research.initialize(db)
                search=web.Search(folder,'TEST','2026-06-01',Mock())
                packets=[];reads=[];notes=[]
                def plan(db,ticker,stage,packet,prompt,validator,tokens):
                    packets.append(packet)
                    return validator(dict(queries=[dict(query='follow '+stage,question='Cash or pricing?',allowed_domains=[])],unresolved=['Financing'],stop_reason=''))
                def run(queries,context):
                    search.state['calls']+=1
                    search.state['attempts'].append(dict(query=queries[0]['query'],rejected=[dict(url='https://issuer.example/blocked',reason='403 forbidden')]))
                    return [dict(url='https://issuer.example/new')]
                def read():
                    reads.append(True);notes.append(dict(title='New evidence',url='https://issuer.example/new',summary='A new observation.',observations=[]))
                with patch.object(research,'cached_output',side_effect=plan),patch.object(research,'notes_packet',side_effect=lambda *a:notes.copy()),patch.object(search,'run',side_effect=run):
                    web.enrich(db,folder,'TEST','2026-06-01',search,read)
                    self.assertEqual(len(reads),2)
                    self.assertEqual(packets[1]['attempted_searches'][0]['rejected'][0]['reason'],'403 forbidden')
                    self.assertEqual(len(packets[1]['notes']),1)
                    preliminary=dict(operating_dcf=dict(assumptions=[dict(parameter='Net price',uncertainty='Low confidence')]))
                    web.enrich(db,folder,'TEST','2026-06-01',search,read,phase='valuation',market=preliminary,rounds=1)
                    self.assertEqual(packets[-1]['preliminary_valuation'],preliminary)
                    calls=len(packets)
                    web.enrich(db,folder,'TEST','2026-06-01',search,read)
                    self.assertEqual(len(packets),calls)
            finally:db.close()

    def test_url_and_domain_validation(self):
        self.assertEqual(web.canonical_url('https://issuer.example/a?utm_source=x&id=1#top'),'https://issuer.example/a?id=1')
        for url in ('https://writer.substack.com/p/pitch','http://issuer.example/a','https://user:pass@issuer.example/a'):
            self.assertEqual(web.canonical_url(url),'')
        with self.assertRaisesRegex(ValueError,'bare hostnames'):
            web.validate_plan(dict(queries=[dict(query='test',question='test',allowed_domains=['https://example.com/path'])]),2)

    @patch.object(web,'REQUIRED_PURPOSES',())  # the reading loop, not the mandatory comparable searches
    def test_live_loop_reads_original_and_valuation_followup_reads_new_evidence(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(web.llm,'available',return_value=True):
            db=app.connect(folder);research.initialize(db)
            cls=web.Search;api_calls=[];read_urls=[]
            def api(request,**kwargs):
                api_calls.append(request)
                url='https://issuer.example/'+str(len(api_calls))
                return response(envelope([url],[dict(url=url,title='Original '+str(len(api_calls)),published_at='2026-05-01')]))
            def search_factory(*args,**kwargs):
                return cls(*args,**kwargs,api_fetcher=api,fetcher=lambda url,agent:original()+url.encode())
            def planner(db,ticker,stage,packet,prompt,validator,tokens):
                queries=[] if packet['round']==2 else [dict(query=packet['phase']+' cash flow',question='Cash flow?',allowed_domains=[])]
                return validator(dict(queries=queries,unresolved=[],stop_reason='Enough for now'))
            def reader(db,root,ticker,doc,jid,**kwargs):
                read_urls.append(doc['url'])
                self.assertEqual((Path(root)/'originals'/doc['raw_hash']).read_bytes(),original()+doc['url'].encode())
                note=dict(document_id=doc['id'],title=doc['title'],url=doc['url'],published_at=doc['published_at'],
                    relation='industry',summary='Downloaded original was read.',observations=[],questions=[],limitations=[])
                with db:db.execute('INSERT OR REPLACE INTO document_notes VALUES(?,?,?,?,?,?)',(doc['id'],research.VERSION,'complete',json.dumps(note),None,app.now()))
            try:
                with patch.object(web,'Search',side_effect=search_factory),patch.object(research,'cached_output',side_effect=planner),patch.object(research,'read_document',side_effect=reader):
                    first=web.live_research(db,folder,'TEST',1,'neutral reader',lambda message:None)
                    second=web.live_research(db,folder,'TEST',1,'neutral reader',lambda message:None,market={'dcf':[{'case':'Base','value_per_share':10}]})
                self.assertEqual(len(first),1);self.assertEqual(len(second),1)
                self.assertEqual(read_urls,['https://issuer.example/1','https://issuer.example/2'])
                self.assertEqual(len(research.notes_packet(db,'TEST')),2)
            finally:db.close()

    def test_complete_live_job_saves_rebuilt_valuation_and_memo_from_followup_notes(self):
        from tests.test_autonomous_research import specification
        with tempfile.TemporaryDirectory() as folder:
            db=app.connect(folder);research.initialize(db)
            def add(url):
                return disclosures.ingest(db,folder,issuer_id=improvement.issuer('TEST'),raw=original()+url.encode(),
                    title='Reported evidence',url=url,published_at='2026-05-01',allow_ai=True)
            add('https://issuer.example/initial')
            jid=research.enqueue(db,['TEST'],profile='autonomous-v2')[0]
            def reader(db,root,ticker,doc,jid,**kwargs):
                note=dict(document_id=doc['id'],title=doc['title'],url=doc['url'],published_at=doc['published_at'],
                    relation='company',summary='Financial evidence.',observations=[dict(note_id=doc['id'],statement='Reported evidence',
                    kind='reported',support='Reported evidence',page=None,evidence_status='verified_text')],questions=[],limitations=[])
                with db:db.execute('INSERT OR REPLACE INTO document_notes VALUES(?,?,?,?,?,?)',(doc['id'],research.VERSION,'complete',json.dumps(note),None,app.now()))
            def followup(db,root,ticker,jid,read_prompt,progress,market=None):
                if market is None:return []
                added=add('https://issuer.example/followup')
                doc=next(d for d in research.documents(db,ticker) if d['id']==added['document_id'])
                reader(db,root,ticker,doc,jid)
                return [dict(url=doc['url'])]
            inputs=[]
            def build(db,root,ticker,cutoff,notes,**kwargs):
                inputs.append(deepcopy(notes))
                spec=specification()
                for case in spec['cases'].values():case['drivers'][0]['net_revenue_per_unit']=[100*len(notes)]*5
                market=dict(price=10,price_date=cutoff,currency='USD',historical=[dict(period_end='2026-03-31')],
                    shares_outstanding=100,equity_bridge=30,research_profile='autonomous-v2',operating_dcf=spec)
                market['dcf']=driver_dcf.cases(market,spec)
                return market
            def model(db,ticker,stage,packet,prompt,validator,tokens):
                if stage=='synthesis':return dict(thesis='Supported thesis')
                if stage=='review':return dict(feedback=[])
                ids=[obs['note_id'] for n in packet['notes'] for obs in n['observations']]
                return dict(title='Final memo',sections=[dict(heading=h,body='Supported analysis',note_ids=ids) for h in research.HEADINGS])
            try:
                with patch.object(research,'collect_sources',return_value=[]),patch.object(research,'discover_clinical_sources',return_value=[]),\
                     patch.object(research,'read_document',side_effect=reader),patch.object(web,'live_research',side_effect=followup),\
                     patch('equity_research.autonomous_valuation.build',side_effect=build),patch.object(research,'cached_output',side_effect=model),\
                     patch.object(research,'market_snapshot',side_effect=AssertionError('Autonomous job must use its dated quote')):
                    research.run_job(db,folder,jid)
                job=db.execute('SELECT * FROM document_research_jobs WHERE id=?',(jid,)).fetchone()
                self.assertEqual(job['status'],'complete',job['message'])
                self.assertEqual([len(notes) for notes in inputs],[1,2])
                memo=json.loads(db.execute("SELECT result FROM investment_memos WHERE ticker='TEST'").fetchone()[0])
                self.assertEqual(memo['reading']['documents'],2)
                self.assertEqual(len(memo['source_index']),2)
                expected=build(db,folder,'TEST','2026-06-01',inputs[-1])['dcf'][1]['value_per_share']
                self.assertEqual(memo['valuation']['dcf'][1]['value_per_share'],expected)
                stored=json.loads(db.execute("SELECT payload FROM valuation_snapshots WHERE ticker='TEST'").fetchone()[0])
                self.assertEqual(stored['dcf'],memo['valuation']['dcf'])
            finally:db.close()


if __name__=='__main__':unittest.main()
