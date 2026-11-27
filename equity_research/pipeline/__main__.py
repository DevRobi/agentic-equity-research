"""Command line for the universe research pipeline.

  python -m equity_research.pipeline import screen.xlsx         # stage 1: Capital IQ screen export
  python -m equity_research.pipeline add CXZ.AX PESI            # or add tickers by hand
  python -m equity_research.pipeline run                        # stages 2-8, resumable; stops at usage limits
  python -m equity_research.pipeline run --deep                 # ... and queue deep research for the top ~15%
  python -m equity_research.pipeline refresh                    # stage 9: re-score only what changed
  python -m equity_research.pipeline outcomes                   # stage 10: scores vs realized returns
  python -m equity_research.pipeline status

Individual stages: rules, identity, triage, ir, filings, financials, score, short, deep, rank.
Models per pass: EQUITY_RESEARCH_TRIAGE_MODEL, EQUITY_RESEARCH_EXTRACT_MODEL, EQUITY_RESEARCH_SCORE_MODEL (Haiku), EQUITY_RESEARCH_SHORT_MODEL (Opus).
Optional keys: EDINET_API_KEY (Japan), OPENDART_API_KEY (Korea). SEC_USER_AGENT for SEC requests.
"""
import logging
logging.getLogger('pypdf').setLevel(logging.ERROR)  # PDF font warnings flood the logs
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

from .. import app
from . import filings, financials, identity, report, score, store, triage, universe

DATA_DIR = os.environ.get('EQUITY_RESEARCH_DATA_DIR', str(Path.home() / 'Library/Application Support/EquityResearch'))
OUTPUT = Path(__file__).resolve().parents[2] / 'outputs' / 'pipeline'


RUN = {}  # live run state, mirrored to <data dir>/pipeline-run.json for the app's Pipeline page


def say(message):
    print(message, flush=True)
    if RUN:
        if str(message).startswith('--- '):
            RUN['stage'] = str(message)[4:]
        RUN.update(last=str(message)[:300], updated=store.now())
        _write_state()


def _write_state():
    try:
        path = Path(RUN['path'])
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps({k: v for k, v in RUN.items() if k != 'path'}))
        tmp.replace(path)
    except OSError:
        pass


def launch(data_dir, args):
    """Start a pipeline command in the background (used by the app). Returns the process id."""
    import subprocess
    log = Path(data_dir) / 'pipeline.log'
    env = {**os.environ, 'EQUITY_RESEARCH_PIPELINE_LOG': str(log)}
    with log.open('a') as out:
        out.write(f'\n=== {store.now()} {" ".join(args)}\n')
        out.flush()
        return subprocess.Popen([sys.executable, '-u', '-m', 'equity_research.pipeline', '--data-dir', str(data_dir), *args],
                                cwd=str(Path(__file__).resolve().parents[2]), env=env, stdout=out, stderr=out,
                                start_new_session=True).pid


def ir(db, root, tickers):
    from .. import ir_mapper
    ir_mapper.initialize(db)
    todo = ir_mapper.due_for_mapping(db, tickers)
    if todo:
        companies = []
        for t in todo:
            profile = store.identity(db, t).get('profile') or {}
            companies.append(ir_mapper.lookup(t, {'name': profile.get('longName'), 'website': profile.get('website')}))
        ir_mapper.map_many(db, companies, progress=say)
    # Agentic harvest: full IR crawl, coverage audit with web search for gaps, and news.
    from . import harvest
    harvest.run(db, root, tickers, contact=os.environ.get('SEC_USER_AGENT', ''), progress=say)


def index(db, root, tickers):
    """Search index (keyword + local multilingual vectors) over each company's stored documents."""
    from .. import retrieval
    for t in tickers:
        try:
            result = retrieval.index(db, root, t)
            say(f'{t}: search index {result}' if not isinstance(result, dict) else
                f"{t}: search index {result.get('passages', result)}")
        except Exception as exc:
            say(f'{t}: search index failed ({str(exc)[:120]})')


def export(db, path=None):
    path = path or OUTPUT / f'ranked-{date.today().isoformat()}.xlsx'
    report.export_excel(db, path)
    say(f'Excel: {path}')
    return path


def print_rank(rows, limit=25):
    say(f"{'#':>3} {'ticker':<11} {'priority':>8} {'upside':>8} {'conf':>5} {'short':<9} lane")
    for i, r in enumerate(rows[:limit], 1):
        v = r.get('valuation') or {}
        up = f"{v['upside']:+.0%}" if v.get('upside') is not None else 'n/a'
        say(f"{i:>3} {r['ticker']:<11} {r['priority']:>8.2f} {up:>8} {r.get('confidence') or 0:>5.2f} "
            f"{r.get('short_verdict') or '-':<9} {r.get('lane')}")


PARALLEL = int(os.environ.get('EQUITY_RESEARCH_PARALLEL', '10'))


