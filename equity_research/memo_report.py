"""One-page HTML research memo and chart data built from saved model outputs.

Everything here reads memos that were already produced and saved; it never calls
a model or a market-data provider. Saved databases are opened read-only.

    .venv/bin/python -m equity_research.memo_report --list
    .venv/bin/python -m equity_research.memo_report OMER --db outputs/historical-tests/runs/<run>/research.sqlite3 -o omer_memo.html
"""
import argparse
import html
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CASE_ORDER = ['Bear', 'Base', 'Bull', 'No improvement']
# Colors follow the scenario, never its rank (fixed categorical slots).
CASE_COLORS = {'Bear': '#eb6834', 'Base': '#2a78d6', 'Bull': '#1baf7a', 'No improvement': '#a3a29b'}
STATUS_LABELS = {'verified_text': 'Quote verified in source text', 'verified_excerpt': 'Quote verified in provider excerpt', 'visual_needs_check': 'From a chart/table image — check',
                 'text_not_verified': 'Not matched to source text', 'unlocated': 'Source not located'}
# Same inline citation markers as document_research.NOTE_MARKERS, plus review (R...) note ids.
NOTE_MARKERS = re.compile(r'\s*\((?:[NR][0-9a-f]{12}(?:,\s*)?)+\)')


# ---------------------------------------------------------------- data shaping
def cases(valuation):
    """Scenario cases in a stable order: Bear, Base, Bull, then No improvement when modeled."""
    if not valuation:
        return []
    rows = list(valuation.get('dcf') or [])
    if valuation.get('no_improvement_case'):
        rows.append(valuation['no_improvement_case'])
    order = {name: i for i, name in enumerate(CASE_ORDER)}
    return sorted(rows, key=lambda case: order.get(case.get('case'), len(order)))


def scenario_rows(valuation):
    """Per-case value per share against the dated reference price.

    Upside is recomputed from value and price so every surface agrees. A case the model
    could not value keeps value None and carries its reason. A case whose equity value was
    negative and floored at zero is labelled, so a chart bar at zero is not misread.
    """
    price = (valuation or {}).get('price')
    rows = []
    for case in cases(valuation):
        value = case.get('value_per_share')
        raw = case.get('raw_equity_value')
        floored = bool(case.get('equity_floor_applied')) or (value == 0 and raw is not None and raw < 0)
        rows.append({
            'case': case.get('case'),
            'value_per_share': value,
            'price': price,
            'upside': (value / price - 1) if value is not None and price else None,
            'floored_at_zero': floored,
            'first_positive_fcff_year': case.get('first_positive_fcff_year'),
            'indicative_funding_gap': case.get('indicative_funding_gap'),
            'discount_rate': case.get('discount_rate'),
            'terminal_growth': case.get('terminal_growth'),
            'terminal_share': case.get('terminal_share'),
            'reason': case.get('reason') or (case.get('status') if value is None else None),
        })
    return rows


def fcff_rows(valuation):
    """Long-format forecast path: one row per case and forecast year."""
    rows = []
    for case in cases(valuation):
        for year in case.get('forecast') or []:
            if year.get('fcff') is None:
                continue
            rows.append({'case': case.get('case'), 'year': int(year['year']), 'fcff': float(year['fcff']),
                         'revenue': year.get('revenue'), 'ebit': year.get('ebit')})
    return rows


def evidence_rows(memo):
    """Citations per memo section, joined to the saved source index (deduplicated per section)."""
    index = memo.get('source_index') or {}
    rows = []
    for section in memo.get('sections') or []:
        for note_id in dict.fromkeys(section.get('note_ids') or []):
            item = index.get(note_id)
            if not item:
                continue
            rows.append({'section': section.get('heading'), 'note_id': note_id, 'status': item.get('evidence_status'),
                         'date': item.get('published_at'), 'title': item.get('title'), 'page': item.get('page'),
                         'statement': item.get('statement'), 'url': item.get('url')})
    return rows


VERIFIED = ('verified_text', 'verified_excerpt')


def verified_count(counts):
    return sum(counts.get(status, 0) for status in VERIFIED)


def shorten(text, limit=420):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0] + ' …'


def evidence_summary(memo):
    counts = {}
    for item in (memo.get('source_index') or {}).values():
        status = item.get('evidence_status') or 'unknown'
        counts[status] = counts.get(status, 0) + 1
    return counts


def clean(text):
    return NOTE_MARKERS.sub('', str(text or ''))


