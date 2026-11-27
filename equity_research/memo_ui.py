"""Shared Streamlit views for research memos: the memo itself, its valuation reasoning and saved history."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st

from . import memo_report as report
from .memo_viewer_ui import render_charts


def md(text):
    """A bare $ starts LaTeX in Streamlit markdown."""
    return report.clean(str(text or '')).replace('$', r'\$')


def _text(value):
    if isinstance(value, (list, tuple)):
        return ', '.join(_text(v) for v in value)
    if isinstance(value, dict):
        return '; '.join(f'{k}: {_text(v)}' for k, v in value.items())
    if isinstance(value, float):
        return f'{value:,.4g}'
    return str(value if value is not None else '')


def reasoning(valuation):
    """How the model got its numbers: case paths, the assumption register and the analyst debate."""
    spec = valuation.get('operating_dcf') or {}
    if not spec:
        return
    st.subheader('Reasoning behind the valuation')
    if spec.get('model_basis'):
        st.markdown(md(spec['model_basis']))
    labels = {'mechanism': 'Mechanism', 'adoption_and_scale': 'Adoption and scale', 'margin_and_reinvestment': 'Margins and reinvestment',
              'funding_and_dilution': 'Funding and dilution', 'competitive_and_duration': 'Competition and duration',
              'terminal_basis': 'Terminal value', 'no_positive_cash_flow_reason': 'Why cash flow stays negative'}
    cases = dict(spec.get('cases') or {})
    if spec.get('failure_case'):
        cases['No improvement'] = spec['failure_case']
    tabs = st.tabs(list(cases)) if cases else []
    for tab, (name, case) in zip(tabs, cases.items()):
        with tab:
            path = case.get('forward_path') or {}
            for key, label in labels.items():
                if path.get(key):
                    st.markdown(f'**{label}.** ' + md(path[key]))
    register = spec.get('assumptions') or []
    if register:
        st.markdown('**Assumption register**')
        st.dataframe(pd.DataFrame([{'assumption': a.get('parameter'), 'units': a.get('units'), 'bear': _text(a.get('bear')),
                                    'base': _text(a.get('base')), 'bull': _text(a.get('bull')), 'why': a.get('rationale'),
                                    'uncertainty': a.get('uncertainty'), 'proved wrong if': _text(a.get('falsifier') or a.get('falsifiers'))}
                                   for a in register]), hide_index=True, width='stretch',
                     column_config={'why': st.column_config.TextColumn(width='large'),
                                    'uncertainty': st.column_config.TextColumn(width='medium')})
    debate = valuation.get('model_debate')
    if debate:
        with st.expander('Analyst debate: challenges to the model and how they were resolved', icon=':material/forum:'):
            items = debate if isinstance(debate, list) else debate.get('reviews') or debate.get('challenges') or [debate] \
                if isinstance(debate, dict) else []
            for item in items:
                if isinstance(item, dict):
                    who = item.get('role') or item.get('analyst') or item.get('reviewer') or ''
                    if who:
                        st.markdown(f'**{md(who)}**')
                    for k, v in item.items():
                        if k in ('role', 'analyst', 'reviewer') or v in (None, '', [], {}):
                            continue
                        st.markdown(f'- *{k.replace("_", " ")}*: ' + md(_text(v)))
                else:
                    st.markdown(md(_text(item)))



def summary(memo):
    """Price, Bear/Base/Bull and no-improvement values from a memo; None when it has no valuation."""
    valuation = memo.get('valuation') or {}
    cases = {c.get('case'): c.get('value_per_share') for c in valuation.get('dcf') or [] if isinstance(c, dict)}
    price = valuation.get('price')
    if cases.get('Base') is None or not price:
        return None
    up = lambda v: (v / price - 1) if v is not None else None
    return {'currency': valuation.get('currency'), 'price': price, 'bear': cases.get('Bear'), 'base': cases.get('Base'),
            'bull': cases.get('Bull'), 'base upside': up(cases.get('Base')), 'bear upside': up(cases.get('Bear')),
            'bull upside': up(cases.get('Bull')),
            'no improvement': (valuation.get('no_improvement_case') or {}).get('value_per_share'),
            'opportunity': str((memo.get('opportunity') or {}).get('opportunity_type', '')).replace('_', ' ')}


def history(db_path):
    """Every saved memo with a valuation: current ones and earlier versions, newest first, one row per version."""
    out, seen = [], set()
    try:
        with closing(sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            rows = []
            if 'investment_memos' in tables:
                rows += db.execute('SELECT ticker, created_at, result FROM investment_memos').fetchall()
            if 'research_versions' in tables:
                rows += db.execute('SELECT ticker, created_at, payload FROM research_versions').fetchall()
    except sqlite3.Error:
        return []
    for ticker, created_at, payload in rows:
        try:
            memo = report.refresh_valuation(json.loads(payload))
        except (ValueError, TypeError):
            continue
        key = (ticker, memo.get('title'), (memo.get('valuation') or {}).get('price_date'))
        values = summary(memo)
        if key in seen or values is None:
            continue
        seen.add(key)
        out.append({'ticker': ticker, 'created_at': created_at, 'memo': memo, **values})
    return sorted(out, key=lambda r: r['created_at'] or '', reverse=True)


def render_memo(memo, ticker, key):
    with st.container(horizontal=True):
        values = summary(memo) or {}
        cur = values.get('currency') or ''
        fmt = lambda v: f'{cur} {v:,.4g}' if v is not None else '—'
        st.metric('Price', fmt(values.get('price')), border=True)
        st.metric('Base value / share', fmt(values.get('base')), border=True)
        st.metric('Base vs price', f"{values['base upside']:+.0%}" if values.get('base upside') is not None else '—', border=True)
        st.metric('Bear / Bull', f"{fmt(values.get('bear'))} / {fmt(values.get('bull'))}", border=True)
    st.caption(md(memo.get('title')) + f" · as of {memo.get('as_of')}")
    if report.scenario_rows(memo.get('valuation') or {}):
        render_charts(memo['valuation'], key)
    with st.container(border=True):
        for section in memo.get('sections') or []:
            st.markdown('#### ' + str(section.get('heading')))
            st.markdown(md(section.get('body')))
    reasoning(memo.get('valuation') or {})
    evidence = report.evidence_rows(memo)
    with st.expander(f'Sources ({len(evidence)} citations)', icon=':material/description:'):
        if evidence:
            frame = pd.DataFrame(evidence)
            frame['status'] = frame['status'].map(lambda s: report.STATUS_LABELS.get(s, s or 'unknown'))
            st.dataframe(frame[['section', 'statement', 'status', 'date', 'title', 'url']], hide_index=True, width='stretch',
                         column_config={'url': st.column_config.LinkColumn('Link', display_text='Open')})
    st.download_button('Download memo (HTML)', report.render_html(memo, ticker), f"{ticker.replace('.', '_')}_memo.html",
                       'text/html', icon=':material/download:', key='dl_' + key)


def log_tail(path, lines=60):
    import re
    if not path or not Path(path).exists():
        return ''
    with open(path, 'rb') as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 80000))
        text = f.read().decode('utf-8', 'replace')
    noise = re.compile(r'^(fontTools|Ignoring wrong pointing|Skipping broken line|Multiple definitions|incorrect startxref|'
                       r'Object \d+ \d+ not defined|Overwriting cache|Advanced encoding|Invalid FloatObject|Ignoring Byte|'
                       r'parsing for Object|/Users/.*Warning)')
    keep = [l for l in text.splitlines() if l.strip() and not noise.match(l.strip())
            and 'Consider installing fontTools' not in l and not re.fullmatch(r'[\d,\s\]\[}{]+', l.strip())]
    return '\n'.join(keep[-lines:])
