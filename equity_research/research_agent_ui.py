"""One-click, resumable company research and progress display."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import streamlit as st
from . import document_research as research

def render(db,root,tickers,key=None):
 research.initialize(db)
 st.markdown('**Run complete research**')
 st.caption('The agent discovers and reads originals, updates the searchable keyword/vector evidence base, answers targeted diligence, and models ten forecast periods for bear/base/bull plus no-improvement cases. It estimates the transition to future cash generation and the funding needed to reach it. Separate opportunity, downside and valuation analysts challenge the model and memo. Historical pitch-method summaries teach reasoning; they supply no issuer facts or target outcomes. Paid usage depends on actual documents, retrieval and review calls.')
 if st.button('Research selected stocks and write memos',disabled=not tickers,width='stretch',type='primary'):
  from .credentials import anthropic_key, research_key
  effective_key=key or anthropic_key()
  if not research_key():st.error('No research model: log in to Claude Code (`claude` then /login) or save an Anthropic API key in Research configuration.')
  else:
   ids=research.enqueue(db,tickers)
   research.launch(root,effective_key)  # one worker per company
   st.success(f'Queued {len(ids)} company job(s). Saved document notes are reused.')
 render_status(root,tickers)

def render_historical_test(key=None):
 """Replay a frozen source packet without invoking live source collection."""
 from . import historical_test
 repo=Path(__file__).resolve().parents[1]
 packets=repo/'outputs'/'historical-tests'/'packets'
 choices=historical_test.available_packets(packets)
 render_autonomous_history(key)
 with st.expander('Historical test mode'):
  st.caption('Replays frozen documents and a dated price. Release dates, financial rows and source checksums are checked before any model call. The API receives the cutoff in every research prompt; latent later knowledge cannot be eliminated completely.')
  if not choices:
   st.info('No frozen historical packets are saved yet.')
   return
  selected=st.selectbox('Replay',list(choices),key='historical_replay_selection')
  manifest=choices[selected]
  if not manifest.exists():
   st.warning('Frozen packet is missing: '+manifest.name)
   return
  try:
   _,_,_,audit=historical_test.prepare(manifest)
  except Exception as exc:
   st.error('Packet validation failed: '+str(exc))
   return
  run_root=historical_test.saved_run_root(repo/'outputs'/'historical-tests',audit)
  output_root=run_root.parent
  st.caption(f"{len(audit['documents'])} frozen sources · {audit['as_of']} end-of-day cutoff · "+('three DCF cases' if audit['valuation_ready'] else 'valuation not established'))
  independent=audit.get('research_profile')=='independent-v1'
  if independent:
   st.caption('Independent profile: fresh source notes and scenario assumptions; pitch examples and earlier replay results are excluded from model inputs. Source-selection provenance is recorded in the independent run protocol.')
  lead_file=repo/'outputs'/'historical-tests'/(audit['ticker'].replace('.','_')+'_'+audit['as_of']+('_independent' if independent else '')+'_search_leads.json')
  st.caption('Web search can find pricing, patient, reimbursement and cost sources. Results are unverified leads and may include later documents; only dated, hashed packet sources enter the replay.')
  if st.button('Find valuation source leads',key='discover_historical_sources'):
   from .credentials import anthropic_key, research_key
   effective_key=key or anthropic_key()
   if not research_key():st.error('No research model: log in to Claude Code or save an Anthropic API key in Research configuration.')
   else:
    env=os.environ.copy()
    if effective_key:env['ANTHROPIC_API_KEY']=effective_key
    with lead_file.with_suffix('.log').open('a') as log:
     subprocess.Popen([sys.executable,'-m','equity_research.web_discovery',audit['ticker'],
                       '--as-of',audit['as_of'],'--output',str(lead_file)]+(['--independent'] if independent else []),cwd=str(repo),env=env,
                      stdout=log,stderr=log,start_new_session=True)
    st.info('Source search started. Refresh this panel to download the lead register when it finishes.')
  if lead_file.exists():
   st.download_button('Download unverified source leads',lead_file.read_text(encoding='utf-8'),
                      lead_file.name,key='download_historical_leads')
  if st.button('Run historical replay',key='run_historical_replay'):
   from .credentials import anthropic_key, research_key
   effective_key=key or anthropic_key()
   if not research_key():st.error('No research model: log in to Claude Code or save an Anthropic API key in Research configuration.')
   else:
    output_root.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy()
    if effective_key:env['ANTHROPIC_API_KEY']=effective_key
    with (run_root.parent/(run_root.name+'.log')).open('a') as log:
     subprocess.Popen([sys.executable,'-m','equity_research.historical_test',str(manifest),
                       '--output-root',str(output_root)],cwd=str(repo),env=env,
                      stdout=log,stderr=log,start_new_session=True)
    st.success('Historical replay started. Progress appears below.')
  historical_status(run_root,audit['ticker'])


def render_autonomous_history(key=None):
 from . import autonomous_research as autonomous
 with st.expander('Autonomous historical research',expanded=True):
  st.caption('Enter only a ticker and information cutoff. The program discovers sources, makes its own numerical assumptions and produces bear/base/bull valuations. All estimates and their uncertainty are recorded.')
  yesterday=datetime.now(ZoneInfo('America/New_York')).date()-timedelta(days=1)
  with st.form('autonomous_historical_research'):
   ticker=st.text_input('Ticker to research',placeholder='OMER',key='autonomous_ticker')
   cutoff=st.date_input('Information cutoff',value=yesterday,max_value=yesterday,key='autonomous_cutoff')
   start=st.form_submit_button('Run autonomous research',type='primary',width='stretch')
  if start:
   try:
    from .improvement import ticker as normalize_ticker
    from .credentials import anthropic_key, research_key
    symbol=normalize_ticker(ticker)
    effective_key=key or anthropic_key()
    if not research_key():raise ValueError('Configure the research model first (Claude Code login or Anthropic API key).')
    stamp=datetime.now(ZoneInfo('UTC')).strftime('%Y%m%dT%H%M%S%fZ')
    root=autonomous.JOBS/(symbol.replace('.','_')+'_'+cutoff.isoformat()+'_autonomous_'+stamp)
    root.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy()
    if effective_key:env['ANTHROPIC_API_KEY']=effective_key
    with (root/'worker.log').open('a') as log:
     subprocess.Popen([sys.executable,'-m','equity_research.autonomous_research',symbol,'--as-of',cutoff.isoformat(),
        '--run-root',str(root)],cwd=str(autonomous.REPO),env=env,stdout=log,stderr=log,start_new_session=True)
    st.success('Autonomous research started. Progress and saved results appear below.')
   except Exception as exc:st.error(str(exc))
  autonomous_status(autonomous.JOBS)


@st.fragment(run_every=5)
def autonomous_status(jobs):
 paths=sorted(Path(jobs).glob('*/status.json'),key=lambda path:path.stat().st_mtime,reverse=True)[:5]
 for index,path in enumerate(paths):
  try:state=json.loads(path.read_text())
  except (OSError,ValueError):continue
  with st.expander(f"{state['ticker']} · {state['as_of']} · {state.get('job_status',state['stage'])}",expanded=index==0):
   if state.get('job_status')!='retry_needed':st.caption(state['message'])
   routing=path.parent/'web_research'/'state.json'
   if routing.exists():st.download_button('Download search routing audit',routing.read_text(),state['ticker']+'_search_routing.json',key='search_routing_'+path.parent.name)
   if state.get('job_status')=='complete':
    st.success('Autonomous research complete — numerical bear, base and bull cases saved.')
    memo=completed_memo(state.get('run_dir',''),state.get('updated_at','')) if state.get('research_profile')=='agentic-v3' else None
    if memo and memo.get('opportunity'):
     from .improvement_ui import report_text
     report_text('**'+memo['opportunity']['opportunity_type'].replace('_',' ').capitalize()+'** · '+memo['opportunity']['rationale'])
     st.caption('Downside protection: '+memo['opportunity']['downside_protection']+' under the modeled assumptions; investment judgment remains human.')
     market=memo['valuation'];cases=market['dcf']+[market['no_improvement_case']]
     if market.get('operating_dcf',{}).get('schema_version',2)<3:
      st.info('This saved run uses the earlier five-period model. Start a new research run to apply the ten-period forward cash-generation model; this historical result is retained.')
     else:
      st.dataframe([dict(Case=c['case'],First_positive_FCFF_year=str(c['first_positive_fcff_year']) if c['first_positive_fcff_year'] else 'Not reached within horizon',Indicative_funding_gap=c['indicative_funding_gap']) for c in cases],hide_index=True,alt='Future cash-generation timing and indicative funding gaps')
      st.caption('Funding gaps use cumulative operating FCFF deficits less reported cash, before interest, debt maturities and financing receipts; they are not an additional DCF deduction.')
     st.dataframe([dict(Case=c['case'],Value_per_share=f"{market['currency']} {c['value_per_share']:.2f}") for c in cases],hide_index=True,alt='Four historical DCF cases, including no improvement')
     from .memo_viewer_ui import render_charts
     render_charts(market,'autonomous_'+path.parent.name)
     st.dataframe([dict(Case=row['case'],Exit_year=row['exit_year'],Assumption_based_IRR=f"{row['annualized_irr']:.1%}" if row['annualized_irr'] is not None else 'Unavailable') for row in market['investment_returns']],hide_index=True,alt='Assumption-based holding-period returns for historical scenarios')
     st.download_button('Download complete research and analyst debate',json.dumps(memo,indent=2),state['ticker']+'_agentic_research.json',key='agentic_complete_'+path.parent.name)
    else:st.dataframe(state['cases'],hide_index=True,alt='Autonomously calculated bear, base and bull values per share')
    thesis=Path(state['thesis_file'])
    if thesis.is_file():
     text=thesis.read_text()
     st.download_button('Download autonomous thesis',text,state['ticker']+'_autonomous_thesis.md',key='autonomous_thesis_'+path.parent.name)
     with st.expander('Read autonomous thesis'):
      from .improvement_ui import report_text
      report_text(text)
    assumptions=path.parent/'autonomous_assumptions.json'
    if assumptions.exists():st.download_button('Download assumption register',assumptions.read_text(),state['ticker']+'_assumptions.json',key='autonomous_assumptions_'+path.parent.name)
   elif state.get('job_status')=='retry_needed':st.warning(state['message'])

@st.cache_data(ttl=60,max_entries=32)
def completed_memo(run_dir,updated_at):
 path=Path(run_dir)/'research.sqlite3'
 if not path.is_file():return None
 with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as db:
  row=db.execute('SELECT result FROM investment_memos ORDER BY created_at DESC LIMIT 1').fetchone()
 return json.loads(row[0]) if row else None

@st.fragment(run_every=5)
def historical_status(run_root,ticker):
 status_path=run_root/'status.json'
 db_path=run_root/'research.sqlite3'
 if db_path.exists():
  with closing(sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as db:
   db.row_factory=sqlite3.Row
   try:job=db.execute('SELECT * FROM document_research_jobs ORDER BY id DESC LIMIT 1').fetchone()
   except sqlite3.OperationalError:job=None
   if job:
    st.caption(f"{ticker} · {job['status']} · {job['message']}")
    st.progress(min((job['stage']+(job['done']/job['total'] if job['stage']==1 and job['total'] else 0))/4,1.0))
 if status_path.exists():
  report=json.loads(status_path.read_text(encoding='utf-8'))
  if report.get('job_status')=='complete':
   st.success('Historical memo complete.')
   if report.get('valuation_status')=='insufficient_evidence':
    st.warning('Independent research complete; valuation is not established. The memo records the missing evidence and does not provide a price target.')
  elif report.get('job_status'):st.warning(report.get('job_message') or report.get('reason') or report['job_status'])
  thesis=run_root/'thesis.md'
  if thesis.exists():
   text=thesis.read_text(encoding='utf-8')
   st.download_button('Download historical thesis',text,ticker+'_historical_thesis.md',key='historical_thesis_'+ticker)
   with st.expander('Read saved historical thesis',expanded=True):
    from .improvement_ui import report_text
    report_text(text)
  audit=run_root/'audit.json'
  if audit.exists():st.download_button('Download source audit',audit.read_text(encoding='utf-8'),ticker+'_historical_audit.json',key='historical_audit_'+ticker)

@st.fragment(run_every=5)
def render_status(root,tickers):
 # Connections belong to this refresh thread, never to an earlier Streamlit run.
 with closing(sqlite3.connect((Path(root)/'research.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as db:
  db.row_factory=sqlite3.Row
  for ticker in tickers:
   job=db.execute('SELECT * FROM document_research_jobs WHERE ticker=? ORDER BY id DESC LIMIT 1',(ticker,)).fetchone()
   if job:st.caption(f"{ticker} · {job['status']} · {job['message']}")
   if job:
    fraction=min((job['stage']+(job['done']/job['total'] if job['stage']==1 and job['total'] else 0))/4,1.0)
    st.progress(fraction,text=f"{ticker}: {job['done']}/{job['total']} documents read" if job['stage']==1 else f"{ticker}: stage {job['stage']}/4")
    warnings=json.loads(job['warnings']) if job['warnings'] else []
    if warnings and job['status'] in ('complete','retry_needed'):st.warning('; '.join(warnings[:3]))
   if job and job['status']=='running':
    if not research.worker_running(root):st.warning(ticker+': worker stopped; click Research selected stocks and write memos to resume.')
   if job:
    routing=Path(root)/'web_jobs'/str(job['id'])/'web_research'/'state.json'
    if routing.exists():st.download_button('Download '+ticker+' search routing audit',routing.read_text(),ticker+'_search_routing.json',key='live_routing_'+str(job['id']))
   path=Path(root)/'research_notes'/(ticker+'.md')
   if path.exists():st.download_button('Download '+ticker+' document notes',path.read_text(encoding='utf-8'),ticker+'_document_notes.md',key='notes_download_'+ticker)
