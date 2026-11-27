"""Stage 4: AI triage. A cheap model reads each company's public business summary and answers:
worth researching (yes/no), which lane (improvement, cheap, both, neither) and one reason.

Batched, about 25 companies per call. Input is Yahoo's public profile; Capital IQ text is used only
when EQUITY_RESEARCH_ALLOW_CIQ_TEXT=1 (licence choice left to the user).
"""
import json
import os

from .. import llm
from . import store

BATCH = 25
SYSTEM = (
    'You triage listed companies for a fundamental investor who looks for (a) underfollowed businesses before a '
    'material improvement shows up in earnings, and (b) extremely cheap securities with a credible way for value '
    'to be realized. Small and micro caps are welcome. Say "no" to: SPACs, shells, cash boxes, funds, '
    'pre-revenue exploration or biotech with nothing to value yet unless a concrete commercial asset exists, '
    'businesses that are pure commodities with no edge, and anything you cannot identify as an operating business. '
    'Say "yes" when there is an operating business whose economics could be researched and valued. '
    'Lanes: improvement, cheap, both, neither. reason: one sentence, specific to the company. '
    'Judge only from the text given; do not invent facts.')
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['companies'], 'properties': {
    'companies': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                  'required': ['ticker', 'verdict', 'lane', 'reason'], 'properties': {
                      'ticker': {'type': 'string'}, 'verdict': {'type': 'string', 'enum': ['yes', 'no']},
                      'lane': {'type': 'string', 'enum': ['improvement', 'cheap', 'both', 'neither']},
                      'reason': {'type': 'string'}}}}}}


def _money(value):
    if not isinstance(value, (int, float)):
        return 'n/a'
    for unit, size in (('bn', 1e9), ('m', 1e6), ('k', 1e3)):
        if abs(value) >= size:
            return f'{value / size:,.1f}{unit}'
    return f'{value:,.0f}'


def line(company, ident):
    p = ident.get('profile') or {}
    text = p.get('longBusinessSummary') or ''
    if not text and os.environ.get('EQUITY_RESEARCH_ALLOW_CIQ_TEXT') == '1':
        text = company.get('description', '')
    return (f"{company['ticker']} | {p.get('longName') or company.get('name', '')} | {p.get('country') or company.get('country', '')} | "
            f"{p.get('industry') or ''} | mcap {_money(p.get('marketCap'))} {p.get('currency') or ''} | "
            f"revenue {_money(p.get('totalRevenue'))} {p.get('financialCurrency') or ''} | "
            f"FCF {_money(p.get('freeCashflow'))} | {' '.join((text or 'no description').split())[:700]}")


def run(db, tickers=None, complete=None, progress=print, refresh=False):
    complete = complete or llm.complete
    rows = [r for r in store.universe(db, 'pass') if not tickers or r['ticker'] in set(tickers)]
    # Stocks the user listed by hand are researched without AI triage.
    from .universe import LISTED
    listed = [r for r in rows if r.get('origin') == LISTED]
    with db:
        for r in listed:
            db.execute('INSERT OR REPLACE INTO pl_triage VALUES(?,?,?,?,?,?)',
                       (r['ticker'], 'yes', 'listed', 'Listed by the user: researched without triage', 'none', store.now()))
    rows = [r for r in rows if r.get('origin') != LISTED]
    if not refresh:
        done = {r[0] for r in db.execute('SELECT ticker FROM pl_triage')}
        rows = [r for r in rows if r['ticker'] not in done]
    total = 0
    for i in range(0, len(rows), BATCH):
        batch = rows[i:i + BATCH]
        listing = '\n'.join(line(r, store.identity(db, r['ticker'])) for r in batch)
        try:
            result = complete({'model': store.model('triage'), 'system': SYSTEM, 'max_tokens': 6000,
                               'messages': [{'role': 'user', 'content': 'Companies (one per line):\n' + listing}],
                               'json_schema': SCHEMA})
        except llm.LLMError as exc:
            if store.limit_error(exc):
                raise store.Stop(str(exc)) from exc
            store.log(db, 'triage', None, 'error', exc)
            continue
        from ..model_json import parse
        data, _ = parse(result.text)
        wanted = {r['ticker'] for r in batch}
        with db:
            for item in (data or {}).get('companies') or []:
                if item.get('ticker') in wanted and item.get('verdict') in ('yes', 'no'):
                    db.execute('INSERT OR REPLACE INTO pl_triage VALUES(?,?,?,?,?,?)',
                               (item['ticker'], item['verdict'], item.get('lane'), str(item.get('reason', ''))[:400],
                                result.model, store.now()))
                    wanted.discard(item['ticker'])
                    total += 1
        if wanted:
            store.log(db, 'triage', None, 'missing', ', '.join(sorted(wanted)))
        progress(f'triage: {min(i + BATCH, len(rows))}/{len(rows)}')
    return total
