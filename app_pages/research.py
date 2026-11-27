"""Research: give a list of stocks and watch the research run. Finished memos appear on Results."""
import json
import re
from pathlib import Path

import pandas as pd
import streamlit as st

from equity_research import demo
from equity_research.memo_ui import log_tail
from equity_research.ui_common import data_root


def recorded_run():
    """Demo mode: the research form, switched off, and the log of a finished run in place of a live one."""
    demo.note()
    snapshot = demo.info()
    with st.form('research_form', border=True):
        st.text_area('Stocks to research', value='\n'.join(m['ticker'] for m in snapshot.get('memos', [])), height=140,
                     disabled=True)
        st.form_submit_button('Research these stocks', type='primary', icon=':material/play_arrow:', disabled=True)
    if snapshot.get('memos'):
        st.subheader('Runs in this snapshot')
        st.dataframe(pd.DataFrame(snapshot['memos']), hide_index=True, width='stretch')
        st.caption('Each finished memo is on the Results page.')
    log = demo.ROOT / 'research_log.txt'
    if log.exists():
        with st.expander(f"Recorded log: {snapshot.get('log_ticker', 'one company')}, from document collection to the saved memo",
                         expanded=True, icon=':material/terminal:'):
            st.code(log.read_text(), language=None)
    st.stop()


if demo.ENABLED:
    recorded_run()


def connect(root):
    from equity_research import app, improvement
    from equity_research.pipeline import store
    db = app.connect(root)
    improvement.initialize(db)
    store.initialize(db)
    return db


def workspace():
    """The research database with the latest research activity (the main one when there is none)."""
    main = data_root()
    roots = [main] + sorted(p for p in main.parent.glob(main.name + '-*') if (p / 'research.sqlite3').exists())
    def stamp(r):
        try:
            return json.loads((Path(r) / 'pipeline-run.json').read_text()).get('started', '')
        except (OSError, ValueError):
            return ''
    return max(roots, key=stamp)


def running(root):
    """Pipeline or research workers on this workspace, started from here or a terminal."""
    import subprocess
    try:
        out = subprocess.run(['ps', '-Ao', 'command='], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return False
    return any(re.search(r'equity_research\.(pipeline|document_research)', line) and str(root) in line
               and ' status' not in line for line in out.splitlines())


root = workspace()
st.caption(f'Workspace: {root.name} · finished memos are on the Results page')
busy = running(root)

# ---------- the list of stocks ----------
if st.session_state.get('research_queue'):
    queued = st.session_state.pop('research_queue')
    current = [line.strip() for line in st.session_state.get('research_pasted', '').splitlines() if line.strip()]
    st.session_state['research_pasted'] = '\n'.join(current + [t for t in queued if t not in current])
    st.info(f"Added {len(queued)} from {st.session_state.pop('research_queue_source', 'a screener')}: {', '.join(queued)}. "
            'Review the list and press Research these stocks to start.', icon=':material/playlist_add:')
with st.form('research_form', border=True):
    pasted = st.text_area('Stocks to research', height=140, key='research_pasted', placeholder='PESI\nCXZ.AX\nMinebea Mitsumi\nASX:CXZ',
                          help='One per line: a ticker (PESI, 6479.T), Exchange:Ticker (ASX:CXZ) or a company name. '
                               'Every stock listed here gets the full research and memo.')
    go = st.form_submit_button('Research these stocks', type='primary', icon=':material/play_arrow:', disabled=busy)
if busy:
    st.caption('Research is running; new stocks can be added when it finishes.')
if go and pasted.strip():
    from equity_research.pipeline import universe
    from equity_research.pipeline.__main__ import launch
    with st.spinner('Matching tickers…'):
        resolved = universe.resolve_lines([l for l in pasted.splitlines() if l.strip()])
    found = [r for r in resolved if r['ticker']]
    missing = [f"{r['input']} ({r['note']})" for r in resolved if not r['ticker']]
    if found:
        db = connect(root)
        try:
            universe.add(db, [{k: v for k, v in r.items() if k in ('ticker', 'market') or (k == 'name' and v)} for r in found],
                         universe.LISTED)
            universe.apply_rules(db)
        finally:
            db.close()
        launch(root, ['run', *[r['ticker'] for r in found]])
        st.success('Researching ' + ', '.join(r['ticker'] + (f" ({r['name']})" if r['name'] else '') for r in found))
    if missing:
        st.warning('Not found, not researched: ' + ', '.join(missing), icon=':material/help:')


# ---------- progress and logs ----------
@st.fragment(run_every=10)
def progress():
    active = running(root)
    db = connect(root)
    try:
        rows = {}
        for r in db.execute("""SELECT e.ticker, e.stage, e.status FROM pl_events e JOIN
                (SELECT ticker, MAX(id) id FROM pl_events WHERE ticker IS NOT NULL GROUP BY ticker) m ON e.id=m.id"""):
            rows[r['ticker']] = {'company': r['ticker'], 'data collection': f"{r['stage']} ({r['status']})"}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='document_research_jobs'").fetchone():
            logs = Path(root) / 'research-logs'
            logs.mkdir(exist_ok=True)
            for r in db.execute("""SELECT j.ticker, j.status, j.message, j.done, j.total, j.updated_at FROM document_research_jobs j JOIN
                    (SELECT ticker, MAX(id) id FROM document_research_jobs GROUP BY ticker) m ON j.id=m.id"""):
                rows.setdefault(r['ticker'], {'company': r['ticker']})
                # Record each new step in the company's log, also for workers that do not print their own.
                line = f"{(r['updated_at'] or '')[11:19]} {r['status']} {r['done'] or 0}/{r['total'] or 0} {r['message'] or ''}"
                path = logs / (re.sub(r'[^A-Za-z0-9.-]', '_', r['ticker']) + '.log')
                last = log_tail(path, 1) if path.exists() else ''
                if r['status'] in ('running', 'queued') and line.split(' ', 1)[-1] not in last:
                    with path.open('a') as f:
                        f.write(line + '\n')
                rows[r['ticker']]['full research'] = (f"{r['status'].replace('_', ' ')} · {r['done'] or 0}/{r['total'] or 0} "
                                                      f"documents · {(r['message'] or '')[:110]}")
    finally:
        db.close()
    if active:
        st.info('Research running (updates every 10 seconds)', icon=':material/progress_activity:')
    if rows:
        st.dataframe(pd.DataFrame(rows.values()), hide_index=True, width='stretch',
                     column_config={'full research': st.column_config.TextColumn(width='large')})
    with st.expander('Live log', expanded=active, icon=':material/terminal:'):
        logs = sorted((Path(root) / 'research-logs').glob('*.log'), key=lambda p: p.stat().st_mtime, reverse=True)
        tabs = st.tabs(['Run'] + [p.stem for p in logs])
        with tabs[0]:
            st.code(log_tail(Path(root) / 'pipeline.log') or 'No log yet.', language=None)
        for tab, path in zip(tabs[1:], logs):
            with tab:
                st.code(log_tail(path, 60) or 'Empty.', language=None)


progress()