# ---------------------------------------------------------------- formatting
def money(value, currency='', decimals=1):
    if value is None:
        return '—'
    magnitude = abs(value)
    scale, suffix = (1e12, 'tn') if magnitude >= 1e12 else (1e9, 'bn') if magnitude >= 1e9 else (1e6, 'm') if magnitude >= 1e6 else (1, '')
    return f"{currency + ' ' if currency else ''}{value / scale:,.{decimals}f}{suffix}"


def pct(value, signed=True):
    if value is None:
        return '—'
    return f'{value:+.0%}' if signed else f'{value:.1%}'


def _e(value):
    return html.escape('' if value is None else str(value), quote=True)


def _safe_url(url):
    return url if isinstance(url, str) and url.startswith(('https://', 'http://')) else None


# ---------------------------------------------------------------- SVG charts (no JS, prints cleanly)
def svg_scenarios(valuation, width=640):
    rows = [r for r in scenario_rows(valuation) if r['value_per_share'] is not None]
    if not rows:
        return '<p class="muted">No scenario produced a numerical value per share.</p>'
    price = valuation.get('price')
    currency = valuation.get('currency', '')
    top = max([r['value_per_share'] for r in rows] + [price or 0]) * 1.15 or 1
    bar_h, gap, left, right = 30, 14, 120, 150
    height = len(rows) * (bar_h + gap) + 40
    plot_w = width - left - right
    x = lambda v: left + plot_w * (v / top)
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Value per share by scenario versus current price" class="chart">']
    for i, r in enumerate(rows):
        y = 10 + i * (bar_h + gap)
        w = max(x(r['value_per_share']) - left, 2)
        label = f"{currency} {r['value_per_share']:,.2f}  ({pct(r['upside'])})"
        if r['floored_at_zero']:
            label = f'{currency} 0.00  (equity < 0, floored)'
        parts.append(f'<text x="{left - 10}" y="{y + bar_h * 0.68}" text-anchor="end" class="axis">{_e(r["case"])}</text>')
        parts.append(f'<rect x="{left}" y="{y}" width="{w:.1f}" height="{bar_h}" rx="4" fill="{CASE_COLORS.get(r["case"], "#6250d6")}"><title>{_e(r["case"])}: {_e(label)}</title></rect>')
        parts.append(f'<text x="{left + w + 8:.1f}" y="{y + bar_h * 0.68}" class="value">{_e(label)}</text>')
    if price:
        px = x(price)
        bottom = len(rows) * (bar_h + gap) + 4
        parts.append(f'<line x1="{px:.1f}" x2="{px:.1f}" y1="2" y2="{bottom}" class="price"/>')
        parts.append(f'<text x="{px:.1f}" y="{bottom + 16}" text-anchor="middle" class="axis">Price {currency} {price:,.2f}</text>')
    parts.append('</svg>')
    return ''.join(parts)


def svg_fcff(valuation, width=640, height=260):
    rows = fcff_rows(valuation)
    if not rows:
        return '<p class="muted">No forecast cash-flow path is saved for this memo.</p>'
    currency = valuation.get('currency', '')
    years = sorted({r['year'] for r in rows})
    values = [r['fcff'] for r in rows] + [0]
    low, high = min(values), max(values)
    span = (high - low) or 1
    low, high = low - span * 0.08, high + span * 0.08
    left, right, top, bottom = 70, 20, 12, 34
    pw, ph = width - left - right, height - top - bottom
    x = lambda year: left + (pw * (years.index(year) / max(len(years) - 1, 1)))
    y = lambda v: top + ph * (1 - (v - low) / (high - low))
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Forecast free cash flow to the firm by scenario" class="chart">']
    for tick in (low + (high - low) * k / 4 for k in range(5)):
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(tick):.1f}" y2="{y(tick):.1f}" class="grid"/>')
        parts.append(f'<text x="{left - 6}" y="{y(tick) + 4:.1f}" text-anchor="end" class="axis">{_e(money(tick))}</text>')
    parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(0):.1f}" y2="{y(0):.1f}" class="zero"/>')
    for year in years:
        parts.append(f'<text x="{x(year):.1f}" y="{height - 12}" text-anchor="middle" class="axis">{year}</text>')
    for name in [c for c in CASE_ORDER if any(r['case'] == c for r in rows)] + sorted({r['case'] for r in rows} - set(CASE_ORDER)):
        series = sorted((r for r in rows if r['case'] == name), key=lambda r: r['year'])
        color = CASE_COLORS.get(name, '#6250d6')
        points = ' '.join(f"{x(r['year']):.1f},{y(r['fcff']):.1f}" for r in series)
        parts.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2"/>')
        for r in series:
            parts.append(f'<circle cx="{x(r["year"]):.1f}" cy="{y(r["fcff"]):.1f}" r="3.5" fill="{color}"><title>{_e(name)} {r["year"]}: {_e(money(r["fcff"], currency))}</title></circle>')
    parts.append('</svg>')
    legend = ''.join(f'<span><i style="background:{CASE_COLORS.get(c, "#6250d6")}"></i>{_e(c)}</span>'
                     for c in CASE_ORDER if any(r['case'] == c for r in rows))
    return ''.join(parts) + f'<div class="legend">{legend}</div>'


