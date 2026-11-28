"""Ask questions about researched companies; Claude answers only from their stored filings."""
import pandas as pd
import streamlit as st

from equity_research import demo

if not demo.ENABLED:  # the snapshot never loads retrieval, embeddings or the model client
    from equity_research import ask, llm, retrieval
    from equity_research.ui_common import open_db

st.caption('Questions are answered only from the filings and documents saved for each company. '
           'Every claim cites a passage, and each quote is checked against the stored text.')


def source_label(p):
    """Whose document a passage is (ask.source_label; recorded answers carry it precomputed)."""
    return p.get('source_label') or ask.source_label(p)


def show_answer(turn):
    with st.chat_message('assistant'):
        badge = {'answered': ('Answered from sources', 'green'), 'partial': ('Partly answered', 'orange'),
                 'not_in_sources': ('Not in the stored sources', 'gray')}.get(turn['coverage'], ('Answer', 'blue'))
        st.badge(badge[0], color=badge[1])
        st.markdown(turn['answer'].replace('$', r'\$'))
        cites = turn['citations']
        if cites:
            ok = sum(c['verified'] for c in cites)
            with st.expander(f'Citations ({ok}/{len(cites)} quotes verified)', icon=':material/format_quote:'):
                rows = [{'Passage': c['passage'], 'Verified': 'Yes' if c['verified'] else 'No',
                         'Quote': c['quote'],
                         'Company': (c['source'] or {}).get('ticker'),
                         'Whose document': source_label(c['source']) if c['source'] else None,
                         'Source': (c['source'] or {}).get('title'),
                         'Published': (c['source'] or {}).get('published_at'),
                         'Link': (c['source'] or {}).get('url')} for c in cites]
                st.dataframe(pd.DataFrame(rows), hide_index=True, alt='Citations with verification status',
                             column_config={'Quote': st.column_config.TextColumn(width='large'),
                                            'Link': st.column_config.LinkColumn(display_text='Open')})
        if turn['passages']:
            with st.expander(f"Passages searched ({len(turn['passages'])})", icon=':material/description:'):
                for p in turn['passages']:
                    st.caption(f"{p['label']} · {source_label(p)} · {p['title']} · {p['published_at'] or 'date unverified'}")
                    st.text(p['text'][:1500])


def recorded_answers():
    """Demo mode: recorded questions and answers, with their citations and searched passages."""
    demo.note()
    examples = demo.recorded_answers()
    if not examples:
        st.info('No recorded answers in this snapshot.', icon=':material/info:')
        return
    companies = sorted({t for e in examples for t in e['tickers']})
    chosen = st.multiselect('Companies', companies, placeholder='All recorded companies', key='ask_tickers')
    st.caption(f"{len(examples)} answer{'' if len(examples) == 1 else 's'} recorded from the running app on {examples[0].get('recorded_at', '?')} · "
               f"model: {examples[0].get('model') or 'Claude'} via Claude Code")
    for turn in examples:
        if chosen and not set(turn['tickers']) & set(chosen):
            continue
        with st.chat_message('user'):
            st.markdown(f"**{', '.join(turn['tickers'])}:** {turn['question']}")
        show_answer(turn)
    st.chat_input("Recorded examples only: this snapshot can't call Claude.", disabled=True, key='ask_input')


if demo.ENABLED:
    recorded_answers()
    st.stop()

if 'ask_history' not in st.session_state:
    st.session_state.ask_history = []

db, root = open_db()
try:
    indexed = ask.indexed_tickers(db)
    pending = ask.unindexed_tickers(db)
finally:
    db.close()

if not indexed:
    st.info('No company has a search index yet. Run research on a company, or build an index below.', icon=':material/info:')

with st.container(horizontal=True, vertical_alignment='bottom'):
    tickers = st.multiselect('Companies', [t for t, *_ in indexed], default=[t for t, *_ in indexed][:1],
                             key='ask_tickers', placeholder='Choose one or more researched companies',
                             help='Asking across several companies compares them from their own filings.')
    related = st.toggle('Include peer & industry sources', key='ask_related',
                        help="Off: only the company's own filings and announcements. On: also documents collected "
                             'as context (peers, former parent, regulators, macro), clearly labelled.')
    if st.button('New conversation', icon=':material/restart_alt:', key='ask_reset'):
        st.session_state.ask_history = []
        st.rerun()

st.caption(f"{len(indexed)} companies searchable · model: {llm.model()} via "
           f"{'Claude Code (subscription)' if llm.provider() == 'claude-code' else 'Anthropic API'}")


for turn in st.session_state.ask_history:
    with st.chat_message('user'):
        st.markdown(f"**{', '.join(turn['tickers'])}:** {turn['question']}")
    show_answer(turn)

question = st.chat_input('Ask about the selected companies, e.g. "What drove gross margin last year?"',
                         disabled=not tickers, key='ask_input')
if question:
    with st.chat_message('user'):
        st.markdown(f"**{', '.join(tickers)}:** {question}")
    try:
        with st.spinner('Searching the filings and asking Claude…'):
            db, root = open_db()
            try:
                result = ask.ask(db, root, tickers, question, history=st.session_state.ask_history,
                                 include_related=related)
            finally:
                db.close()
        turn = {**result, 'question': question, 'tickers': list(tickers)}
        st.session_state.ask_history.append(turn)
        show_answer(turn)
    except llm.LLMError as exc:
        st.error(f'Claude could not answer: {exc}', icon=':material/error:')
    except Exception as exc:  # retrieval or local embedding failure
        st.error(f'Search failed: {exc}', icon=':material/error:')

if pending:
    with st.expander(f'Make more companies searchable ({len(pending)} not indexed yet)', icon=':material/add:'):
        st.caption('Builds the local search index from documents already saved for the company. '
                   'Embeddings run on this computer (no API cost); large filers can take several minutes.')
        choice = st.selectbox('Company', pending, key='ask_index_choice')
        if st.button('Build search index', key='ask_index_button'):
            db, root = open_db()
            try:
                with st.spinner(f'Indexing {choice}…'):
                    retrieval.index(db, root, choice)
                st.success(f'{choice} is now searchable.')
                st.rerun()
            except Exception as exc:
                st.error(f'Indexing failed: {exc}')
            finally:
                db.close()
