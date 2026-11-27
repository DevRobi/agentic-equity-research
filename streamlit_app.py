"""Agentic Equity Research: research a list of stocks; ask their filings; primary screeners (incl. the quality screen); alternative screeners."""
import streamlit as st

from equity_research import demo

st.set_page_config(page_title='Agentic Equity Research', page_icon=':material/query_stats:', layout='wide')

# The static snapshot (demo mode) opens on Results, since research cannot run there.
PAGES = {
    'research': st.Page('app_pages/research.py', title='Research', icon=':material/travel_explore:', default=not demo.ENABLED),
    'results': st.Page('app_pages/results.py', title='Results', icon=':material/table_chart:', default=demo.ENABLED),
    'ask': st.Page('app_pages/ask.py', title='Ask the filings', icon=':material/forum:'),
    'primary_screeners': st.Page('app_pages/primary_screeners.py', title='Primary screeners', icon=':material/filter_list:'),
    'screeners': st.Page('app_pages/screeners.py', title='Alternative screeners', icon=':material/manage_search:'),
}
page = st.navigation(list(PAGES.values()), position='top')
if demo.ENABLED and not st.session_state.get('demo_tab_opened'):
    # Links such as .../?tab=ask open that tab directly; 'quality' opens the quality view inside Primary screeners.
    st.session_state['demo_tab_opened'] = True
    tab = st.query_params.get('tab', '')
    if tab == 'quality':
        st.session_state['primary_view'] = 'Quality screen'
        tab = 'primary_screeners'
    if tab in PAGES and PAGES[tab] is not page:
        st.switch_page(PAGES[tab])
if demo.ENABLED:
    demo.banner()
st.title(page.title)
page.run()
