import json
import streamlit as st
from . import research_sources as sources


def render(db,root,tickers,contact):
    if not tickers:return
    if st.session_state.get('source_company') not in tickers:
        st.session_state['source_company']=tickers[0]
    with st.expander('Source setup and coverage'):
        st.write('Manage official filing, IR, news, industry and uploaded sources here. The single research action discovers links, collects sources and processes documents automatically.')
        health=[r for t in tickers for r in sources.health(db,t)]
        st.caption(f'{len(tickers)} companies · {len(health)} registered sources. Retrieval success does not establish complete coverage.')
        st.dataframe(health,hide_index=True)
        target=st.selectbox('Source company',tickers,key='source_company')
        from . import free_news
        news_profile=free_news.profile(db,target)
        with st.form('free_news_profile'):
            st.markdown('**Free news and industry context**')
            aliases=st.text_area('Company names / aliases (one per line)',value='\n'.join(news_profile['aliases']),key='news_aliases_'+target)
            topics=st.text_area('Industry / product searches (one per line)',value='\n'.join(news_profile['topics']),key='news_topics_'+target,help='Search demand, adoption, capacity, regulation and bottlenecks. These need not mention the company. Up to six topics.')
            saved_news=st.form_submit_button('Save free discovery sources')
        if saved_news:
            try:
                free_news.save_profile(db,target,aliases.splitlines(),topics.splitlines())
                count=len(free_news.register(db,target))
                st.success(f'{count} free discovery sources registered for {target}.')
            except ValueError as exc:st.error(str(exc))
        st.caption('GDELT + Google News RSS search + company-filtered GlobeNewswire feed. No API key or model credits. These provide discovery leads, not a licensed full-text news archive. Existing official filings/IR sources remain the primary evidence.')
        st.caption('News collection attempts original article extraction during a research run. Blocked or paywalled pages stay as discovery leads.')
        from .international_filings import PROFILES
        if target in PROFILES:
            provider,portal,gap,routes=PROFILES[target]
            st.markdown(f'**Filing route: {provider}** · [Official portal]({portal})')
            st.caption(gap or 'Issuer-specific exchange disclosure collection. Bounded discovery; review retrieval failures below.')
            st.caption('Collection routes: '+', '.join(kind for kind,url in routes))
        with st.form('register_research_source'):
            kind=st.selectbox('Connector',sources.KINDS,help='index: discover linked documents on refresh. news_search: RSS search snippets, not full articles. sec: verified SEC CIK. document: official IR, customer/supplier, regulator, patent, procurement, technical or industry pages/PDFs. rss: RSS/Atom news. transcript/research: public document URL. fred: series ID. economic_csv: public CSV. valuation: Yahoo snapshot.')
            url=st.text_input('HTTPS URL / FRED series ID / SEC CIK',help='For valuation leave blank; the selected ticker is used.')
            relation=st.selectbox('Relationship',sources.RELATIONS)
            perspective=st.selectbox('Source perspective',['primary / official','management','independent analysis','long thesis','short thesis','unknown'])
            notes=st.text_area('Source notes',help='Publisher, potential conflicts, relevance, units/frequency for economic series, and relationships requiring verification.')
            published=st.text_input('Publication date (YYYY-MM-DD, optional)')
            save=st.form_submit_button('Save source')
        if save:
            try:
                sources.save(db,target,kind,url.strip(),relation,perspective,notes,published.strip() or None)
                st.success('Source saved.')
            except Exception as exc:st.error(str(exc))
        st.caption('Transcripts and research use public URLs or your uploaded files; no paid transcript/research subscription or paywall bypass is included. Add official presentation/product documentation, regulator decisions, tender awards or industry statistics where relevant.')
        registered=sources.sources(db,target)
        if registered:
            st.dataframe([{k:v for k,v in r.items() if k not in ('id','validation')} for r in registered],hide_index=True)
            rm=st.selectbox('Saved source to remove',[r['id'] for r in registered],format_func=lambda sid:next(r['kind']+' · '+r['url'] for r in registered if r['id']==sid))
            if st.button('Remove saved source'):
                with db:db.execute('DELETE FROM improvement_sources WHERE id=?',(rm,))
                st.rerun()
        with st.form('upload_research_document'):
            upload=st.file_uploader('Upload transcript / research / official document',type=['pdf','pptx','txt','html','csv'])
            ukind=st.selectbox('Uploaded document type',['transcript','research','document','economic_csv'])
            urel=st.selectbox('Uploaded document relationship',sources.RELATIONS)
            upers=st.selectbox('Uploaded document perspective',['primary / official','management','independent analysis','long thesis','short thesis','unknown'])
            udate=st.text_input('Uploaded publication date (optional)')
            unotes=st.text_area('Uploaded document notes / provenance')
            add=st.form_submit_button('Add uploaded evidence')
        if add and upload:
            try:
                source=dict(kind=ukind,relation=urel,perspective=upers,notes=unotes,url=upload.name)
                raw=upload.getvalue()
                from .app import archive
                archive(root,raw)
                if ukind=='economic_csv':raw=sources.economic_text(raw,source)
                result=sources.ingest(db,root,target,raw,upload.name,'',source,udate.strip() or None,'excerpt' if ukind=='economic_csv' else 'full_text')
                st.success('Evidence registered.');st.json(result)
            except Exception as exc:st.error(str(exc))
