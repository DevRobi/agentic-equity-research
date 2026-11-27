from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from equity_research import app,agentic_profile,agentic_valuation,disclosures,document_research as research
from equity_research import driver_dcf,improvement,investment_memo,research_committee,research_memory,research_portfolio,research_schedule,retrieval
from equity_research.research_evidence import eligible
from tests.test_autonomous_research import specification


def spec():
    value=specification();value['failure_case']=deepcopy(value['cases']['Bear'])
    value['failure_case']['annual_fixed_opex']=[200]*5
    value['failure_assumptions']=deepcopy(value['assumptions'])
    value['failure_basis']='No utilization improvement; existing operations remain.'
    assumptions=dict(money_unit='units',dividend_unit='units',metric='revenue',exit_multiple=3,
        exit_net_claims=10,exit_nonoperating_value=0,exit_share_multiplier=1.2,dividends_per_share=[0]*5,
        basis='Assumed future revenue multiple and funding.',uncertainty='Highly uncertain exit valuation.')
    value['return_assumptions']=dict(exit_year=2028,cases={name:deepcopy(assumptions) for name in ('Bear','Base','Bull','No improvement')})
    return value


def market():
    return dict(ticker='TEST',as_of='2026-06-01',price=10,price_date='2026-06-01',currency='USD',
        shares_outstanding=100,equity_bridge=30,cash=20,debt=50,market_cap=1000,
        shares_date='2026-05-01',balance_date='2026-03-31',balance_filed_at='2026-05-01',ratios={})


def complete_market():
    m=market();s=agentic_valuation.validate_spec(spec(),m,[],spec()['periods'])
    m.update(operating_dcf=s,dcf=driver_dcf.cases(m,s),no_improvement_case=agentic_valuation.no_improvement(m,s),research_profile='agentic-v3')
    m['investment_returns']=agentic_valuation.returns(m,s)
    return m


def embed(texts,root):
    vector=np.array([1,2,3],dtype='float32');vector/=np.linalg.norm(vector)
    return np.stack([vector for _ in texts])


