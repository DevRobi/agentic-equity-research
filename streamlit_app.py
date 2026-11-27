"""Agentic Equity Research: research a list of stocks; ask their filings; quality screen; value screeners."""
import streamlit as st

from equity_research import demo

st.set_page_config(page_title='Agentic Equity Research', page_icon=':material/query_stats:', layout='wide')

# The static snapshot (demo mode) opens on Results, since research cannot run there.
page = st.navigation([
    st.Page('app_pages/research.py', title='Research', icon=':material/travel_explore:', default=not demo.ENABLED),
    st.Page('app_pages/results.py', title='Results', icon=':material/table_chart:', default=demo.ENABLED),
    st.Page('app_pages/ask.py', title='Ask the filings', icon=':material/forum:'),
    st.Page('app_pages/quality.py', title='Quality screen', icon=':material/filter_alt:'),
    st.Page('app_pages/primary_screeners.py', title='Primary screeners', icon=':material/filter_list:'),
    st.Page('app_pages/screeners.py', title='Alternative screeners', icon=':material/manage_search:'),
], position='top')
if demo.ENABLED:
    demo.banner()
st.title(page.title)
page.run()
