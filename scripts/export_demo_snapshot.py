"""Build the static in-browser demo: this app on stlite (Streamlit on Pyodide) with a frozen data snapshot.

    .venv/bin/python scripts/export_demo_snapshot.py --out ../showcase/demo/agentic-equity-research \
        [--spec scripts/demo_snapshot.json] [--samples ../showcase/samples]

Writes, into --out:
  index.html   loads a pinned @stlite/browser from a CDN and mounts app.zip (relative URL, any base path)
  app.zip      the app code (streamlit_app.py, app_pages/, equity_research/, .streamlit/) plus snapshot/

snapshot/ holds only what the demo pages read, copied read-only from the saved databases:
  EquityResearch*/research.sqlite3  one per workspace: the chosen memos (memo, valuation, notes and citation
                                 quotes in the memo JSON) and, for the main one, the quality-screen lists.
                                 Raw document text, search indexes, embeddings and the raw diligence
                                 passages are left out.
  screeners/                     saved screener tables (CSV, trimmed: see export_screeners), their list
                                 and the primary-screen engine.
  ask_examples.json              recorded "Ask the filings" answers (scripts/record_demo_answers.py).
  research_log.txt               the log of one finished research run.
  snapshot.json                  data date and the list of included memos (drives the banner).

Third-party articles are not republished: citation quotes and passages from news or aggregator sites are
replaced by a note (title and link stay). SEC filings, government sites and company IR pages are kept.
With --samples, also writes standalone HTML memos (equity_research.memo_report) for the chosen tickers.
No model calls, no network. Source databases are never modified.
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[1]
STLITE_VERSION = '1.12.2'
APP_FILES = ['streamlit_app.py']
# stlite 1.12 crashes on theme fonts given as "'Name':https://..." URLs; the demo names the fonts and index.html
# loads them from Google Fonts instead.
FONT_URL = re.compile(r'''^(\w*[fF]ont) = "'([^']+)':https?://[^"]+"''', re.M)
APP_DIRS = ['app_pages', 'equity_research']
OMITTED = 'Excerpt from a third-party article, not included in the public snapshot. Follow the link to read it.'
# Sources that may be quoted: regulators/governments, and the company's own IR site (relation 'company').
FIRST_PARTY = re.compile(r'(^|\.)(sec\.gov|[a-z0-9-]+\.gov|europa\.eu)$')
MEDIA = re.compile(r'(^|\.)(yahoo\.com|fool\.com|tradingview\.com|quiverquant\.com|gurufocus\.com|exa\.ai|opb\.org|'
                   r'finsee\.ai|publicnow\.com|marketbeat\.com|investing\.com|seekingalpha\.com|reuters\.com|'
                   r'bloomberg\.com|marketwatch\.com|cnbc\.com|ft\.com|wsj\.com|barrons\.com|zacks\.com|'
                   r'benzinga\.com|globenewswire\.com|prnewswire\.com|businesswire\.com|accessnewswire\.com|'
                   r'simplywall\.st|morningstar\.com|nasdaq\.com|msn\.com|google\.com|ncbi\.nlm\.nih\.gov)$')
PAGE_PATHS = ['research', 'results', 'ask', 'primary_screeners', 'screeners', 'quality']
REDIRECT = ('<!doctype html><meta charset="utf-8"><title>Agentic Equity Research</title>'
            '<meta http-equiv="refresh" content="0; url=../"><a href="../">Open the app</a>\n')
ALT_ROWS = 150      # rows kept per alternative-screener table
PRIMARY_ROWS = 100  # top companies kept per primary screen
DROP_MEMO_KEYS = ('diligence', '_usage')  # raw retrieved passages (incl. news text) and token usage


def expand(text, values):
    return str(Path(text.format(**values)).expanduser())


def domain(url):
    return (urlparse(url or '').netloc or '').lower().removeprefix('www.')


def quotable(url, relation='company'):
    """True for regulator/government pages and the company's own documents; False for news and aggregators."""
    host = domain(url)
    if not host:
        return False
    if MEDIA.search(host):
        return False
    return bool(FIRST_PARTY.search(host)) or (relation or 'company') == 'company'