def research_company(db, root, ticker):
    """Everything one company needs before its full research: IR harvest and news, filings, search index,
    statements and prices. Runs in its own process, one per company."""
    say(f'--- {ticker}: IR, news and web search'); ir(db, root, [ticker])
    say(f'--- {ticker}: filings'); filings.run(db, root, [ticker], progress=say)
    say(f'--- {ticker}: search index'); index(db, root, [ticker])
    say(f'--- {ticker}: financials'); financials.run(db, [ticker], progress=say, refresh=True)


def run_companies(root, tickers, limit=PARALLEL, command='company'):
    """One worker process per company, at most `limit` at a time. Returns tickers that stopped at a usage limit."""
    import subprocess
    import time
    log = Path(os.environ.get('EQUITY_RESEARCH_PIPELINE_LOG') or Path(root) / 'pipeline.log')
    waiting, running, stopped = list(tickers), {}, []
    while waiting or running:
        while waiting and len(running) < limit and not stopped:
            t = waiting.pop(0)
            out = log.open('a')
            running[t] = (subprocess.Popen([sys.executable, '-u', '-m', 'equity_research.pipeline', '--data-dir', str(root),
                                            *command.split(), t], cwd=str(Path(__file__).resolve().parents[2]),
                                           stdout=out, stderr=out, env={**os.environ, 'EQUITY_RESEARCH_PIPELINE_CHILD': '1'}), out)
            say(f'{t}: worker started ({len(running)} running, {len(waiting)} waiting)')
        time.sleep(2)
        for t, (proc, out) in list(running.items()):
            if proc.poll() is None:
                continue
            out.close()
            running.pop(t)
            if proc.returncode == 2:
                stopped.append(t)
            say(f"{t}: worker {'finished' if proc.returncode == 0 else 'stopped at a usage limit' if proc.returncode == 2 else f'failed (exit {proc.returncode})'}")
        if stopped and waiting:
            say(f"usage limit reached: {len(waiting)} companies not started ({', '.join(waiting)}); re-run later")
            stopped += waiting
            waiting = []
    return stopped


