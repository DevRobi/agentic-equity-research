"""Streamlit entry point for the pre-improvement research universe."""
import io
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
from . import improvement as research


def report_text(value):
    # Financial dollar amounts must never open Markdown/LaTeX math spans.
    st.markdown(re.sub(r'(?<!\\)\$',r'\\$',str(value)))

def report_list(label,items):
    st.markdown('**'+label+'**')
    if not items:st.caption('None reported.')
    for item in items:report_text('• '+str(item))

@st.cache_data(ttl=300,max_entries=32)
def memo_source_index(root,ticker,memo_created_at,note_ids):
    from .document_research import source_index
    with closing(sqlite3.connect((Path(root)/'research.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as db:
        rows=db.execute("SELECT dn.result FROM document_notes dn JOIN disclosures d ON d.id=dn.document_id WHERE d.issuer_id=? AND dn.version='document-notes-v1' AND dn.status='complete'",('IMPROVE:'+ticker,)).fetchall()
    return source_index([json.loads(row[0]) for row in rows],set(note_ids))

def render(db,root):
    research.initialize(db)
    st.subheader('Agentic fundamental research')
    st.write('Import a broad Capital IQ screen, then investigate material business improvement before it appears in earnings, or extreme cheapness with a credible path to value realization. Prefer underfollowed companies below USD 2B; larger companies remain eligible. Revenue and balance-sheet eligibility belong in your upstream screen; no high-growth or high-profitability gate is imposed here.')
    with st.expander('What the agent looks for'):
        st.write('Supercycles; operating inflections and narrowing losses; better unit economics; divestitures, spin-offs and restructuring; management and incentives; regulation; niche leadership and unique customer problems; share gains; product and recurring-revenue transitions; scaling constraints removed; capital efficiency; and commercialization of innovation.')
        st.write('Every thesis must connect today’s baseline to a conditional 2–3-year future state, with evidence, milestones, required capital, per-share effects and falsifiers. Early financial improvement can corroborate a thesis; a stock rerating alone does not qualify as business improvement.')
        st.write('For cheap securities, investigate normalized cash generation, governance, capital allocation and a concrete path for value to reach shareholders. Every researched idea includes a no-improvement counterfactual; downside protection must be demonstrated and cannot be guaranteed.')
    st.caption('Separate from both quality lists. Research priority is a subjective evidence score, not a probability of success or expected return.')
    with st.expander('Add test tickers or import screen results',expanded=not research.universe(db)):
        with st.form('improvement_tickers'):
            symbols=st.text_area('Test tickers',placeholder='MU, SNDK, WDC',help='Use exchange-qualified tickers for global companies. SEC auto-discovery needs a matching US listing; the initial global universe has registered exchange and official IR routes.')
            add=st.form_submit_button('Add to improvement universe')
        if add:
            try:
                rows=[{'ticker':x} for x in re.split(r'[,\s]+',symbols.strip()) if x]
                st.success(f'Added {research.save_universe(db,rows)} companies.')
            except Exception as exc:st.error(str(exc))
        upload=st.file_uploader('Capital IQ improvement screen',type=['xlsx','csv'],key='improvement_upload')
        if upload:
            try:
                if upload.name.lower().endswith('.xlsx'):
                    book=pd.ExcelFile(io.BytesIO(upload.getvalue()))
                    sheet=st.selectbox('Improvement worksheet',book.sheet_names)
                    frame=pd.read_excel(book,sheet_name=sheet)
                else:frame=pd.read_csv(io.BytesIO(upload.getvalue()))
                frame=frame.dropna(how='all');frame.columns=frame.columns.astype(str)
                st.dataframe(frame.head(5),hide_index=True)
                col=st.selectbox('Ticker column',list(frame.columns),key='improvement_ticker_col')
                name=st.selectbox('Company name column',['Not supplied']+list(frame.columns))
                if st.button('Import improvement universe'):
                    rows=[dict(ticker=str(r[col]),name=str(r[name]) if name!='Not supplied' and pd.notna(r[name]) else str(r[col]),origin=upload.name) for _,r in frame.iterrows() if pd.notna(r[col])]
                    st.success(f'Imported {research.save_universe(db,rows)} companies. Existing matching tickers updated.')
            except Exception as exc:st.error('Import failed: '+str(exc))
    with st.expander('Research configuration',expanded=False):
        from .credentials import anthropic_key, research_model, save_anthropic_key, exa_key, save_exa_key
        from . import llm
        def persist_api_key():
            value=st.session_state.get('improvement_api_key','').strip()
            if not value:return
            try:
                save_anthropic_key(value)
                st.session_state['improvement_api_key_saved']=True
                st.session_state['improvement_api_key_save_error']=False
                st.session_state['improvement_api_key']=''
            except Exception:
                st.session_state['improvement_api_key_save_error']=True
        st.caption('Model route: '+llm.describe()+'. With no Anthropic key, calls go through your logged-in Claude Code CLI (subscription, no API credits). Set EQUITY_RESEARCH_LLM_PROVIDER to force a route.')
        if anthropic_key():st.caption('Anthropic API key configured locally.')
        st.text_input('Anthropic API key (optional)',type='password',key='improvement_api_key',on_change=persist_api_key,help='Saved outside the project to the owner-only EquityResearch credentials file. Leave blank to use Claude Code.')
        def persist_exa_key():
            value=st.session_state.get('research_exa_key','').strip()
            if not value:return
            try:
                save_exa_key(value)
                st.session_state['research_exa_key']=''
                st.session_state['research_exa_saved']=True
                st.session_state['research_exa_error']=False
            except Exception:st.session_state['research_exa_error']=True
        st.text_input('Exa API key',type='password',key='research_exa_key',on_change=persist_exa_key,
            help='Saved outside the project with owner-only permissions. EXA_API_KEY overrides the saved value. Sent only to Exa.')
        if exa_key():st.caption('Exa configured. New research runs use it only for questions not resolved by the filings.')
        else:st.caption('Without Exa, Claude web search is the fallback.')
        if st.session_state.get('research_exa_error'):st.error('Could not save the Exa key locally. Check the credentials folder permissions.')
        if st.session_state.get('improvement_api_key_saved'):st.caption('API key saved locally.')
        if st.session_state.get('improvement_api_key_save_error'):
            st.error('Could not save the API key locally. Check permissions for the EquityResearch application-support folder.')
        effective_key=anthropic_key()
        saved_contact=db.execute("SELECT value FROM improvement_settings WHERE key='sec_contact'").fetchone()
        contact=st.text_input('SEC contact email',value=saved_contact[0] if saved_contact else os.environ.get('SEC_USER_AGENT',''),key='improvement_contact',help='Used only in the identifying User-Agent sent to source websites.')
        local_cap=os.environ.get('EQUITY_RESEARCH_MONTHLY_AI_CAP','0')
        st.caption('Model: '+research_model()+' · '+('Optional local estimated limit: $'+local_cap if float(local_cap)>0 else 'Local spending limit disabled.')+' Claude Code calls use your subscription; API calls are booked at Claude Haiku 5.5 prices ($0.10 / $0.50 per 1M tokens).')
    if '@' in contact:
        with db:db.execute("INSERT OR REPLACE INTO improvement_settings VALUES('sec_contact',?)",(contact,))
    from .research_agent_ui import render_historical_test
    render_historical_test(effective_key or None)
    rows=research.universe(db)
    if not rows:
        st.info('Add a small test universe to begin. No example companies have been inserted automatically.')
        return
    coverage_defaults=[r['ticker'] for r in rows]
    coverage_options=coverage_defaults
    coverage_selected=st.multiselect('Stocks to research',coverage_options,
        default=coverage_defaults,key='agentic_coverage_tickers')
    st.caption('The complete research run covers every selected stock. Saved evidence for unselected companies is retained.')
    from .research_sources_ui import render as render_sources
    render_sources(db,root,coverage_selected,contact)
    from . import investment_memo as memo
    memo.initialize(db)
    from .research_agent_ui import render as render_agent
    render_agent(db,root,coverage_selected,effective_key or None)
    from .research_workspace_ui import render as render_workspace
    render_workspace(db,root,coverage_selected,effective_key or None)
    with st.expander('Refresh dated valuation data',expanded=False):
        st.caption('Fetches current Yahoo Finance closing prices, annual statements and the latest available balance sheet. A refreshed panel is shown beside any saved memo; rerun research to incorporate it into the thesis prose.')
        from .document_research import market_snapshot
        for ticker in coverage_selected:
            if st.button('Refresh '+ticker+' market and financial data',key='valuation_refresh_'+ticker,width='stretch'):
                try:
                    with st.spinner('Fetching Yahoo Finance data for '+ticker+'…'):
                        snapshot=market_snapshot(db,ticker,refresh=True)
                    st.success(ticker+' snapshot saved for '+snapshot['price_date'])
                except Exception as exc:st.error(ticker+': '+str(exc))
    render_memos(root,coverage_selected)
    with st.expander('Remove from improvement universe'):
        removal=st.selectbox('Ticker to remove',[r['ticker'] for r in rows],key='memo_remove')
        if st.button('Remove ticker',key='memo_remove_button'):
            with db:db.execute('DELETE FROM improvement_universe WHERE ticker=?',(removal,))
            st.rerun()
    if not st.checkbox('Show legacy partial reports and extraction diagnostics',value=False):
        return
    active_calls=db.execute("SELECT count(*) FROM model_runs WHERE status='reserved'").fetchone()[0]
    if active_calls:st.info(f'{active_calls} model request(s) recorded as in progress. Saved reports below may be from earlier runs.')
    else:st.caption('No model requests currently running. Selecting companies does not start a run; use Run / continue research. Reports below are saved results.')
    st.markdown('**Evidence coverage**')
    if coverage_selected:
        st.dataframe(pd.DataFrame([dict(ticker=s,**research.coverage(db,s)) for s in coverage_selected]).drop(columns=['scope']),hide_index=True)
    else:
        st.caption('Select companies to show their evidence coverage.')
    attempts=[]
    for symbol in coverage_selected:
        last=db.execute('SELECT created_at,result FROM improvement_attempts WHERE ticker=? ORDER BY id DESC LIMIT 1',(symbol,)).fetchone()
        if last:
            outcome=json.loads(last['result'])
            attempts.append(dict(ticker=symbol,status=outcome['status'],message=outcome.get('message',''),last_run=last['created_at']))
    if attempts:
        st.markdown('**Latest research outcomes**')
        st.dataframe(attempts,hide_index=True)
    summaries=[r for r in research.reports(db) if r['ticker'] in set(coverage_selected)]
    if not summaries:
        st.info('Collect documents, then run research. No ranking is invented when evidence or API access is missing.')
    for r in sorted(summaries,key=lambda x:x['result']['priority'],reverse=True):
        report=r['result'];thesis=report['thesis'];review=report['review']
        with st.expander(f"{r['ticker']} · {report['priority']}/100 · {thesis['stage']} · {review['verdict']}"):
            st.caption('Saved '+datetime.fromisoformat(r['created_at']).astimezone(ZoneInfo('America/New_York')).strftime('%b %d, %Y at %I:%M %p %Z')+' · '+str(report['coverage']['read'])+'/'+str(report['coverage']['sections'])+' collected sections read at report time. Human review required.')
            cov=report['coverage']
            if not cov.get('complete'):
                st.warning(f"Preliminary report: {cov['read']:,} of {cov['sections']:,} collected sections read ({cov['read']/max(1,cov['sections']):.1%}). The score is a research-priority assessment from partial evidence.")
            report_text(thesis['thesis']);st.markdown('**Mechanism**');report_text(thesis['mechanism_chain'])
            report_text('Structural / cyclical: '+thesis['structural_vs_cyclical'])
            report_text('Market expectations: '+thesis['market_expectations'])
            report_text('Horizon: '+thesis['horizon'])
            if thesis.get('cases'):
                st.markdown('**Base, bull and downside cases**')
                for case,text in thesis['cases'].items():report_text(case.replace('_',' ').title()+': '+text)
                st.markdown('**Downside resilience — '+thesis['downside']['status']+'**')
                for field,value in thesis['downside'].items():
                    if field=='status':continue
                    if isinstance(value,str):report_text(field.replace('_',' ').capitalize()+': '+value)
                    elif field=='missing_evidence':report_list('Missing downside evidence',value)
                    elif value:
                        with st.expander('Downside evidence details'):st.json(value)
            st.markdown('**Evidence**')
            for claim in thesis['claims']:
                report_text(claim['statement'])
                for citation in claim['citations']:
                    st.text(citation['quote']);source=report['sources'].get(citation['chunk_id'],{})
                    if source.get('locator'):st.caption(source['locator'])
                    if source.get('url'):st.link_button(source.get('title','Source'),source['url'])
            st.markdown('**Independent challenge: upside and downside**');report_text(review['critique'])
            for item in review['counterevidence']:
                report_text(item['statement'])
                for c in item['citations']:
                    st.text(c['quote']);src=report['sources'].get(c['chunk_id'],{})
                    if src.get('url'):st.link_button(src.get('title','Source'),src['url'])
            report_list('Unsupported claims',review['unsupported_claims'])
            report_list('Risks',thesis['risks']);report_list('Falsifiers',thesis['falsifiers'])
            st.dataframe(pd.DataFrame(thesis['milestones']),hide_index=True)
            report_list('Research gaps',thesis['research_gaps']);report_list('Next checks',review['next_checks'])
            report_list('Next sources to investigate',thesis['next_sources'])
            with st.expander('Technical details: scores and coverage'):
                st.json(dict(scores=thesis['scores'],coverage=report['coverage'],omitted_observations=report['omitted_observations']))
            existing=db.execute('SELECT decision,notes FROM improvement_reviews WHERE report_id=?',(r['id'],)).fetchone()
            choices=['Watch','Shortlist','Reject']
            decision=st.selectbox('Your decision',choices,index=choices.index(existing['decision']) if existing else 0,key='decision_'+str(r['id']))
            notes=st.text_area('Your thesis notes',value=existing['notes'] if existing else '',key='notes_'+str(r['id']))
            if st.button('Save human review',key='review_'+str(r['id'])):
                from .app import now
                with db:db.execute('INSERT OR REPLACE INTO improvement_reviews VALUES(?,?,?,?)',(r['id'],decision,notes,now()))
                st.success('Review saved for this report version.')
            st.download_button('Download research JSON',json.dumps(report,indent=2),r['ticker']+'_improvement.json',key='report_'+str(r['id']))
    with st.expander('Remove from improvement universe'):
        remove=st.selectbox('Improvement ticker to remove',[r['ticker'] for r in rows])
        if st.button('Remove improvement ticker'):
            with db:db.execute('DELETE FROM improvement_universe WHERE ticker=?',(remove,))
            st.rerun()


@st.fragment(run_every=5)
def render_memos(root,tickers):
    from . import investment_memo as memo
    from .valuation_ui import render as render_valuation
    running=memo.worker_running(root)
    snapshot=memo.read_ui_snapshot(root,tickers)
    for ticker in tickers:
        state,saved=snapshot[ticker]
        if state and running:
            label=f"{ticker}: {state['message']} ({state['done']:,}/{state['total']:,} saved text sections processed)"
            if state['status'] in ('preparing','reading','synthesizing','reviewing') and not running:
                st.warning(ticker+': worker stopped. Resume to reuse completed batches.')
            elif state['status']=='retry_needed':st.warning(label)
            elif state['status']!='ready':st.caption(label)
            request=state.get('request')
            if request and request['status']=='waiting' and running:
                from datetime import timezone
                elapsed=max(0,int((datetime.now(timezone.utc)-datetime.fromisoformat(request['started_at'])).total_seconds()))
                st.caption(f"{ticker}: awaiting the research model ({request['stage']}) · {elapsed//60}m {elapsed%60}s. Completed batches are saved; other companies can continue.")
        if not saved:
            continue
        result=json.loads(saved['result'])
        with st.expander(ticker+' · '+result['title'],expanded=True):
            if result.get('version')=='document-notes-v1':
                st.caption('Memo as of '+result['as_of']+' · '+str(result['reading']['documents'])+'/'+str(result['reading']['total_documents'])+' substantive documents read individually. Unread sources and visual-only numbers are noted in the saved research record.')
            else:
                st.caption('Memo as of '+result['as_of']+' · '+str(result['reading']['documents'])+(' documents represented in selected evidence. This is not exhaustive coverage.' if result.get('version')=='retrieval-v1' else ' saved documents processed. Missing sources or unverified visuals may still limit conclusions.'))
            with closing(sqlite3.connect((Path(root)/'research.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as valuation_db:
                latest=valuation_db.execute('SELECT payload,collected_at FROM valuation_snapshots WHERE ticker=?',(ticker,)).fetchone() if result.get('version')=='document-notes-v1' else None
                pending=valuation_db.execute("""SELECT d.title,d.url FROM disclosures d LEFT JOIN document_notes n ON n.document_id=d.id AND n.version='document-notes-v1' AND n.status='complete' WHERE d.issuer_id=? AND d.llm_allowed=1 AND d.scope!='snippet' AND (n.document_id IS NULL OR n.updated_at>?) ORDER BY d.published_at DESC LIMIT 5""",('IMPROVE:'+ticker,saved['created_at'])).fetchall() if result.get('version')=='document-notes-v1' else []
            market=json.loads(latest[0]) if latest else result.get('valuation')
            if pending:
                st.warning(f'{len(pending)} recent or unread source document(s) are not yet incorporated into this saved thesis. Rerun research to update it.')
                for title,url in pending:
                    if url:st.link_button(title[:90],url)
            if market:
                with st.expander('Financial model, ratios and charts',expanded=True):
                    if latest and market.get('retrieved_at')!=(result.get('valuation') or {}).get('retrieved_at'):
                        st.info('Market data were refreshed after this memo was written. Rerun research to update the thesis prose.')
                    render_valuation(market,ticker)
            source_index=result.get('source_index') or {}
            if not source_index and result.get('version')=='document-notes-v1':
                ids=tuple(sorted({key for section in result['sections'] for key in section.get('note_ids',[])}))
                source_index=memo_source_index(str(root),ticker,saved['created_at'],ids)
            if source_index:
                counts={status:sum(item.get('evidence_status')==status for item in source_index.values()) for status in ('verified_text','visual_needs_check','text_not_verified','unlocated')}
                st.caption('Cited source-note status: '+', '.join(f'{count} {status.replace("_"," ")}' for status,count in counts.items() if count))
            from .document_research import clean_note_markers
            for section in result['sections']:
                st.markdown('### '+section['heading']);report_text(clean_note_markers(section['body']))
                if source_index and section.get('note_ids'):
                    with st.expander('Evidence for this section'):
                        evidence=[]
                        for note_id in section['note_ids']:
                            item=source_index.get(note_id)
                            if item:
                                evidence.append({'Note':note_id,'Status':item.get('evidence_status'),
                                    'Date':item.get('published_at'),'Source':item.get('title'),
                                    'Page':item.get('page'),'Observation':item.get('statement'),
                                    'URL':item.get('url')})
                        st.dataframe(evidence,hide_index=True,alt='Source notes and verification status supporting '+section['heading'])
            export={**result,'valuation':market,'source_index':source_index}
            st.download_button('Download investment thesis',memo.markdown(export),ticker+'_investment_memo.md',key='memo_download_'+ticker)
            from .memo_report import render_html
            st.download_button('Download one-page HTML memo',render_html(export,ticker),ticker+'_investment_memo.html','text/html',key='memo_html_'+ticker)