class AgenticStrategyTests(unittest.TestCase):
    def test_default_strategy_teaches_method_and_does_not_import_user_backtest_targets(self):
        prompts=agentic_profile.prompts()
        self.assertIn('cheap',prompts['memo'])
        self.assertIn('No improvement',prompts['memo'])
        for name in ('NVR','Quilmes','Micron','Coherent'):self.assertIn(name,prompts['memo'])
        for target in ('38.43','2.90','5.45','59.0%','61.5%','$0.08'):self.assertNotIn(target,prompts['memo'])
        self.assertNotIn('No investor-pitch examples',prompts['memo'])

    def test_recommendations_and_pitches_are_excluded_without_excluding_filings(self):
        self.assertTrue(eligible('Annual report','https://issuer.example/report'))
        self.assertTrue(eligible('Clinical treatment recommendations','https://pubmed.ncbi.nlm.nih.gov/1/'))
        for title,url in [('Buy case','https://writer.substack.com/p/stock'),('Analyst ratings','https://example.com/a'),
                          ('Investment thesis','https://issuer.example/report'),('Report','https://example.com/price-target/TEST')]:
            self.assertFalse(eligible(title,url))

    def test_prompt_memory_is_bounded_while_original_notes_are_unchanged(self):
        notes=[dict(title='Report '+str(i),url='https://issuer.example/'+str(i),relation='company',published_at='2025-01-01',
            summary='Financial evidence. '*500,observations=[dict(note_id=str(i),kind='reported',statement='Cash and capacity. '*100)],limitations=[]) for i in range(100)]
        original=deepcopy(notes);context=research_memory.prompt_notes(notes,max_chars=20000)
        self.assertLessEqual(len(json.dumps(context,ensure_ascii=False)),20000)
        self.assertTrue(context);self.assertLess(len(context),len(notes));self.assertEqual(notes,original)

    def test_no_improvement_and_exit_cash_flows_reconcile_to_calculator(self):
        m=complete_market();s=m['operating_dcf']
        failure=m['no_improvement_case']
        self.assertEqual(failure['case'],'No improvement')
        self.assertLess(failure['forecast'][1]['ebit'],m['dcf'][0]['forecast'][1]['ebit'])
        row=m['investment_returns'][0]
        expected=(m['dcf'][0]['forecast'][2]['revenue']*3-10)/120
        self.assertAlmostEqual(row['exit_price'],expected)
        years=(date(2028,12,31)-date(2026,6,1)).days/365.25
        self.assertAlmostEqual(row['annualized_irr'],(expected/10)**(1/years)-1)
        self.assertEqual(row['cash_flows'][-1]['date'],'2028-12-31')
        exported=investment_memo.operating_model_markdown(m)
        self.assertIn('No improvement counterfactual',exported)
        self.assertIn('Holding-period return scenarios',exported)
        self.assertIn('Annualized shareholder IRR',exported)

    def test_missing_counterfactual_bad_return_units_and_nonfinite_inputs_are_rejected(self):
        m=market();s=spec();del s['failure_case']
        with self.assertRaisesRegex(ValueError,'failure_case'):agentic_valuation.validate_spec(s,m,[],s['periods'])
        s=spec();s['return_assumptions']['cases']['Base']['money_unit']='unknown'
        with self.assertRaisesRegex(ValueError,'money_unit'):agentic_valuation.validate_spec(s,m,[],s['periods'])
        s=spec();s['failure_case']['drivers'][0]['penetration'][0]=1.5
        with self.assertRaises(ValueError):agentic_valuation.validate_spec(s,m,[],s['periods'])
        s=spec();s['return_assumptions']['cases']['Base']['exit_net_claims']=float('nan')
        with self.assertRaises(ValueError):agentic_valuation.validate_spec(s,m,[],s['periods'])
        s=spec();s['return_assumptions']['cases']['Base']['money_unit']='millions'
        normalized=agentic_valuation.validate_spec(s,m,[],s['periods'])
        self.assertEqual(normalized['return_assumptions']['cases']['Base']['exit_net_claims'],10_000_000)

    def test_irr_includes_dividends_and_total_loss(self):
        flows=[dict(date='2025-01-01',amount=-10),dict(date='2026-01-01',amount=11)]
        self.assertAlmostEqual(agentic_valuation.xirr(flows),1.1**(365.25/365)-1)
        self.assertEqual(agentic_valuation.xirr([flows[0],dict(date='2026-01-01',amount=0)]),-1)
        with self.assertRaises(ValueError):agentic_valuation.xirr([flows[0],dict(date='2026-01-01',amount=-2)])

    def test_original_quote_validation_rejects_invented_support_and_unanswered_refs(self):
        passage=dict(note_id='R1',text='Customer qualification was completed in March 2025.')
        answer=dict(question='What changed?',status='answered',answer='Qualification completed.',note_ids=['R1'],citations=[dict(note_id='R1',quote=passage['text'])])
        research_memory.validate_answers(dict(answers=[answer]),['What changed?'],[passage],{'R1'})
        wrong=deepcopy(answer);wrong['citations'][0]['quote']='Capacity doubled and margins expanded.'
        checked=research_memory.validate_answers(dict(answers=[wrong]),['What changed?'],[passage],{'R1'})
        self.assertEqual(checked['answers'][0]['status'],'unresolved')
        self.assertEqual(checked['answers'][0]['citations'],[])
        self.assertNotIn('Capacity doubled',checked['answers'][0]['answer'])
        wrong=deepcopy(answer);wrong['status']='unresolved'
        with self.assertRaises(ValueError):research_memory.validate_answers(dict(answers=[wrong]),['What changed?'],[passage],{'R1'})

    def test_quote_repair_preserves_document_identity_and_withholds_ambiguous_claims(self):
        passages=[dict(note_id='R1',document_id='D1',text='Capital requirements remain stable.'),
                  dict(note_id='R2',document_id='D1',text='Customer qualification was completed.'),
                  dict(note_id='R3',document_id='D2',text='Customer qualification was completed.')]
        answer=dict(question='What changed?',status='partial',answer='Qualification completed.',note_ids=['R1'],
                    citations=[dict(note_id='R1',quote='Customer qualification was completed.')])
        checked=research_memory.validate_answers(dict(answers=[answer]),['What changed?'],passages,{'R1','R2','R3'})
        self.assertEqual(checked['answers'][0]['citations'][0]['note_id'],'R2')
        answer=dict(question='What changed?',status='partial',answer='Qualification completed.',note_ids=['Rwrong'],
                    citations=[dict(note_id='Rwrong',quote='Customer qualification was completed.')])
        checked=research_memory.validate_answers(dict(answers=[answer]),['What changed?'],passages,{'R1','R2','R3'})
        self.assertEqual(checked['answers'][0]['status'],'unresolved')
        self.assertEqual(research_memory.exact_span('Cash\n100','Cash | 100'),'Cash\n100')
        self.assertIsNone(research_memory.exact_span('Debt -100','Debt 100'))

    def test_historical_retrieval_excludes_undated_future_other_company_and_revoked_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            db=app.connect(folder);research.initialize(db)
            try:
                for ticker,day,url in [('TEST','2025-01-01','good'),('TEST',None,'undated'),('TEST','2027-01-01','future'),('OTHER','2025-01-01','other')]:
                    disclosures.ingest(db,folder,issuer_id=improvement.issuer(ticker),title='Capacity report',url='https://example.com/'+url,
                        published_at=day,raw=b'Customer qualification and production capacity changed materially.',allow_ai=True)
                retrieval.index(db,folder,'TEST',embed)
                hits=retrieval.search(db,folder,'TEST','capacity',as_of='2026-06-01',require_dated=True,include_related=True,embedder=embed)
                self.assertEqual([hit['metadata']['url'] for hit in hits],['https://example.com/good'])
                with db:db.execute('UPDATE disclosures SET llm_allowed=0 WHERE id=?',(hits[0]['document_id'],))
                self.assertEqual(retrieval.search(db,folder,'TEST','capacity',as_of='2026-06-01',require_dated=True,include_related=True,embedder=embed),[])
            finally:db.close()

    def test_three_analysts_have_separate_contexts(self):
        packets=[]
        def request(db,ticker,stage,packet,prompt,validator,tokens):
            packets.append(deepcopy(packet))
            return validator(dict(verdict='retain',arguments=[dict(statement='Assumption uncertainty remains.',note_ids=[])],feedback=[],unresolved=[]))
        with patch.object(research,'cached_output',side_effect=request):
            result=research_committee.review(None,'TEST','model',dict(as_of='2026-06-01'),{'cases':{}},{'N1'})
        self.assertEqual(len(result['roles']),3)
        self.assertEqual({p['analyst_role'] for p in packets},{'opportunity','downside','valuation'})
        self.assertTrue(all('committee' not in p and 'roles' not in p for p in packets))
        self.assertEqual([p['proposal'] for p in packets],[{'cases':{}}]*3)

    def test_reviewer_aliases_resolve_and_unverifiable_arguments_are_withheld(self):
        value=dict(verdict='revise',arguments=[dict(statement='Source-supported qualification.',note_ids=['E1']),
            dict(statement='An unsupported claim.',note_ids=['Nwrong'])],feedback=['Recheck the input.'],unresolved=[])
        checked=research_committee.validate_review(value,'opportunity',{'N123456789abc'},{'E1':'N123456789abc'})
        self.assertEqual(checked['arguments'][0]['note_ids'],['N123456789abc'])
        self.assertEqual(checked['withheld_argument_count'],1)
        self.assertEqual(len(checked['arguments']),1)
        self.assertIn('hypothesis',checked['feedback'][0])
        self.assertTrue(research_committee.one_edit('N123456789ab','N123456789abc'))
        self.assertFalse(research_committee.one_edit('N123','N999'))

    def test_rankings_keep_versions_and_do_not_claim_safe_downside_for_loss_case(self):
        m=complete_market()
        assessment=dict(opportunity_type='cheap_with_realization',rationale='Assumed cash realization.',value_capture='Customer value.',
            realization_path='Returns of excess cash.',capital_allocation='Owner alignment requires verification.',no_improvement_judgment='Uncertain.',
            downside_protection='conditional',evidence_score=3,realization_score=2,governance_score=2,falsifiers=['Cash is not distributed.'],note_ids=['N1'])
        research_portfolio.validate_assessment(assessment,{'N1'},m)
        unsafe=deepcopy(assessment);unsafe['downside_protection']='supported';bad=deepcopy(m);bad['no_improvement_case']['value_per_share']=0
        with self.assertRaisesRegex(ValueError,'below price'):research_portfolio.validate_assessment(unsafe,{'N1'},bad)
        with tempfile.TemporaryDirectory() as folder:
            db=app.connect(folder)
            try:
                memo=dict(title='First memo',research_profile='agentic-v3',as_of=m['as_of'],valuation=m,opportunity=assessment)
                first=research_portfolio.record(db,memo);self.assertEqual(first,research_portfolio.record(db,memo))
                memo['title']='Updated memo';research_portfolio.record(db,memo)
                self.assertEqual(db.execute('SELECT count(*) FROM research_versions').fetchone()[0],2)
                self.assertEqual(len(research_portfolio.ranked(db)),1)
            finally:db.close()

    def test_recurring_schedule_is_opt_in_deduplicated_and_recovers_expired_lease(self):
        with tempfile.TemporaryDirectory() as folder:
            db=app.connect(folder);now='2026-11-04T15:00:00+00:00';collected=[];queued=[]
            try:
                research_schedule.configure(db,['TEST'],7,False,now)
                self.assertEqual(research_schedule.run_due(db,folder,now,collector=collected.append,enqueue=queued.append),[])
                research_schedule.configure(db,['TEST'],7,True,now)
                first=research_schedule.run_due(db,folder,now,collector=collected.append,enqueue=queued.append)
                self.assertTrue(first[0]['collected']);self.assertTrue(first[0]['queued'])
                self.assertEqual(research_schedule.run_due(db,folder,now,collector=collected.append,enqueue=queued.append),[])
                self.assertEqual(queued,['TEST']);self.assertEqual(collected,['TEST'])
                with db:db.execute('UPDATE research_schedules SET next_collect=?,collect_lease_until=?',('2026-11-03T15:00:00+00:00','2026-11-04T14:00:00+00:00'))
                research_schedule.run_due(db,folder,now,collector=collected.append,enqueue=queued.append)
                self.assertEqual(collected,['TEST','TEST']);self.assertEqual(queued,['TEST'])
            finally:db.close()

    def test_new_live_job_runs_retrieval_three_memo_roles_ranking_and_versioning(self):
        with tempfile.TemporaryDirectory() as folder:
            db=app.connect(folder);research.initialize(db)
            disclosures.ingest(db,folder,issuer_id=improvement.issuer('TEST'),title='Operating evidence',url='https://issuer.example/report',
                published_at='2025-01-01',raw=b'Customer qualification completed. Production capacity doubled with stable capital requirements.',allow_ai=True)
            jid=research.enqueue(db,['TEST'])[0];stages=[];builds=[]
            real_prepare=research_memory.prepare
            def prepare(*args,**kwargs):return real_prepare(*args,**kwargs,embedder=embed)
            def reader(db,root,ticker,doc,jid,**kwargs):
                note=dict(document_id=doc['id'],title=doc['title'],url=doc['url'],published_at=doc['published_at'],relation='company',summary='Qualification and capacity.',
                    observations=[dict(note_id='N1',kind='reported',statement='Qualification completed.',support='Customer qualification completed.',page=None,evidence_status='verified_text')],questions=[],limitations=[])
                with db:db.execute('INSERT OR REPLACE INTO document_notes VALUES(?,?,?,?,?,?)',(doc['id'],research.VERSION,'complete',json.dumps(note),None,app.now()))
            def build(db,root,ticker,as_of,notes,**kwargs):
                builds.append(kwargs['finalize']);self.assertEqual(kwargs['research_profile'],'agentic-v3')
                m=complete_market();m['as_of']=as_of;m['price_date']=as_of;m['historical']=[dict(period_end='2025-12-31')]
                m['investment_returns']=agentic_valuation.returns(m,m['operating_dcf'])
                return m
            def model(db,ticker,stage,packet,prompt,validator,tokens):
                stages.append(stage)
                if stage=='agentic_diligence_plan':value=dict(questions=[])
                elif stage=='agentic_diligence':
                    passage=packet['retrieved_passages'][0]
                    value=dict(answers=[dict(question=q,status='partial',answer='The original reports qualification and capacity; other inputs remain uncertain.',
                        note_ids=[passage['note_id']],citations=[dict(note_id=passage['note_id'],quote=passage['text'])]) for q in packet['questions']],contradictions=[])
                elif stage=='synthesis':
                    value=dict(thesis='Potential capacity improvement.',valuation_drivers=[dict(driver=name,causal_chain='Qualification can enable demand.',dcf_levers='Utilization and cash.',multiple_logic='No rerating assumed.',counterevidence_or_unknown='Orders unproven.',note_ids=['N1']) for name in ('Capacity','Demand')],questions=[dict(question='What changed?',answer='Qualification.',note_ids=['N1'])])
                elif stage.startswith('committee_'):
                    value=dict(verdict='retain',arguments=[dict(statement='Qualification is reported.',note_ids=['N1'])],feedback=[],unresolved=[])
                elif stage=='opportunity_assessment':
                    value=dict(opportunity_type='material_improvement',rationale='Qualification precedes earnings.',value_capture='Capacity enables sales.',realization_path='Customer shipments.',capital_allocation='Capital needs remain uncertain.',no_improvement_judgment='Counterfactual is conditional.',
                        downside_protection='conditional',evidence_score=3,realization_score=2,governance_score=2,falsifiers=['Qualification does not convert to orders.'],note_ids=['N1'])
                else:
                    note_id=packet['diligence']['passages'][0]['note_id']
                    value=dict(title='Evidence-led TEST',sections=[dict(heading=h,body='Qualification is reported; material improvement remains conditional.',note_ids=[note_id]) for h in research.HEADINGS])
                return validator(value)
            try:
                with patch.object(research,'collect_sources',return_value=[]),patch.object(research,'discover_clinical_sources',return_value=[]),\
                     patch.object(research,'read_document',side_effect=reader),patch('equity_research.web_research.live_research',return_value=[]),\
                     patch.object(research_memory,'prepare',side_effect=prepare),patch('equity_research.autonomous_valuation.build',side_effect=build),\
                     patch.object(research,'cached_output',side_effect=model):research.run_job(db,folder,jid)
                job=db.execute('SELECT * FROM document_research_jobs WHERE id=?',(jid,)).fetchone()
                self.assertEqual(job['status'],'complete',job['message'])
                self.assertEqual(builds,[False,True])
                self.assertTrue(all('committee_memo_'+role in stages for role in research_committee.ROLES))
                memo=json.loads(db.execute("SELECT result FROM investment_memos WHERE ticker='TEST'").fetchone()[0])
                self.assertEqual(memo['research_profile'],'agentic-v3');self.assertTrue(any(key.startswith('R') for key in memo['source_index']))
                self.assertEqual(len(memo['review']['roles']),3)
                self.assertEqual(db.execute('SELECT count(*) FROM research_versions').fetchone()[0],1)
                self.assertEqual(len(research_portfolio.ranked(db)),1)
            finally:db.close()


if __name__=='__main__':unittest.main()
