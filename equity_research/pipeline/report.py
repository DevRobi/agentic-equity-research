"""Stage 8 (ranked list + Excel with live formulas), 9 (refresh) and 10 (outcomes). No AI."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .. import improvement
from . import score, store

REFRESH_PRICE_MOVE = 0.15


# ---------- 8: rank and snapshot ----------

def rank(db, snapshot=True):
    rows = score.rank_rows(db)
    if snapshot:
        stamp = store.now()
        with db:
            for i, r in enumerate(rows, 1):
                s = store.latest_score(db, r['ticker'])
                market = _market(s)
                v = r.get('valuation') or {}
                db.execute('INSERT INTO pl_snapshots(ticker,created_at,rank,price,price_currency,value,upside,priority,payload) '
                           'VALUES(?,?,?,?,?,?,?,?,?)',
                           (r['ticker'], stamp, i, market.get('price'), market.get('currency'), v.get('expected_value'),
                            v.get('upside'), r['priority'], json.dumps({k: r[k] for k in ('lane', 'confidence', 'short_verdict')})))
    return rows


def _market(score_payload):
    """Quote-currency price at scoring time, read back from the fact pack's market line."""
    pack = (score_payload or {}).get('factpack', '')
    m = re.search(r'Price ([\d,.eE+-]+) ([A-Z]{3})', pack)
    if not m:
        return {}
    try:
        return {'price': float(m.group(1).replace(',', '')), 'currency': m.group(2)}
    except ValueError:
        return {}