# ---------------------------------------------------------------- HTML memo
CSS = '''
:root{--bg:#f6f6f4;--card:#fff;--ink:#0b0b0b;--ink2:#52514e;--line:#e3e2de;--accent:#2a78d6}
@media (prefers-color-scheme:dark){:root{--bg:#141413;--card:#1d1d1c;--ink:#f0efec;--ink2:#c3c2b7;--line:#383835;--accent:#3987e5}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 16px 60px}header h1{font-size:26px;line-height:1.25;margin:4px 0 8px}
.eyebrow{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink2)}.muted{color:var(--ink2)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:18px 0}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px}.kpi b{display:block;font-size:20px}
.kpi span{font-size:12px;color:var(--ink2)}section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 20px;margin:14px 0}
h2{font-size:17px;margin:0 0 10px}h3{font-size:15px;margin:16px 0 4px}table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.chart{width:100%;height:auto}.chart .axis{font-size:12px;fill:var(--ink2)}.chart .value{font-size:12px;fill:var(--ink)}
.chart .grid{stroke:var(--line);stroke-width:1}.chart .zero{stroke:var(--ink2);stroke-width:1}.chart .price{stroke:var(--ink);stroke-width:1.5;stroke-dasharray:5 4}
.legend{display:flex;gap:16px;font-size:12px;color:var(--ink2);margin-top:4px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
.tag{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;border:1px solid var(--line);color:var(--ink2);white-space:nowrap}
.tag.verified_text,.tag.verified_excerpt{border-color:#0ca30c;color:#0ca30c}.tag.text_not_verified,.tag.unlocated{border-color:#d03b3b;color:#d03b3b}
.tag.visual_needs_check{border-color:#c98500;color:#c98500}a{color:var(--accent)}p{margin:6px 0 10px}
@media print{body{background:#fff}section{break-inside:avoid;border-color:#ccc}}
'''


