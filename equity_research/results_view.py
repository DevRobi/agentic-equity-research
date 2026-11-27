"""Rows for the main results table: one per researched stock, built from every saved memo.

Pure pandas (no Streamlit), so sorting, de-duplication and the negative-equity labels are unit-tested.
"""
from pathlib import Path

import pandas as pd

from . import memo_report

SORTS = {'Base upside': ('base_upside', False), 'Company': ('company', True), 'Date': ('as_of', False)}
COLUMNS = ['company', 'ticker', 'as_of', 'currency', 'price', 'bear', 'base', 'bull', 'bear_upside', 'base_upside',
           'bull_upside', 'pe_now', 'pe_fwd3', 'ev_fcf_now', 'ev_fcf_fwd3', 'history_growth', 'implied_growth',
           'classification', 'flags', 'model', 'saved']


def saved_memos(data_root):
    return memo_report.discover([Path(data_root) / 'research.sqlite3', memo_report.REPO / 'outputs'])


def flags(item):
    """Short, explicit labels for numbers that need context. Never replaces a number with a guess."""
    notes = []
    floored = [c for c in item.get('floored_cases', []) if c in ('Bear', 'Base', 'Bull')]
    if floored:
        notes.append('/'.join(floored) + ': equity < 0, shown as 0')
    missing = [c for c in ('Bear', 'Base', 'Bull') if item.get(c.lower()) is None]
    if missing and len(missing) < 3:
        notes.append('/'.join(missing) + ': not valued')
    elif len(missing) == 3:
        notes.append('No valuation (evidence only)')
    if item.get('historical'):
        notes.append('Historical replay')
    if item.get('recomputed'):
        notes.append('DCF recomputed (memo text may cite old values)')
    return ' · '.join(notes)


def frame(memos, all_runs=False, sort='Base upside'):
    """Latest memo per ticker (or every run), sorted. Columns stay numeric so header clicks sort correctly."""
    rows = sorted(memos, key=lambda m: m.get('created_at') or '', reverse=True)
    if not all_runs:
        seen, latest = set(), []
        for item in rows:
            if item['ticker'] not in seen:
                seen.add(item['ticker'])
                latest.append(item)
        rows = latest
    table = pd.DataFrame([dict(item, flags=flags(item),
                               model=f"{item['forecast_years']}-period DCF" if item.get('forecast_years') else 'No DCF',
                               saved=str(item.get('created_at') or '')[:10]) for item in rows],
                         columns=COLUMNS + ['path', 'created_at', 'floored_cases'])
    if table.empty:
        return table
    numeric = ['price', 'bear', 'base', 'bull', 'bear_upside', 'base_upside', 'bull_upside',
               'pe_now', 'pe_fwd3', 'ev_fcf_now', 'ev_fcf_fwd3', 'history_growth', 'implied_growth']
    table[numeric] = table[numeric].apply(pd.to_numeric, errors='coerce')
    column, ascending = SORTS.get(sort, SORTS['Base upside'])
    key = (lambda s: s.str.lower()) if column == 'company' else None
    return table.sort_values(column, ascending=ascending, na_position='last', kind='stable', key=key).reset_index(drop=True)