def export_excel(db, path, top=50):
    """Ranking sheet + one model sheet per company. Values are live formulas: edit an assumption, values update."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    rows = score.rank_rows(db)
    wb = Workbook()
    ws = wb.active
    ws.title = 'Ranking'
    head = ['Rank', 'Ticker', 'Name', 'Lane', 'Priority', 'Price', 'Currency', 'Expected value', 'Upside', 'Bear',
            'Base', 'Bull', 'Bear upside', 'Confidence', 'Data', 'Short verdict', 'Red flags', 'Thesis', 'Deep base upside']
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='1F3A5F')
    used = set()
    for i, r in enumerate(rows, 1):
        v = r.get('valuation') or {}
        name = (store.identity(db, r['ticker']).get('profile') or {}).get('longName') or r['ticker']
        line = i + 1
        sheet = None
        if i <= top and v.get('cases'):
            sheet = re.sub(r'[^A-Za-z0-9]', '_', r['ticker'])[:28]
            while sheet in used:
                sheet += '_'
            used.add(sheet)
            _model_sheet(wb, sheet, r, name, db)
        ref = (lambda cell: f"='{sheet}'!{cell}") if sheet else None
        ws.append([i, r['ticker'], name, r.get('lane'), r['priority'],
                   ref('C7') if sheet else v.get('price'), v.get('currency'),
                   ref('C22') if sheet else v.get('expected_value'),
                   f'=IF(F{line}>0,H{line}/F{line}-1,"")',
                   ref('C18') if sheet else None, ref('D18') if sheet else None, ref('E18') if sheet else None,
                   f'=IF(F{line}>0,J{line}/F{line}-1,"")' if sheet else None,
                   r.get('confidence'), r.get('data_status'), r.get('short_verdict'),
                   '; '.join(r.get('red_flags') or [])[:300], (r.get('thesis') or '')[:500],
                   (r.get('deep') or {}).get('base_upside')])
        if sheet:
            ws.cell(line, 2).hyperlink = f"#'{sheet}'!A1"
            ws.cell(line, 2).font = Font(color='1F5FBF', underline='single')
        for col in (9, 13, 19):
            ws.cell(line, col).number_format = '0%'
        for col in (6, 8, 10, 11, 12):
            ws.cell(line, col).number_format = '#,##0.0000'
    for col, width in zip(range(1, 20), (6, 11, 30, 12, 9, 11, 9, 13, 9, 11, 11, 11, 10, 10, 12, 12, 40, 70, 12)):
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = 'C2'
    notes = wb.create_sheet('Method')
    for line in (
            'Universe research pipeline: ranked list. Generated ' + date.today().isoformat() + '.',
            'Priority = expected upside x confidence x quality, minus red flags; halved for data needing review; '
            'short-seller downgrade halves it, veto removes it.',
            'Model sheets: the model chose the assumptions (blue cells); every value is a live Excel formula.',
            'Value per share = (year-5 FCF x exit EV/FCF + cumulative 5-year FCF + net cash today) / shares today, '
            'discounted 5 years. All in the reporting currency; price converted at the FX rate shown.',
            'This is a research ranking for human review, not investment advice and not an expected return.'):
        notes.append([line])
    notes.column_dimensions['A'].width = 140
    for c in notes['A']:
        c.alignment = Alignment(wrap_text=True)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _model_sheet(wb, title, r, name, db):
    from openpyxl.styles import Font, PatternFill
    v = r['valuation']
    ws = wb.create_sheet(title)
    blue = Font(color='1F4FBF')
    ws['A1'] = f"{name} ({r['ticker']})"
    ws['A1'].font = Font(bold=True, size=13)
    ws['A2'] = (r.get('thesis') or '')[:900]
    ws['A4'], ws['C4'] = 'Base revenue (FY ' + str(v.get('base_period')) + ')', v.get('base_revenue')
    ws['A5'], ws['C5'] = 'Shares outstanding', v.get('shares')
    ws['A6'], ws['C6'] = 'Net cash (latest FY)', v.get('net_cash')
    ws['A7'], ws['C7'] = f"Price ({v.get('currency')}, converted)", v.get('price')
    ws['A8'], ws['C8'] = 'Discount rate', v.get('discount_rate')
    ws['A9'], ws['C9'] = 'Years', score.YEARS
    for cell in ('C4', 'C5', 'C6', 'C7', 'C8'):
        ws[cell].font = blue
    ws['A11'], ws['C11'], ws['D11'], ws['E11'] = 'Case', 'Bear', 'Base', 'Bull'
    labels = [('Revenue CAGR', 'revenue_cagr', '0.0%'), ('FCF margin, year 5', 'fcf_margin', '0.0%'),
              ('Exit EV / FCF', 'exit_ev_to_fcf', '0.0'), ('Probability', 'probability', '0%')]
    for i, (label, key, fmt) in enumerate(labels):
        row = 12 + i
        ws[f'A{row}'] = label
        for col, case in zip('CDE', ('bear', 'base', 'bull')):
            ws[f'{col}{row}'] = v['cases'][case][key]
            ws[f'{col}{row}'].font = blue
            ws[f'{col}{row}'].number_format = fmt
    ws['A16'], ws['A17'], ws['A18'], ws['A19'] = 'FCF year 5', 'Cumulative FCF, years 1-5', 'Value per share', 'Upside vs price'
    for col in 'CDE':
        ws[f'{col}16'] = f'=$C$4*(1+{col}12)^$C$9*{col}13'
        ws[f'{col}17'] = f'=SUMPRODUCT($C$4*(1+{col}12)^{{1,2,3,4,5}}*{col}13)'
        ws[f'{col}18'] = f'=MAX({col}16*{col}14+{col}17+$C$6,0)/$C$5/(1+$C$8)^$C$9'
        ws[f'{col}19'] = f'=IF($C$7>0,{col}18/$C$7-1,"")'
        ws[f'{col}19'].number_format = '0%'
    ws['A21'] = 'Probability check (should be 100%)'
    ws['C21'] = '=SUM(C15:E15)'
    ws['C21'].number_format = '0%'
    ws['A22'], ws['C22'] = 'Expected value per share', '=SUMPRODUCT(C15:E15,C18:E18)/C21'
    ws['A23'], ws['C23'] = 'Expected upside', '=IF(C7>0,C22/C7-1,"")'
    ws['C23'].number_format = '0%'
    ws['A22'].font = ws['C22'].font = Font(bold=True)
    for i, case in enumerate(('bear', 'base', 'bull')):
        ws[f'A{25 + i}'] = f"{case.title()} story: {v['cases'][case].get('story', '')}"[:900]
    # Standardized statements below the model: annual (income, cash flow, balance sheet) and quarterly.
    from .factpack import table, quarterly_table, KEY_QUARTERLY
    from .financials import INCOME, CASHFLOW, BALANCE
    periods, rows, currency, sources = table(db, r['ticker'])
    start = 30
    ws[f'A{start}'] = f"Standardized annual statements ({currency}; sources {', '.join(sources)})"
    ws[f'A{start}'].font = Font(bold=True)
    line = start + 1
    for label, fields in (('Income statement', INCOME), ('Cash flow', CASHFLOW + ('fcf',)), ('Balance sheet', BALANCE + ('total_debt',))):
        ws.cell(line, 1, label).font = Font(bold=True)
        for j, p in enumerate(periods):
            ws.cell(line, 3 + j, p).font = Font(bold=True)
        line += 1
        for f in fields:
            if not any(rows[p].get(f) is not None for p in periods):
                continue
            ws.cell(line, 1, f)
            for j, p in enumerate(periods):
                ws.cell(line, 3 + j, rows[p].get(f)).number_format = '#,##0.00' if f == 'eps_diluted' else '#,##0'
            line += 1
        line += 1
    qp, qr, ttm = quarterly_table(db, r['ticker'])
    if qp:
        ws.cell(line, 1, 'Quarterly').font = Font(bold=True)
        for j, p in enumerate(qp):
            ws.cell(line, 3 + j, p).font = Font(bold=True)
        line += 1
        for f in KEY_QUARTERLY:
            if any(qr[p].get(f) is not None for p in qp):
                ws.cell(line, 1, f)
                for j, p in enumerate(qp):
                    ws.cell(line, 3 + j, qr[p].get(f)).number_format = '#,##0'
                line += 1
    ws.column_dimensions['A'].width = 34
    for col in 'CDEFGHIJKL':
        ws.column_dimensions[col].width = 16


# ---------- 9: refresh ----------

def changed(db, price_move=REFRESH_PRICE_MOVE, quote=None):
    """Survivors to re-score: never scored, new documents or financials since the last score, or a big price move."""
    out = {}
    for t in store.survivors(db):
        s = store.latest_score(db, t)
        if not s:
            out[t] = 'never scored'
            continue
        since = s['_created_at']
        new_docs = db.execute('SELECT count(*) FROM disclosures WHERE issuer_id=? AND created_at>?',
                              (improvement.issuer(t), since)).fetchone()[0]
        if new_docs:
            out[t] = f'{new_docs} new documents'
            continue
        fin = db.execute('SELECT updated_at FROM pl_fin_status WHERE ticker=?', (t,)).fetchone()
        if fin and fin['updated_at'] > since:
            out[t] = 'financials updated'
            continue
        if quote:
            then = _market(s).get('price')
            try:
                current = quote(t)
            except Exception:
                current = None
            if then and current and abs(current / then - 1) > price_move:
                out[t] = f'price moved {current / then - 1:+.0%}'
    return out


def last_price(symbol):
    import yfinance
    closes = yfinance.Ticker(symbol).history(period='5d')['Close'].dropna()
    return float(closes.iloc[-1]) if len(closes) else None


# ---------- 10: outcomes ----------

def outcomes(db, horizons=(90, 180, 365), history=None, benchmark='SPY'):
    """For snapshots at least N days old: return of each company vs the benchmark since the snapshot."""
    if history is None:
        import yfinance

        def history(symbol, start):
            frame = yfinance.Ticker(symbol).history(start=start, auto_adjust=True)['Close'].dropna()
            return [float(x) for x in frame] if len(frame) else []
    today = datetime.now(timezone.utc)
    report = {}
    for days in horizons:
        cutoff = (today - timedelta(days=days)).isoformat()
        runs = db.execute('SELECT MAX(created_at) FROM pl_snapshots WHERE created_at<=?', (cutoff,)).fetchone()[0]
        if not runs:
            report[days] = None
            continue
        snaps = db.execute('SELECT * FROM pl_snapshots WHERE created_at=? ORDER BY rank', (runs,)).fetchall()
        start = runs[:10]
        bench = history(benchmark, start)
        bench_return = bench[-1] / bench[0] - 1 if len(bench) > 1 else None
        rows = []
        for s in snaps:
            series = history(s['ticker'], start)
            if len(series) < 2:
                continue
            ret = series[-1] / series[0] - 1
            rows.append({'ticker': s['ticker'], 'rank': s['rank'], 'priority': s['priority'], 'return': ret,
                         'excess': ret - bench_return if bench_return is not None else None})
        report[days] = {'snapshot': runs, 'benchmark_return': bench_return, 'rows': rows, 'summary': summarize(rows)}
    return report


def summarize(rows):
    rows = [r for r in rows if r['excess'] is not None]
    if len(rows) < 4:
        return {'companies': len(rows)}
    rows = sorted(rows, key=lambda r: -r['priority'])
    size = max(1, len(rows) // 5)
    quintiles = [rows[i * size:(i + 1) * size] if i < 4 else rows[4 * size:] for i in range(5)]
    mean = lambda xs: sum(xs) / len(xs) if xs else None
    return {'companies': len(rows),
            'top_quintile_excess': mean([r['excess'] for r in quintiles[0]]),
            'bottom_quintile_excess': mean([r['excess'] for r in quintiles[-1]]),
            'quintile_excess': [mean([r['excess'] for r in q]) for q in quintiles],
            'rank_correlation': spearman([r['priority'] for r in rows], [r['excess'] for r in rows])}


def spearman(xs, ys):
    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        out = [0] * len(values)
        for rank, i in enumerate(order):
            out[i] = rank
        return out
    rx, ry = ranks(xs), ranks(ys)
    n = len(xs)
    d = sum((a - b) ** 2 for a, b in zip(rx, ry))
    return 1 - 6 * d / (n * (n * n - 1)) if n > 1 else None


def outcomes_markdown(report):
    lines = ['# Pipeline outcomes', '', 'Return since each ranking snapshot vs SPY (price only, adjusted closes). '
             'Early results are noise; judge calibration after several quarters.', '']
    for days, data in report.items():
        lines.append(f'## {days} days')
        if not data:
            lines += ['No snapshot that old yet.', '']
            continue
        s = data['summary']
        lines.append(f"Snapshot {data['snapshot'][:10]} · SPY {data['benchmark_return']:+.1%} · {s.get('companies', 0)} companies")
        if 'rank_correlation' in s:
            lines.append(f"Top quintile excess {s['top_quintile_excess']:+.1%} · bottom {s['bottom_quintile_excess']:+.1%} · "
                         f"rank correlation {s['rank_correlation']:+.2f}")
        lines.append('')
        lines.append('| rank | ticker | priority | return | excess |')
        lines.append('|---|---|---|---|---|')
        for r in data['rows'][:30]:
            lines.append(f"| {r['rank']} | {r['ticker']} | {r['priority']:.2f} | {r['return']:+.1%} | "
                         f"{(r['excess'] if r['excess'] is not None else 0):+.1%} |")
        lines.append('')
    return '\n'.join(lines)