def render_html(memo, ticker=None, generated_at=None):
    """Self-contained one-page memo: classification, valuation charts, prose and cited evidence."""
    valuation = memo.get('valuation') or {}
    currency = valuation.get('currency', '')
    ticker = ticker or valuation.get('ticker') or ''
    generated_at = generated_at or datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    scen = scenario_rows(valuation)
    base = next((r for r in scen if r['case'] == 'Base'), None)
    opportunity = memo.get('opportunity') or {}
    counts = evidence_summary(memo)
    total_notes = sum(counts.values())
    verified = verified_count(counts)

    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
           f'<title>{_e(ticker)} research memo</title><style>{CSS}</style></head><body><main>']
    profile = memo.get('research_profile') or memo.get('version') or ''
    out.append('<header>')
    out.append(f'<div class="eyebrow">{_e(ticker)} · information cutoff {_e(memo.get("as_of"))}'
               f'{" · historical replay" if memo.get("historical_test") else ""} · {_e(profile)}</div>')
    out.append(f'<h1>{_e(memo.get("title"))}</h1>')
    out.append('<p class="muted">Machine-drafted research memo for human review. All forward values are assumption-driven scenarios, not forecasts or recommendations.</p>')
    out.append('</header><div class="kpis">')
    kpis = [('Reference price', f"{currency} {valuation['price']:,.2f}" if valuation.get('price') else '—', valuation.get('price_date') or ''),
            ('Market cap', money(valuation.get('market_cap'), currency), 'shares × price'),
            ('Base case value', f"{currency} {base['value_per_share']:,.2f}" if base and base['value_per_share'] is not None else '—',
             (pct(base['upside']) + ' vs price') if base and base['upside'] is not None else 'not valued'),
            ('Cited notes verified', f'{verified}/{total_notes}' if total_notes else '—', 'exact-text match in source')]
    for label, value, sub in kpis:
        out.append(f'<div class="kpi"><span>{_e(label)}</span><b>{_e(value)}</b><span>{_e(sub)}</span></div>')
    out.append('</div>')

    if opportunity:
        out.append('<section><h2>Classification</h2>')
        out.append(f'<p><span class="tag">{_e(str(opportunity.get("opportunity_type", "")).replace("_", " "))}</span> '
                   f'<span class="tag">downside protection: {_e(opportunity.get("downside_protection"))}</span></p>')
        out.append(f'<p>{_e(clean(opportunity.get("rationale")))}</p>')
        for label, key in (('Value realization', 'realization_path'), ('No-improvement judgment', 'no_improvement_judgment')):
            if opportunity.get(key):
                out.append(f'<p><b>{label}.</b> {_e(clean(opportunity[key]))}</p>')
        out.append('</section>')

    if scen:
        out.append('<section><h2>Valuation scenarios</h2>')
        out.append('<h3>Value per share vs. price</h3>' + svg_scenarios(valuation, width=900))
        out.append('<h3>Forecast free cash flow to the firm</h3>' + svg_fcff(valuation, width=900, height=300))
        out.append('<table><thead><tr><th>Case</th><th class="n">Value / share</th><th class="n">vs price</th><th class="n">Discount rate</th>'
                   '<th class="n">Terminal growth</th><th class="n">Terminal share of EV</th><th>First positive FCFF</th><th class="n">Funding gap</th></tr></thead><tbody>')
        for r in scen:
            value = '—' if r['value_per_share'] is None else f"{r['value_per_share']:,.2f}" + (' *' if r['floored_at_zero'] else '')
            out.append(f'<tr><td>{_e(r["case"])}</td><td class="n">{_e(value)}</td><td class="n">{_e(pct(r["upside"]))}</td>'
                       f'<td class="n">{_e(pct(r["discount_rate"], False))}</td><td class="n">{_e(pct(r["terminal_growth"], False))}</td>'
                       f'<td class="n">{_e(pct(r["terminal_share"], False))}</td><td>{_e(r["first_positive_fcff_year"] or ("—" if r["indicative_funding_gap"] is None else "not within horizon"))}</td>'
                       f'<td class="n">{_e(money(r["indicative_funding_gap"], currency))}</td></tr>')
        out.append('</tbody></table>')
        notes = []
        if any(r['floored_at_zero'] for r in scen):
            notes.append('* Modeled equity value was negative (claims exceed enterprise value); value per share is floored at zero.')
        notes += [f"{r['case']}: not valued — {r['reason']}" for r in scen if r['value_per_share'] is None and r['reason']]
        notes += list(valuation.get('warnings') or [])[:3]
        for note in notes:
            out.append(f'<p class="muted">{_e(note)}</p>')
        out.append('</section>')

    out.append('<section><h2>Memo</h2>')
    for section in memo.get('sections') or []:
        out.append(f'<h3>{_e(section.get("heading"))}</h3>')
        for para in [p for p in clean(section.get('body')).split('\n') if p.strip()]:
            out.append(f'<p>{_e(para)}</p>')
    out.append('</section>')

    rows = evidence_rows(memo)
    out.append('<section><h2>Evidence cited</h2>')
    if counts:
        out.append('<p class="muted">' + _e(' · '.join(f'{n} {STATUS_LABELS.get(s, s).lower()}' for s, n in counts.items())) + '</p>')
    if rows:
        out.append('<table><thead><tr><th>Section</th><th>Observation</th><th>Source</th><th>Status</th></tr></thead><tbody>')
        for r in rows:
            url = _safe_url(r['url'])
            title = f'<a href="{_e(url)}" rel="noopener noreferrer">{_e(r["title"])}</a>' if url else _e(r['title'])
            page = f' · p.{_e(r["page"])}' if r['page'] else ''
            out.append(f'<tr><td>{_e(r["section"])}</td><td>{_e(shorten(r["statement"]))}</td><td>{title}<br><span class="muted">{_e(r["date"] or "date unverified")}{page}</span></td>'
                       f'<td><span class="tag {_e(r["status"])}">{_e(STATUS_LABELS.get(r["status"], r["status"] or "unknown"))}</span></td></tr>')
        out.append('</tbody></table>')
    else:
        out.append('<p class="muted">No source index was saved with this memo.</p>')
    out.append('</section>')

    unresolved = (memo.get('review') or {}).get('unresolved') or []
    if unresolved:
        out.append('<section><h2>Unresolved after analyst challenge</h2><ul>' + ''.join(f'<li>{_e(clean(u))}</li>' for u in unresolved) + '</ul></section>')
    out.append(f'<p class="muted">Generated {_e(generated_at)} by Agentic Equity Research from a saved memo; no model or market-data call was made to produce this page. Not investment advice.</p>')
    out.append('</main></body></html>')
    return '\n'.join(out)


