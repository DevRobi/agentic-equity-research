"""Results: every finished research memo, grouped by the date it was written, newest first. Past runs stay."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from equity_research import demo
from equity_research.memo_ui import history, render_memo
from equity_research.ui_common import data_root


def workspaces():
    main = data_root()
    return [main] + sorted(p for p in main.parent.glob(main.name + '-*') if (p / 'research.sqlite3').exists())


@st.cache_data(ttl=20, show_spinner=False)
def load(paths):
    rows = []
    for path in paths:
        for r in history(Path(path) / 'research.sqlite3'):
            rows.append({**r, 'workspace': Path(path).name})
    return rows


@st.fragment(run_every=None if demo.ENABLED else 30)
def results():
    """Re-reads saved memos every 30 seconds, so a memo that finishes appears without reloading."""
    rows = load(tuple(str(p) for p in workspaces()))
    if not rows:
        st.info('No finished research yet. Start research on the Research page; each memo appears here when it is done.',
                icon=':material/info:')
        return

    for r in rows:
        r['date'] = (r['created_at'] or '')[:10]
    dates = sorted({r['date'] for r in rows}, reverse=True)
    st.caption(f"{len(rows)} memo{'' if len(rows) == 1 else 's'} across {len(dates)} day{'' if len(dates) == 1 else 's'}. "
               'Each date keeps the memos written that day; '
               'a later run of the same company does not remove earlier ones.')

    for i, day in enumerate(dates):
        group = sorted([r for r in rows if r['date'] == day], key=lambda r: -(r['base upside'] if r['base upside'] is not None else -9))
        with st.expander(f"{day} · {len(group)} {'company' if len(group) == 1 else 'companies'}", expanded=i == 0,
                         icon=':material/calendar_today:'):
            table = pd.DataFrame([{k: r.get(k) for k in ('ticker', 'currency', 'price', 'bear', 'base', 'bull', 'base upside',
                                                          'bear upside', 'bull upside', 'no improvement', 'opportunity',
                                                          'created_at')} for r in group])
            table.insert(0, 'rank', range(1, len(table) + 1))
            pick = st.dataframe(
                table, hide_index=True, on_select='rerun', selection_mode='single-row', key=f'results_{day}', width='stretch',
                column_config={
                    'rank': st.column_config.NumberColumn('#', width='small'),
                    'currency': st.column_config.TextColumn('Ccy', width='small'),
                    'price': st.column_config.NumberColumn('Price', format='%.4g'),
                    'bear': st.column_config.NumberColumn('Bear', format='%.4g'),
                    'base': st.column_config.NumberColumn('Base', format='%.4g'),
                    'bull': st.column_config.NumberColumn('Bull', format='%.4g'),
                    'base upside': st.column_config.NumberColumn('Base vs price', format='percent'),
                    'bear upside': st.column_config.NumberColumn('Bear vs price', format='percent'),
                    'bull upside': st.column_config.NumberColumn('Bull vs price', format='percent'),
                    'no improvement': st.column_config.NumberColumn('No-improvement value', format='%.4g'),
                    'created_at': st.column_config.TextColumn('Written', width='small'),
                })
            if pick.selection.rows:
                r = group[pick.selection.rows[0]]
                st.header(r['ticker'])
                render_memo(r['memo'], r['ticker'], f"{day}|{r['ticker']}|{r['created_at']}")
            else:
                st.caption('Select a row to read its memo. Ranked by Base-case upside; values are scenario outputs from '
                           'stated assumptions, not price targets.')


results()