def run_all(db, root, args):
    say('--- rules');
    say(json.dumps(universe.apply_rules(db, args.min_market_cap)))
    say('--- identity'); identity.run(db, progress=say)
    say('--- triage'); triage.run(db, progress=say)
    tickers = store.survivors(db)
    if getattr(args, 'tickers', None):
        wanted = set(args.tickers)
        tickers = [t for t in tickers if t in wanted]  # research only the stocks this run was started for
    say(f'{len(tickers)} companies to research: {", ".join(tickers)}')
    say(f'--- companies: one worker per company, up to {PARALLEL} in parallel')
    stopped = run_companies(root, tickers)
    if stopped:
        say(f"not finished: {', '.join(stopped)}")
    # Every company gets the full research: reading, diligence, valuation, analyst challenges and the memo.
    say('--- full research and memo: one worker per company'); score.deep(db, root, progress=say, tickers=tickers)


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m equity_research.pipeline', description='Universe research pipeline')
    p.add_argument('--data-dir', default=DATA_DIR)
    sub = p.add_subparsers(dest='command', required=True)
    s = sub.add_parser('import'); s.add_argument('file')
    s = sub.add_parser('add', help='tickers, Exchange:Ticker or company names (quote names with spaces)')
    s.add_argument('tickers', nargs='*'); s.add_argument('--file', help='a list file: one company per line or first column')
    s = sub.add_parser('run'); s.add_argument('tickers', nargs='*', help='research only these (default: the whole universe)')
    s.add_argument('--deep', action='store_true'); s.add_argument('--short-top', type=int, default=30)
    s.add_argument('--min-market-cap', type=float, default=universe.MIN_MARKET_CAP)
    s = sub.add_parser('rules'); s.add_argument('--min-market-cap', type=float, default=universe.MIN_MARKET_CAP)
    for name in ('identity', 'triage', 'ir', 'filings', 'index', 'financials', 'score'):
        s = sub.add_parser(name); s.add_argument('tickers', nargs='*'); s.add_argument('--refresh', action='store_true')
    s = sub.add_parser('company', help='all per-company stages for one ticker (used by run, one process each)')
    s.add_argument('ticker')
    s = sub.add_parser('short'); s.add_argument('tickers', nargs='*'); s.add_argument('--top', type=int, default=30)
    s = sub.add_parser('deep'); s.add_argument('tickers', nargs='*'); s.add_argument('--fraction', type=float, default=0.15)
    s.add_argument('--limit', type=int, default=12)
    s = sub.add_parser('rank'); s.add_argument('--excel'); s.add_argument('--no-snapshot', action='store_true')
    s = sub.add_parser('refresh'); s.add_argument('--no-price', action='store_true')
    sub.add_parser('outcomes')
    sub.add_parser('status')
    a = p.parse_args(argv)
    db = app.connect(a.data_dir)
    store.initialize(db)
    from .. import improvement
    improvement.initialize(db)
    store.use_sec_contact(db)
    root = a.data_dir
    if a.command not in ('status', 'company') and not os.environ.get('EQUITY_RESEARCH_PIPELINE_CHILD'):
        RUN.update(path=str(Path(root) / 'pipeline-run.json'), pid=os.getpid(), command=a.command,
                   started=store.now(), stage='starting', last='', updated=store.now(), finished=False,
                   log=os.environ.get('EQUITY_RESEARCH_PIPELINE_LOG'))
        _write_state()
    exit_code = 0
    try:
        if a.command == 'import':
            say(f'{universe.import_file(db, a.file)} companies imported')
        elif a.command == 'add':
            lines = list(a.tickers) + (universe.plain_lines(a.file) if a.file else [])
            resolved = universe.resolve_lines(lines)
            for r in resolved:
                say(f"{r['input']} -> {r['ticker'] or 'NOT FOUND'} ({r['note']})")
            rows = [{k: v for k, v in r.items() if k in ('ticker', 'market') or (k == 'name' and v)}
                    for r in resolved if r['ticker']]
            say(f'{universe.add(db, rows, "company list")} companies added')
        elif a.command == 'run':
            run_all(db, root, a)
        elif a.command == 'company':
            research_company(db, root, a.ticker)
        elif a.command == 'rules':
            say(json.dumps(universe.apply_rules(db, a.min_market_cap)))
        elif a.command == 'identity':
            identity.run(db, a.tickers or None, progress=say, refresh=a.refresh)
        elif a.command == 'triage':
            triage.run(db, a.tickers or None, progress=say, refresh=a.refresh)
        elif a.command == 'ir':
            ir(db, root, a.tickers or store.survivors(db))
        elif a.command == 'filings':
            filings.run(db, root, a.tickers or None, progress=say)
        elif a.command == 'index':
            index(db, root, a.tickers or store.survivors(db))
        elif a.command == 'financials':
            financials.run(db, a.tickers or None, progress=say, refresh=a.refresh)
        elif a.command == 'score':
            score.run(db, a.tickers or None, progress=say, force=a.refresh)
        elif a.command == 'short':
            score.short(db, a.top, progress=say, tickers=a.tickers or None)
        elif a.command == 'deep':
            score.deep(db, root, a.fraction, request_limit=a.limit, progress=say, tickers=a.tickers or None)
        elif a.command == 'rank':
            rows = report.rank(db, snapshot=not a.no_snapshot)
            print_rank(rows)
            export(db, a.excel)
        elif a.command == 'refresh':
            todo = report.changed(db, quote=None if a.no_price else report.last_price)
            for t, why in todo.items():
                say(f'{t}: {why}')
            if todo:
                tickers = list(todo)
                ir(db, root, tickers)
                filings.run(db, root, tickers, progress=say)
                index(db, root, tickers)
                financials.run(db, tickers, progress=say, refresh=True)
                score.run(db, tickers, progress=say, force=True)
                score.short(db, progress=say)
                print_rank(report.rank(db))
                export(db)
            else:
                say('nothing changed')
        elif a.command == 'outcomes':
            text = report.outcomes_markdown(report.outcomes(db))
            OUTPUT.mkdir(parents=True, exist_ok=True)
            path = OUTPUT / f'outcomes-{date.today().isoformat()}.md'
            path.write_text(text)
            say(text)
            say(f'saved {path}')
        elif a.command == 'status':
            q = lambda sql: db.execute(sql).fetchone()[0]
            say(json.dumps({
                'universe': q('SELECT count(*) FROM pl_universe'),
                'passed_rules': q("SELECT count(*) FROM pl_universe WHERE rule_status='pass'"),
                'triaged': q('SELECT count(*) FROM pl_triage'),
                'triage_yes': q("SELECT count(*) FROM pl_triage WHERE verdict='yes'"),
                'identity': q('SELECT count(*) FROM pl_identity'),
                'financials': dict(db.execute('SELECT status, count(*) FROM pl_fin_status GROUP BY status').fetchall()),
                'scored': q('SELECT count(DISTINCT ticker) FROM pl_scores'),
                'short_reviewed': q('SELECT count(DISTINCT ticker) FROM pl_short'),
                'snapshots': q('SELECT count(DISTINCT created_at) FROM pl_snapshots'),
            }, indent=1))
    except store.Stop as exc:
        say(f'Stopped at a usage limit or login problem: {exc}. Re-run the same command later; finished work is kept.')
        exit_code = 2
    except Exception as exc:
        say(f'Failed: {type(exc).__name__}: {str(exc)[:300]}')
        exit_code = 1
        raise
    finally:
        if RUN:
            RUN.update(finished=True, exit_code=exit_code, updated=store.now())
            _write_state()
    if exit_code:
        sys.exit(exit_code)


if __name__ == '__main__':
    main()
