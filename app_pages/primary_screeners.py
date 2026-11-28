"""Primary screeners: the self-developed strategies, computed from one shared Yahoo download (primary_screens.py)."""
import importlib.util
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from equity_research import demo
from equity_research.ui_common import send_to_research_button

FOLDER = demo.screeners_dir() if demo.ENABLED else \
    Path(os.environ.get('EQUITY_RESEARCH_SCREENERS_DIR', Path.home() / 'SynologyDrive' / 'Python_3' / 'DataScience'))
MODULE = FOLDER / 'primary_screens.py'


@st.cache_resource(show_spinner=False)
def engine(modified):
    spec = importlib.util.spec_from_file_location('primary_screens', MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@st.cache_data(ttl=60, show_spinner=False)
def load(path, modified):
    return pd.read_csv(path)


def config(table):
    out = {}
    for column in table.columns:
        if pd.api.types.is_bool_dtype(table[column]):
            out[column] = st.column_config.CheckboxColumn(column)
        elif pd.api.types.is_numeric_dtype(table[column]):
            out[column] = st.column_config.NumberColumn(column, format='localized' if 'USD m' in column else '%.1f')
    return out


def show(table, key, height=None, source=None):
    """Table; with source, rows get tick boxes and a button that sends them to Agentic research."""
    extra = {'on_select': 'rerun', 'selection_mode': 'multi-row'} if source else {}
    event = st.dataframe(table, hide_index=True, width='stretch', key=key, column_config=config(table),
                         **({'height': height} if height else {}), **extra)
    if source:
        send_to_research_button(table, event.selection.rows, key, source)


VIEWS = ['Strategy screens', 'Quality screen']
view = st.segmented_control('View', VIEWS, default=VIEWS[0], key='primary_view', label_visibility='collapsed') or VIEWS[0]
if view == 'Quality screen':
    # Hand-picked quality businesses below 10x FCF (app_pages/quality.py), shown here rather than as its own tab.
    exec(compile((Path(__file__).parent / 'quality.py').read_text(), str(Path(__file__).parent / 'quality.py'), 'exec'),
         {'__name__': '__main__', '__file__': str(Path(__file__).parent / 'quality.py')})
    st.stop()

if not MODULE.exists():
    st.info(f'primary_screens.py not found in {FOLDER}.', icon=':material/info:')
    st.stop()
ps = engine(MODULE.stat().st_mtime)


@st.fragment(run_every=None if demo.ENABLED else 10)
def controls():
    status = ps.read_status()
    if demo.ENABLED:  # no downloads or background jobs in the snapshot
        demo.note(demo.NO_REFRESH)
        st.caption(f"Saved {status.get('mode', '')} run finished {status.get('finished', '?')} · {status.get('message', '')}")
        if status.get('full_universe'):
            st.caption(f"Snapshot trimmed to companies that pass a screen (full universe: {status['full_universe']:,}).")
        return
    running = ps.is_running()
    cols = st.columns([1.3, 1.3, 1.3, 3])
    if running:
        if cols[0].button('Stop', icon=':material/stop:'):
            ps.stop()
            st.rerun(scope='fragment')
    else:
        if cols[0].button('Refresh data', type='primary', icon=':material/play_arrow:',
                          help='Downloads Yahoo data for about 31,000 listings (roughly 2 hours; tickers downloaded '
                               'in the last 3 days are skipped). Tables update every 1,000 tickers and at the end.'):
            ps.launch()
            st.rerun(scope='fragment')
        if cols[1].button('Quick sample', icon=':material/science:', help='150 random listings, about a minute.'):
            ps.launch(limit=150)
            st.rerun(scope='fragment')
        if cols[2].button('Rebuild tables', icon=':material/refresh:',
                          help='Recomputes every metric from the data already downloaded (no Yahoo download, a few '
                               'minutes). Use after a change to the calculations.'):
            ps.launch(rebuild_only=True)
            st.rerun(scope='fragment')
    if status:
        state = status.get('state')
        if state == 'running' and not running:
            state = 'ended unexpectedly'
        text = f"{state.capitalize()} · {status.get('mode', '')} run started {status.get('started', '')}" + \
               (f" · finished {status['finished']}" if status.get('finished') else '') + f" · {status.get('message', '')}"
        (st.error if state in ('failed', 'ended unexpectedly') else st.caption)(text)
        if running and status.get('total'):
            st.progress(min(status.get('done', 0) / status['total'], 1.0))
        if ps.LOG.exists():
            with st.expander('Run log'):
                st.code('\n'.join(ps.LOG.read_text(errors='replace').splitlines()[-30:]) or '(empty)', language=None)
    if running:
        st.session_state['primary_was_running'] = True
    elif st.session_state.pop('primary_was_running', False):
        st.rerun()  # the run just finished: redraw the tables


st.caption('Your own strategies, computed from Yahoo Finance for listed companies in the US (incl. OTC), UK, Canada, '
           'Europe, Japan, Hong Kong, South Korea, Singapore, Israel, Australia, Brazil, Argentina, Mexico and New Zealand '
           '(exchange list in primary_lists.json). Each company appears once, on its home listing. LTM = last 4 quarters; '
           'growth compares LTM with the prior LTM. Money amounts in USD millions; prices in the listing currency. '
           'No Claude usage.')
controls()

if not ps.METRICS.exists():
    st.warning('No data yet. Use Refresh data (full) or Quick sample.')
    st.stop()
metrics = load(str(ps.METRICS), ps.METRICS.stat().st_mtime)
status = ps.read_status()
st.caption(f"{len(metrics):,} companies in the data · built {status.get('built', '?')} · "
           f"{(metrics['LTM basis'] == 'interpolated').mean():.0%} use an interpolated prior LTM "
           '(Yahoo returns only 5 quarters for most companies)')

market_order = [m['market'] for m in ps.lists()['markets']]
present = metrics['Market'].value_counts()
markets = st.multiselect('Markets', [m for m in market_order if m in present], placeholder='All markets',
                         format_func=lambda m: f'{m} · {present.get(m, 0):,}', key='primary_markets')
scope = metrics[metrics['Market'].isin(markets)] if markets else metrics
country_counts = scope['Country'].fillna('Unknown').value_counts()
countries = st.multiselect('Country (where the company is based)', list(country_counts.index), placeholder='All countries',
                           format_func=lambda c: f'{c} · {country_counts.get(c, 0):,}', key='primary_countries',
                           help='Yahoo company country. Differs from Markets for foreign companies, e.g. Chinese '
                                'companies listed in Hong Kong or the US.')
if countries:
    scope = scope[scope['Country'].fillna('Unknown').isin(countries)]
counts = scope['Bucket'].value_counts()
options = ['All'] + [b[0] for b in ps.BUCKETS]
size = st.segmented_control('Market cap', options, default='All', key='primary_bucket',
                            format_func=lambda b: f"{b} · {len(scope) if b == 'All' else counts.get(b, 0):,}")
size = size or 'All'

subset = ps.subset_tickers(metrics, markets, countries, size)
label = ' · '.join([', '.join(markets) or 'all markets'] + ([', '.join(countries)] if countries else []) + [size])
rescan_cols = st.columns([2, 5])
if rescan_cols[0].button(f'Rescan these {len(subset):,}', icon=':material/sync:', disabled=demo.ENABLED or ps.is_running() or not subset,
                         help='Downloads Yahoo data again for the companies in the current selection (markets, country, '
                              'market cap), ignoring the 3-day cache, then rebuilds the tables. Roughly 0.3 s per company.'):
    ps.launch(tickers=subset, label=label)
    st.rerun()
rescan_cols[1].caption(f'Selection: {label}. ' + ('A market-cap or country choice covers companies already in the tables; '
                       'pick markets only to include listings with no data yet.' if (countries or size != 'All') else
                       'Includes listings in these markets that have no data yet.'))

results = {s['id']: ps.screen(metrics, s, size, markets, countries) for s in ps.SCREENS}
pick = st.dataframe(
    pd.DataFrame([{'#': s['id'], 'Screen': s['name'], 'Names': len(results[s['id']]), 'Ranked by': s['rank'],
                   'Criteria': '; '.join(s['criteria'])} for s in ps.SCREENS]),
    hide_index=True, width='stretch', height=35 * (len(ps.SCREENS) + 1) + 3,
    on_select='rerun', selection_mode='single-row', key='primary_list',
    column_config={'#': st.column_config.TextColumn(width=40),
                   # wide enough for the longest screen name, so names are never cut off
                   'Screen': st.column_config.TextColumn(width=min(460, 30 + 8 * max(len(s['name']) for s in ps.SCREENS))),
                   'Names': st.column_config.NumberColumn(width='small'), 'Criteria': st.column_config.TextColumn(width='large')})
if pick.selection.rows:
    st.session_state['primary_selected'] = pick.selection.rows[0]
spec = ps.SCREENS[min(st.session_state.get('primary_selected', 0), len(ps.SCREENS) - 1)]

with st.container(border=True):
    st.subheader(f"{spec['id']}. {spec['name']}")
    st.markdown('\n'.join('- ' + c for c in spec['criteria']) + f"\n\nRanked by {spec['rank']}.")
    if spec.get('manual'):
        st.caption(spec['manual'])
    table = results[spec['id']]
    st.caption(f"{len(table):,} names · market cap: {size} · markets: {', '.join(markets) or 'all'}"
               + (f" · countries: {', '.join(countries)}" if countries else ''))
    show(table, f"primary_{spec['id']}_{size}_{'-'.join(markets)}_{'-'.join(countries)}",
         source=f"Primary screener {spec['id']}. {spec['name']}")

with st.container(border=True):
    st.subheader('5. Indexing')
    st.caption('ETF list from primary_lists.json (edit it to change tickers or dip thresholds). Dip = at least the '
               'threshold below the 52-week high.')
    etfs = ps.OUT / 'index_etfs.csv'
    if etfs.exists():
        show(load(str(etfs), etfs.stat().st_mtime), 'primary_etfs')

with st.expander('Strategies not screened here'):
    st.dataframe(pd.DataFrame(ps.NOT_SCREENED, columns=['#', 'Strategy', 'Status']), hide_index=True, width='stretch',
                 column_config={'#': st.column_config.TextColumn(width=40),
                                'Strategy': st.column_config.TextColumn(width=min(460, 30 + 8 * max((len(str(r[1])) for r in ps.NOT_SCREENED), default=10)))})
