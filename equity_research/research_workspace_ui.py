"""Ranked ideas, exact-source search, version history and opt-in updates."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st
from . import research_portfolio as portfolio,research_schedule as schedule,retrieval


def render(db,root,tickers,key=None):
    portfolio.initialize(db);schedule.initialize(db)
    st.markdown('**Research priorities**')
    st.caption('Two paths: material business improvement before earnings, or extreme cheapness with credible value realization. Preference: underfollowed companies below USD 2B; a larger company can still qualify. Investment acceptance, sizing and execution remain yours.')
    ranked=portfolio.ranked(db)
    if ranked:
        rows=[]
        for item in ranked:
            rows.append({'Ticker':item['ticker'],'Opportunity':item['opportunity_type'].replace('_',' '),
                'Priority / 100':item['research_priority'],'Base upside':f"{item['base_upside']:+.1%}",
                'Bull upside':f"{item['bull_upside']:+.1%}",'Bear downside':f"{item['bear_downside']:+.1%}",
                'No-improvement gap':f"{item['no_improvement_gap']:+.1%}",
                'No-improvement IRR':f"{item['scenario_irrs']['No improvement']:.1%}" if item['scenario_irrs']['No improvement'] is not None else 'Unavailable',
                'Failure resilience':'Supported under assumptions' if item.get('failure_resilience_demonstrated') else 'Not demonstrated',
                'Downside protection':item['downside_protection'],'As of':item['as_of']})
        st.dataframe(rows,hide_index=True,alt='Research ideas ranked by evidence, realization, governance and scenario valuations')
        st.caption(ranked[0]['score_basis'])
        st.download_button('Download ranked research',json.dumps(ranked,indent=2),'research_priorities.json')
    else:st.info('Current-universe rankings appear after an agentic live research run. Historical investigations are listed above with their own cutoffs; earlier memos remain available below.')
    with st.expander('Search saved source documents'):
        retrieval.initialize(db)
        with st.form('agentic_evidence_search'):
            ticker=st.selectbox('Company to search',tickers,key='agentic_search_ticker',index=0 if tickers else None)
            query=st.text_input('Question or search terms',placeholder='Customer demand, working capital, debt maturity…')
            run=st.form_submit_button('Search original passages',disabled=not tickers)
        if run and query.strip() and ticker:
            try:
                with st.spinner('Searching saved evidence…'):
                    hits=retrieval.search(db,root,ticker,query,limit=8,include_related=True,primary_only=True)
                if not hits:st.info('No matching indexed passages. New agentic research jobs update the index automatically. A search miss does not prove the fact is absent.')
                for hit in hits:
                    meta=hit['metadata'];st.caption(f"{meta['title']} · {meta.get('published_at') or 'Date unverified'} · {meta['relation']} · {hit['retrieval']}")
                    st.text(hit['text'])
                    st.link_button('Open original source',meta['url'])
            except Exception as exc:st.error('Source search failed: '+str(exc))
    with st.expander('Saved research versions and human decisions'):
        db.execute('CREATE TABLE IF NOT EXISTS research_human_decisions(version_id TEXT PRIMARY KEY,decision TEXT,notes TEXT,updated_at TEXT)')
        versions=db.execute('SELECT id,ticker,as_of,created_at FROM research_versions ORDER BY created_at DESC LIMIT 200').fetchall()
        if versions:
            selected=st.selectbox('Saved version',[row['id'] for row in versions],format_func=lambda value:next(f"{row['ticker']} · cutoff {row['as_of']} · saved {row['created_at'][:19]} UTC" for row in versions if row['id']==value))
            row=db.execute('SELECT payload FROM research_versions WHERE id=?',(selected,)).fetchone()
            st.download_button('Download version and analyst debate',row['payload'],'research_'+selected[:12]+'.json')
            previous=db.execute('SELECT decision,notes FROM research_human_decisions WHERE version_id=?',(selected,)).fetchone()
            choices=['Watch','Shortlist','Accept thesis','Reject']
            with st.form('agentic_human_decision'):
                decision=st.selectbox('Your investment judgment',choices,index=choices.index(previous['decision']) if previous else 0)
                notes=st.text_area('Your validation and follow-up notes',value=previous['notes'] if previous else '')
                save=st.form_submit_button('Save human review')
            if save:
                from .app import now
                with db:db.execute('INSERT OR REPLACE INTO research_human_decisions VALUES(?,?,?,?)',(selected,decision,notes,now()))
                st.success('Human review saved for this exact research version.')
        else:st.caption('Each new agentic memo is retained as a separate version.')
    with st.expander('Recurring research updates'):
        st.caption('Daily source collection, local indexing and paid reading of new documents; full research every week, two weeks or 30 days for the selected companies. Enabling starts a local background worker and authorizes paid research calls. The computer must remain running; updates resume when the app reopens.')
        with st.form('agentic_recurring_updates'):
            cadence=st.selectbox('Full research interval',[7,14,30],format_func=lambda days:{7:'Weekly',14:'Every two weeks',30:'Every 30 days'}[days])
            existing={row['ticker']:row['enabled'] for row in db.execute('SELECT ticker,enabled FROM research_schedules')}
            enabled=st.checkbox('Enable recurring updates for selected companies',value=bool(tickers and all(existing.get(ticker) for ticker in tickers)))
            apply=st.form_submit_button('Save update schedule',disabled=not tickers)
        if apply:
            from .credentials import research_key
            if enabled and not research_key():st.error('Configure the research model (Claude Code login or Anthropic API key) before enabling updates.')
            else:
                schedule.configure(db,tickers,cadence,enabled)
                if enabled and not schedule.running(root):schedule.launch(root,key)
                st.success('Update schedule saved.' if enabled else 'Recurring updates disabled for selected companies.')
        scheduled=db.execute('SELECT ticker,enabled,research_days,next_collect,next_research,last_error FROM research_schedules ORDER BY ticker').fetchall()
        if scheduled:
            def local(value):return datetime.fromisoformat(value).astimezone(ZoneInfo('America/New_York')).strftime('%Y-%m-%d %H:%M %Z')
            st.dataframe([dict(ticker=r['ticker'],enabled=bool(r['enabled']),research_days=r['research_days'],next_collection=local(r['next_collect']),next_research=local(r['next_research']),last_error=r['last_error']) for r in scheduled],hide_index=True,alt='Recurring research schedule and source collection status')
        if db.execute('SELECT 1 FROM research_schedules WHERE enabled=1 LIMIT 1').fetchone() and not schedule.running(root):schedule.launch(root,key)