def sanitize_memo(memo, omitted):
    memo = {k: v for k, v in memo.items() if k not in DROP_MEMO_KEYS}
    if isinstance(memo.get('review'), dict):
        memo['review'] = {k: v for k, v in memo['review'].items() if k != '_usage'}
    index = {}
    for key, item in (memo.get('source_index') or {}).items():
        item = dict(item)
        text = item.get('statement') or ''
        if not quotable(item.get('url'), item.get('relation')) and (item.get('kind') == 'source_excerpt' or len(text) > 300):
            item['statement'] = OMITTED
            omitted.append(domain(item.get('url')))
        index[key] = item
    memo['source_index'] = index
    return memo


def sanitize_answers(answers, omitted):
    from equity_research.ask import source_label
    out = []
    for turn in answers:
        passages = []
        for p in turn.get('passages') or []:
            p = {k: p.get(k) for k in ('ticker', 'text', 'title', 'url', 'published_at', 'relation', 'score', 'label')}
            if not quotable(p['url'], p['relation']):
                p['text'] = OMITTED
                omitted.append(domain(p['url']))
            p['source_label'] = source_label(p)
            passages.append(p)
        by_label = {p['label']: p for p in passages}
        citations = []
        for c in turn.get('citations') or []:
            source = by_label.get(c.get('passage'))
            quote = c.get('quote') if source and source['text'] != OMITTED else OMITTED
            citations.append({'passage': c.get('passage'), 'quote': quote, 'verified': c.get('verified'), 'source': source})
        out.append({k: turn.get(k) for k in ('question', 'tickers', 'answer', 'coverage', 'model', 'provider', 'recorded_at')}
                   | {'passages': passages, 'citations': citations})
    return out


def copy_table(src, dst, table, where='', params=()):
    """Copy one table's schema and (filtered) rows from a read-only source connection."""
    sql = src.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if not sql:
        return 0
    dst.execute(sql[0])
    rows = src.execute(f'SELECT * FROM {table} {where}', params).fetchall()
    if rows:
        dst.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)
    return len(rows)


def export_workspace(spec, values, snapshot, omitted, memos):
    source = expand(spec['db'], values)
    target = snapshot / spec['name'] / 'research.sqlite3'
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(Path(source).resolve().as_uri() + '?mode=ro', uri=True, timeout=30)) as src, \
            closing(sqlite3.connect(target)) as dst:
        sql = src.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='investment_memos'").fetchone()
        dst.execute(sql[0])
        columns = [r[1] for r in src.execute('PRAGMA table_info(investment_memos)')]
        for ticker in spec['tickers']:
            row = src.execute('SELECT * FROM investment_memos WHERE ticker=? ORDER BY created_at DESC LIMIT 1', (ticker,)).fetchone()
            if not row:
                raise SystemExit(f"No memo for {ticker} in {source}")
            record = dict(zip(columns, row))
            memo = sanitize_memo(json.loads(record['result']), omitted)
            record['result'] = json.dumps(memo, ensure_ascii=False)
            dst.execute(f"INSERT INTO investment_memos ({','.join(columns)}) VALUES ({','.join('?' * len(columns))})",
                        [record[c] for c in columns])
            valuation = memo.get('valuation') or {}
            memos.append({'ticker': ticker, 'company': valuation.get('company') or ticker, 'workspace': spec['name'],
                          'cutoff': memo.get('as_of'), 'written': str(record.get('created_at') or '')[:10],
                          'run': spec.get('label', 'Research run')})
        for table in spec.get('tables', []):
            copy_table(src, dst, table)
        dst.commit()
        dst.execute('VACUUM')
    return target


def clean_log(path, limit=400):
    """Research log without repeated status lines or local paths."""
    lines, last = [], None
    for line in Path(path).read_text(errors='replace').splitlines():
        text = line.strip()
        body = re.sub(r'^\d\d:\d\d:\d\d\s+', '', text)
        if not text or body == last or '/Users/' in text or 'http' in text or re.search(r'\bsk-|token|key', text, re.I):
            continue
        last = body
        lines.append(text)
    return '\n'.join(lines[-limit:]) + '\n'