# ---------------------------------------------------------------- valuation refresh
# The old mechanical template applied the same growth and discount rate to every
# company: Bear -2%/12%, Base +3%/10%, Bull +7%/9%.
_OLD_TEMPLATE = {'Bear': (-0.02, 0.12), 'Base': (0.03, 0.10), 'Bull': (0.07, 0.09)}


def _is_old_template(valuation):
    dcf = valuation.get('dcf') or []
    if valuation.get('operating_dcf') or len(dcf) != 3:
        return False  # model-chosen drivers (agentic DCF) are left exactly as saved
    for case in dcf:
        expected = _OLD_TEMPLATE.get(case.get('case'))
        if not expected or case.get('revenue_growth') is None or case.get('discount_rate') is None:
            return False
        if abs(case['revenue_growth'] - expected[0]) > 1e-9 or abs(case['discount_rate'] - expected[1]) > 1e-9:
            return False
    return True


def refresh_valuation(memo):
    """Recompute template-based DCFs with company-anchored defaults and add multiples.

    Saved memos are never rewritten on disk; this only changes what is displayed.
    The memo prose may still quote the old figures, so the valuation is flagged.
    """
    from . import valuation as model
    v = memo.get('valuation')
    if not isinstance(v, dict) or not v.get('historical'):
        return memo
    if _is_old_template(v):
        v['dcf_superseded'] = [{k: c.get(k) for k in ('case', 'value_per_share', 'upside')} for c in v['dcf']]
        v['dcf'] = model.dcf_cases(v)
        v['dcf_method'] = ('Recomputed with company-anchored assumptions (own revenue history, WACC by currency, '
                           '10-year fade). The memo text may still quote the earlier template values.')
    for case in v.get('dcf') or []:
        forecast = case.get('forecast') or []
        if 'forward' not in case and len(forecast) >= 3 and all('nopat' in y and 'fcff' in y for y in forecast[:3]):
            try:
                case['forward'] = model.forward_multiples(v, forecast)
            except (TypeError, ValueError, ZeroDivisionError):
                pass
    try:
        v['current_multiples'] = model.current_multiples(v)
        v['implied_growth'] = model.implied_growth(v) if not v.get('operating_dcf') else None
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    return memo


# ---------------------------------------------------------------- loading saved memos (read-only)
def _connect_ro(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=30)


def load_memo(db_path, ticker=None):
    """Latest saved memo from a research database, with its source index rebuilt if missing."""
    with closing(_connect_ro(db_path)) as db:
        query = 'SELECT ticker,result,created_at FROM investment_memos' + (' WHERE ticker=?' if ticker else '') + ' ORDER BY created_at DESC LIMIT 1'
        row = db.execute(query, (ticker,) if ticker else ()).fetchone()
        if not row:
            raise ValueError(f'No saved memo{" for " + ticker if ticker else ""} in {db_path}')
        memo = json.loads(row[1])
        if not memo.get('source_index') and memo.get('version') == 'document-notes-v1':
            used = {key for section in memo.get('sections', []) for key in section.get('note_ids', [])}
            notes = db.execute("SELECT dn.result FROM document_notes dn JOIN disclosures d ON d.id=dn.document_id "
                               "WHERE d.issuer_id=? AND dn.version='document-notes-v1' AND dn.status='complete'", ('IMPROVE:' + row[0],)).fetchall()
            memo['source_index'] = {}
            for (result,) in notes:
                note = json.loads(result)
                for obs in note.get('observations', []):
                    if obs.get('note_id') in used:
                        memo['source_index'][obs['note_id']] = dict(title=note.get('title'), url=note.get('url'), published_at=note.get('published_at'),
                                                                     page=obs.get('page'), evidence_status=obs.get('evidence_status'), statement=obs.get('statement'))
    return row[0], refresh_valuation(memo), row[2]


