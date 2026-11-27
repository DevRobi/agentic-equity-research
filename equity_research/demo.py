"""Static "live snapshot" mode: the app running in the browser (stlite / Pyodide) on frozen data.

Enabled automatically under Pyodide (sys.platform == 'emscripten') or with EQUITY_RESEARCH_DEMO=1. In demo mode:
the data folders point at the bundled snapshot (see scripts/export_demo_snapshot.py), and anything that
would call Claude, the network or a background job is disabled with a note. Outside demo mode nothing
here changes behaviour. Standard library only, so importing it is free.
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

ENABLED = sys.platform == 'emscripten' or os.environ.get('EQUITY_RESEARCH_DEMO') == '1'
ROOT = Path(os.environ.get('EQUITY_RESEARCH_DEMO_DIR') or 'snapshot')
REPO_URL = 'github.com/DevRobi/agentic-equity-research'
NO_CLAUDE = "This snapshot can't call Claude. Here is a recorded example."
NO_REFRESH = 'Refresh, import and run buttons are switched off in this snapshot; the tables show the saved data.'


def info():
    """snapshot.json written by the export script: data date, included runs and memos."""
    try:
        return json.loads((ROOT / 'snapshot.json').read_text())
    except (OSError, ValueError):
        return {}


def data_dir():
    return ROOT / 'EquityResearch'


def screeners_dir():
    return ROOT / 'screeners'


def as_of():
    """Snapshot date as a date (None outside demo mode), so date-dependent checks match the saved data."""
    if not ENABLED:
        return None
    try:
        return date.fromisoformat(info().get('as_of', '')[:10])
    except ValueError:
        return None


def banner():
    import streamlit as st
    st.info(f"Live snapshot of my local app, data as of {info().get('as_of', 'unknown')}. "
            f"Code: [{REPO_URL}](https://{REPO_URL})", icon=':material/photo_camera:')


def note(text=NO_CLAUDE):
    import streamlit as st
    st.warning(text, icon=':material/block:')


def recorded_answers():
    """Ask-the-filings answers recorded from the running app (scripts/record_demo_answers.py)."""
    try:
        return json.loads((ROOT / 'ask_examples.json').read_text())
    except (OSError, ValueError):
        return []