def export_screeners(folder, target, keep_tickers=()):
    """Saved screener tables, trimmed: the demo shows how the screens work, it does not republish the dataset.

    Alternative screeners: at most ALT_ROWS rows each (in saved order). Primary screens: metrics.csv keeps only
    the top PRIMARY_ROWS companies of each screen, ranked by that screen's own rule (primary_screens.SCREENS),
    plus any names in keep_tickers (the quality list)."""
    import importlib.util
    import pandas as pd
    folder = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    screens = json.loads((folder / 'screeners.json').read_text())
    keep = ('id', 'slug', 'name', 'criteria', 'results', 'rows', 'as_of', 'note', 'inputs')
    listed, counts = [], {}
    for s in screens:
        s = {k: s[k] for k in keep if k in s}
        src = folder / s['results']
        if src.exists():
            table = pd.read_csv(src)
            (target / s['results']).parent.mkdir(parents=True, exist_ok=True)
            if len(table) > ALT_ROWS:
                s['note'] = ((s.get('note') or '') + f' Snapshot shows the first {ALT_ROWS} of {len(table):,} saved rows.').strip()
                table = table.head(ALT_ROWS)
            table.to_csv(target / s['results'], index=False)
            s['rows'] = len(table)
            counts[s['name']] = len(table)
        listed.append(s)
    (target / 'screeners.json').write_text(json.dumps(listed, indent=1))
    engine = folder / 'primary_screens.py'
    if engine.exists():
        shutil.copy2(engine, target / 'primary_screens.py')
        shutil.copy2(folder / 'primary_lists.json', target / 'primary_lists.json')
        primary, out = folder / 'screener_results' / 'primary', target / 'screener_results' / 'primary'
        out.mkdir(parents=True, exist_ok=True)
        if (primary / 'index_etfs.csv').exists():
            shutil.copy2(primary / 'index_etfs.csv', out / 'index_etfs.csv')
        status = json.loads((primary / 'status.json').read_text()) if (primary / 'status.json').exists() else {}
        status = {k: v for k, v in status.items() if k != 'pid'} | {'state': 'done'}
        if (primary / 'metrics.csv').exists():
            spec = importlib.util.spec_from_file_location('primary_screens_export', engine)
            ps = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(ps)
            metrics = pd.read_csv(primary / 'metrics.csv')
            chosen = set(metrics['Ticker'][metrics['Ticker'].isin(set(keep_tickers))])
            for screen in ps.SCREENS:
                chosen |= set(ps.screen(metrics, screen)['Ticker'].head(PRIMARY_ROWS))
            trimmed = metrics[metrics['Ticker'].isin(chosen)]
            trimmed.to_csv(out / 'metrics.csv', index=False)
            status['full_universe'] = len(metrics)
            counts['primary metrics.csv'] = f'{len(trimmed):,} of {len(metrics):,}'
        (out / 'status.json').write_text(json.dumps(status, indent=1))
    return counts


def demo_config():
    """The app's .streamlit/config.toml with font URLs replaced by plain font names."""
    text = (REPO / '.streamlit' / 'config.toml').read_text()
    return FONT_URL.sub(lambda m: f"{m[1]} = \"'{m[2]}', {'serif' if 'heading' in m[1].lower() else 'sans-serif'}\"", text)