def company_name(memo, ticker):
    """Company name from the valuation snapshot, else the memo title before '(TICKER)' or ':'."""
    valuation = memo.get('valuation') or {}
    name = valuation.get('company') or valuation.get('name')
    if isinstance(name, str) and name.strip():
        return name.strip()
    title = clean(memo.get('title') or '')
    for marker in (f'({ticker}', ':', ' — ', ' - '):
        if marker in title:
            head = title.split(marker, 1)[0].strip(' ,(')
            if head and head.upper() != ticker.upper():
                return head
    return ticker


def summary(memo, ticker):
    """Flat numbers for the results table. Missing values stay None, never zero-filled."""
    valuation = memo.get('valuation') or {}
    rows = {r['case']: r for r in scenario_rows(valuation)}
    counts = evidence_summary(memo)
    out = {'company': company_name(memo, ticker), 'currency': valuation.get('currency'), 'price': valuation.get('price'),
           'price_date': valuation.get('price_date'),
           'classification': str((memo.get('opportunity') or {}).get('opportunity_type') or '').replace('_', ' ') or None,
           'verified': verified_count(counts), 'cited': sum(counts.values()),
           'floored_cases': [name for name, r in rows.items() if r['floored_at_zero']]}
    for name in ('Bear', 'Base', 'Bull'):
        row = rows.get(name) or {}
        out[name.lower()] = row.get('value_per_share')
        out[name.lower() + '_upside'] = row.get('upside')
    base = next((c for c in cases(valuation) if c.get('case') == 'Base'), {})
    forward = base.get('forward') or {}
    now = valuation.get('current_multiples') or {}
    out.update(pe_now=now.get('pe'), ev_fcf_now=now.get('ev_fcf'),
               pe_fwd3=forward.get('pe'), ev_fcf_fwd3=forward.get('ev_fcf'),
               implied_growth=valuation.get('implied_growth'),
               history_growth=base.get('history_revenue_cagr'),
               recomputed=bool(valuation.get('dcf_superseded')))
    return out


def discover(roots):
    """All saved memos under the given data dirs / output folders, newest first."""
    found = []
    for root in roots:
        root = Path(root)
        paths = [root] if root.is_file() else sorted(root.glob('**/research.sqlite3'))
        for path in paths:
            try:
                with closing(_connect_ro(path)) as db:
                    rows = db.execute('SELECT ticker,created_at,result FROM investment_memos ORDER BY created_at DESC').fetchall()
            except sqlite3.Error:
                continue
            for ticker, created_at, result in rows:
                try:
                    memo = refresh_valuation(json.loads(result))
                except ValueError:
                    continue
                valuation = memo.get('valuation') or {}
                schema = (valuation.get('operating_dcf') or {}).get('schema_version')
                found.append({'path': str(path), 'ticker': ticker, 'created_at': created_at, 'as_of': memo.get('as_of'),
                              'title': memo.get('title'), 'profile': memo.get('research_profile') or 'document-notes',
                              'historical': bool(memo.get('historical_test')), 'schema_version': schema,
                              'forecast_years': max((len(c.get('forecast') or []) for c in cases(valuation)), default=0),
                              **summary(memo, ticker)})
    return sorted(found, key=lambda item: item['created_at'] or '', reverse=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Render a saved research memo as a one-page HTML report (no model calls).')
    parser.add_argument('ticker', nargs='?', help='Ticker of the saved memo (latest memo in the database if omitted)')
    parser.add_argument('--db', help='research.sqlite3 to read (default: $EQUITY_RESEARCH_DATA_DIR or ~/Library/Application Support/EquityResearch)')
    parser.add_argument('-o', '--output', help='HTML file to write (default: <ticker>_memo.html)')
    parser.add_argument('--list', action='store_true', help='List saved memos in the data dir and outputs/ instead of rendering')
    args = parser.parse_args(argv)
    import os
    data_dir = Path(os.environ.get('EQUITY_RESEARCH_DATA_DIR', str(Path.home() / 'Library/Application Support/EquityResearch')))
    if args.list:
        for item in discover([data_dir / 'research.sqlite3', REPO / 'outputs']):
            print(f"{item['ticker']:8} cutoff {item['as_of']}  {item['forecast_years']:>2}-period  {item['profile']:16} {item['path']}")
        return 0
    try:
        ticker, memo, _ = load_memo(args.db or data_dir / 'research.sqlite3', args.ticker)
    except (ValueError, sqlite3.Error) as exc:
        parser.exit(1, f'Error: {exc}\n')
    output = Path(args.output or f"{ticker.replace('.', '_')}_memo.html")
    output.write_text(render_html(memo, ticker), encoding='utf-8')
    print(output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
