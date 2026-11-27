"""Shared helpers for the Streamlit pages."""
import os
from pathlib import Path


def data_root():
    from . import demo
    if demo.ENABLED:
        return demo.data_dir()
    return Path(os.environ.get('EQUITY_RESEARCH_DATA_DIR', str(Path.home() / 'Library/Application Support/EquityResearch')))


def open_db():
    """Connection to the local research database (created and migrated on first use)."""
    from .app import connect
    from . import panic
    root = data_root()
    db = connect(root)
    panic.initialize(db)
    return db, root


TICKER_COLUMNS = ('ticker', 'symbol', 'yahoo symbol')


def ticker_column(table):
    return next((c for c in table.columns if str(c).strip().lower() in TICKER_COLUMNS), None)


def send_to_research_button(table, selection_rows, key, source):
    """'Send N selected to Agentic research' under a selectable screener table. Copies the tickers into the
    Research page's list (nothing starts until you press Research there)."""
    import streamlit as st
    column = ticker_column(table)
    if column is None:
        return
    tickers = [str(t).strip() for t in table.iloc[selection_rows][column].dropna() if str(t).strip()]
    label = f'Send {len(tickers)} selected to Agentic research' if tickers else 'Tick names to send them to Agentic research'
    from . import demo
    if st.button(label, key=f'send_{key}', icon=':material/arrow_forward:', disabled=not tickers or demo.ENABLED,
                 help='Copies the ticked tickers into the Research page list for due diligence and valuation. '
                      'Research does not start until you press "Research these stocks" there.'):
        queue = st.session_state.setdefault('research_queue', [])
        queue += [t for t in tickers if t not in queue]
        st.session_state['research_queue_source'] = source
        st.switch_page('app_pages/research.py')