def build_zip(snapshot, path):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in APP_FILES:
            z.write(REPO / name, name)
        z.writestr('.streamlit/config.toml', demo_config())
        for folder in APP_DIRS:
            for file in sorted((REPO / folder).rglob('*.py')):
                z.write(file, file.relative_to(REPO).as_posix())
        for file in sorted(snapshot.rglob('*')):
            if file.is_file():
                z.write(file, 'snapshot/' + file.relative_to(snapshot).as_posix())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--spec', default=str(REPO / 'scripts' / 'demo_snapshot.json'))
    parser.add_argument('--out', required=True, help='static site folder (index.html + app.zip)')
    parser.add_argument('--project', default=str(REPO), help='checkout whose outputs/ holds the saved runs')
    parser.add_argument('--data-dir', default=os.environ.get('EQUITY_RESEARCH_DATA_DIR', str(Path.home() / 'Library/Application Support/EquityResearch')))
    parser.add_argument('--screeners-dir', default=os.environ.get('EQUITY_RESEARCH_SCREENERS_DIR', str(Path.home() / 'SynologyDrive/Python_3/DataScience')))
    parser.add_argument('--as-of', default=date.today().isoformat(), help='date shown in the banner')
    parser.add_argument('--samples', help='also write standalone HTML memos here (<TICKER>_memo.html)')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(REPO))

    spec = json.loads(Path(args.spec).read_text())
    values = {'data': args.data_dir, 'project': args.project, 'repo': str(REPO), 'home': str(Path.home())}
    out = Path(args.out).expanduser()
    work = out / '.build'
    shutil.rmtree(work, ignore_errors=True)
    snapshot = work / 'snapshot'
    snapshot.mkdir(parents=True)

    omitted, memos, dbs = [], [], {}
    for workspace in spec['workspaces']:
        path = export_workspace(workspace, values, snapshot, omitted, memos)
        dbs.update({t: path for t in workspace['tickers']})
    answers = json.loads(Path(expand(spec['ask_answers'], values)).read_text())
    answers = [a for a in answers if set(a.get('tickers') or ()) <= set(dbs)]  # only companies with a memo in the demo
    (snapshot / 'ask_examples.json').write_text(json.dumps(sanitize_answers(answers, omitted), ensure_ascii=False))
    if spec.get('log'):
        (snapshot / 'research_log.txt').write_text(clean_log(expand(spec['log']['path'], values)))
    quality = []
    with closing(sqlite3.connect(snapshot / 'EquityResearch' / 'research.sqlite3')) as db:
        for table in ('quality_watchlist', 'quality_imports'):
            if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
                quality += [json.loads(r[0]).get('ticker') for r in db.execute(f'SELECT payload FROM {table}')]
    screener_rows = export_screeners(args.screeners_dir, snapshot / 'screeners', [t for t in quality if t])
    (snapshot / 'snapshot.json').write_text(json.dumps({'as_of': args.as_of, 'memos': memos,
                                                        'log_ticker': (spec.get('log') or {}).get('ticker')}, indent=1))
    leaks = [str(f) for f in snapshot.rglob('*') if f.is_file() and f.suffix in ('.json', '.txt', '.sqlite3')
             and re.search(rb'/Users/|Library/Application Support', f.read_bytes())]
    if leaks:
        raise SystemExit(f'Local paths found in snapshot files: {leaks}')

    build_zip(snapshot, out / 'app.zip')
    version = hashlib.sha256((out / 'app.zip').read_bytes()).hexdigest()[:12]
    page = (REPO / 'demo' / 'index.html').read_text()
    (out / 'index.html').write_text(page.replace('{{STLITE_VERSION}}', STLITE_VERSION).replace('{{APP_VERSION}}', version))
    # Streamlit puts the page in the URL (.../quality); a static host has no such file, so a reload there
    # would 404. A stub per page sends the visitor back to the app.
    for name in PAGE_PATHS:  # each stub reopens that tab (quality opens inside Primary screeners)
        (out / name).mkdir(exist_ok=True)
        (out / name / 'index.html').write_text(REDIRECT.replace('url=../', f'url=../?tab={name}').replace('href="../"', f'href="../?tab={name}"'))

    if args.samples:
        from equity_research import memo_report
        samples = Path(args.samples).expanduser()
        samples.mkdir(parents=True, exist_ok=True)
        for ticker in spec.get('samples', []):
            name = ticker.replace('.', '_') + '_memo.html'
            memo_report.main([ticker, '--db', str(dbs[ticker]), '-o', str(samples / name)])

    snapshot_size = sum(f.stat().st_size for f in snapshot.rglob('*') if f.is_file())
    shutil.rmtree(work)
    print(f"{len(memos)} memos ({', '.join(m['ticker'] for m in memos)}); {len(answers)} recorded answers; "
          f"{len(omitted)} third-party excerpts omitted ({', '.join(sorted(set(omitted))) or 'none'})")
    print('screener rows: ' + '; '.join(f'{k}: {v}' for k, v in screener_rows.items()))
    print(f"snapshot {snapshot_size / 1e6:.1f} MB uncompressed; app.zip {(out / 'app.zip').stat().st_size / 1e6:.1f} MB; "
          f"stlite {STLITE_VERSION}; version {version}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
