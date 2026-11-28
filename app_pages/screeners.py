"""Screeners: the yfinance value screens from the DataScience folder, one table per screener, each runnable."""
import importlib.util
import json
import os
import re
from pathlib import Path

import pandas as pd
import streamlit as st

from equity_research import demo
from equity_research.ui_common import send_to_research_button

FOLDER = demo.screeners_dir() if demo.ENABLED else \
    Path(os.environ.get('EQUITY_RESEARCH_SCREENERS_DIR', Path.home() / 'SynologyDrive' / 'Python_3' / 'DataScience'))


def runner():
    """run_screener.py from the screeners folder: starts, stops and reports background runs."""
    path = FOLDER / 'run_screener.py'
    if demo.ENABLED or not path.exists():  # the snapshot shows saved tables only
        return None
    spec = importlib.util.spec_from_file_location('run_screener', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@st.cache_data(ttl=60, show_spinner=False)
def results(path, modified):
    return pd.read_csv(path)


MONEY = re.compile(r'market.?cap|mktcap|net.?income|revenue|total.?(?:assets|liabilities|debt|equity|cash)|cash|net.?debt|'
                   r'current.?assets|enterprise.?value|ebitda?\b', re.I)
NOT_MONEY = re.compile(r'ratio|ev.?/?.?ebitda|_to_|pct|%|yield|margin|growth|rank|score|price|eps|per.?share|graham', re.I)
SHARES = re.compile(r'shares', re.I)


def in_millions(table):
    """Money amounts in USD millions and share counts in millions; ratios, percentages and per-share prices unchanged."""
    table = table.copy()
    config = {}
    for column in table.select_dtypes('number').columns:
        name = str(column)
        if NOT_MONEY.search(name):
            continue
        if MONEY.search(name):
            label = f'{name} (USD m)'
        elif SHARES.search(name):
            label = f'{name} (m)'
        else:
            continue
        table[column] = (table[column] / 1e6).round(1)
        table = table.rename(columns={column: label})
        config[label] = st.column_config.NumberColumn(label, format='localized')
    return table, config


def show(table, key, source=None):
    """Table; with source, rows get tick boxes and a button that sends them to Agentic research."""
    table, config = in_millions(table)
    extra = {'on_select': 'rerun', 'selection_mode': 'multi-row'} if source else {}
    event = st.dataframe(table, hide_index=True, width='stretch', key=key, column_config=config, **extra)
    if source:
        send_to_research_button(table, event.selection.rows, key, source)


index = FOLDER / 'screeners.json'
if not index.exists():
    st.info(f'No screener list found at {index}.', icon=':material/info:')
    st.stop()
run = runner()


@st.fragment(run_every=None if demo.ENABLED else 10)
def screeners():
    """Re-reads the list and run status every 10 seconds, so a finished run's table appears without reloading."""
    screens = json.loads(index.read_text())
    status = {s['id']: (run.read_status(s) if run else None) for s in screens}
    running = {sid for sid, s in status.items() if s and s.get('state') == 'running' and run.alive(s.get('pid'))}

    st.caption(f'{len(screens)} alternative screeners: narrow, rule-based scans from {FOLDER}. Each uses yfinance (some add SEC fundamentals). '
               'Tables show each screener\'s latest saved result. Runs happen in the background and take from '
               'minutes (quick test) to hours (full market scan, about one stock a second); no Claude usage.')
    st.caption('Click a screener to open its results below.')
    if demo.ENABLED:
        demo.note(demo.NO_REFRESH)
    pick = st.dataframe(
        pd.DataFrame([{'#': s['id'], 'Screener': s['name'], 'Names': s['rows'], 'Result date': s['as_of'],
                       'Status': '⏳ Running' if s['id'] in running else '',
                       'Criteria': '; '.join(s['criteria'])} for s in screens]),
        hide_index=True, width='stretch', height=35 * (len(screens) + 1) + 3,
        on_select='rerun', selection_mode='single-row', key='screen_list',
        column_config={'#': st.column_config.NumberColumn(width=40),
                       # wide enough for the longest screener name and a full date, so neither is cut off
                       'Screener': st.column_config.TextColumn(width=min(460, 30 + 8 * max((len(s['name']) for s in screens), default=10))),
                       'Names': st.column_config.NumberColumn(width=70),
                       'Result date': st.column_config.TextColumn(width=110),
                       'Status': st.column_config.TextColumn(width='small'),
                       'Criteria': st.column_config.TextColumn(width='large')})
    rows = pick.selection.rows
    if rows:
        st.session_state['screen_selected'] = rows[0]
    selected = screens[min(st.session_state.get('screen_selected', 0), len(screens) - 1)]

    for s in [selected]:
        with st.container(border=True):
            st.subheader(s['name'])
            st.markdown('\n'.join('- ' + c for c in s['criteria']))
            if s.get('note'):
                st.caption(s['note'])
            if s.get('inputs'):
                upstream = ', '.join(next((u['name'] for u in screens if u['id'] == i['from']), str(i['from'])) for i in s['inputs'])
                st.caption(f'Builds on the latest saved table of: {upstream}.')

            current = status.get(s['id'])
            if run:
                cols = st.columns([1, 1, 4])
                if s['id'] in running:
                    if cols[0].button('Stop', key=f"stop_{s['slug']}", icon=':material/stop:'):
                        run.stop(s['id'])
                        st.rerun(scope='fragment')
                else:
                    if cols[0].button('Run', key=f"run_{s['slug']}", type='primary', icon=':material/play_arrow:',
                                      help='Full run; replaces this table when it finishes.'):
                        run.launch(s['id'])
                        st.rerun(scope='fragment')
                    if s.get('test_args') and cols[1].button('Quick test', key=f"test_{s['slug']}", icon=':material/science:',
                                                            help='Small ticker sample; shown separately, the table is not replaced.'):
                        run.launch(s['id'], test=True)
                        st.rerun(scope='fragment')
            if current:
                label = {'running': 'Running', 'done': 'Finished', 'failed': 'Failed', 'stopped': 'Stopped'}.get(current.get('state'), current.get('state'))
                if s['id'] not in running and current.get('state') == 'running':
                    label = 'Ended without saving'
                text = f"{label} · {current.get('mode', 'full')} run started {current.get('started', '')}" + \
                       (f" · finished {current['finished']}" if current.get('finished') else '') + f" · {current.get('message', '')}"
                (st.error if current.get('state') == 'failed' or label == 'Ended without saving' else st.caption)(text)
                log = run.log_path(s)
                if log.exists():
                    with st.expander('Run log', expanded=s['id'] in running):
                        st.code('\n'.join(log.read_text(errors='replace').splitlines()[-40:]) or '(empty)', language=None)

            path = FOLDER / s['results']
            test = path.with_name(path.name.replace('.csv', '.test.csv'))
            if test.exists():
                with st.expander('Latest quick-test result'):
                    show(results(str(test), test.stat().st_mtime), f"test_table_{s['slug']}")
            if not path.exists():
                st.warning('No saved result yet. Use Run to create one.')
                continue
            table = results(str(path), path.stat().st_mtime)
            st.caption(f"{len(table)} names · result from {s['as_of']} · money amounts in USD millions")
            show(table, f"screen_{s['slug']}", source=f"Alternative screener {s['id']}. {s['name']}")


screeners()
