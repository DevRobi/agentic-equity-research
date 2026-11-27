"""Run the agentic research step inside Claude Code instead of paying for API calls.

Two commands, used by the `research-memo` Claude Code skill (.claude/skills/research-memo):

  gather       collect SEC filings for a ticker with the normal collector, then export every
               document as plain text plus a manifest, so Claude Code can read them.
  import-memo  validate a memo JSON written by Claude Code with the SAME checks as the API path
               (exact-quote verification against the original text, information-cutoff checks,
               the eleven required memo sections, the agentic-v3 valuation spec validator and the
               Python DCF), then save it where the app's results table finds it.

    python -m equity_research.import_memo gather OMER --contact you@example.com
    python -m equity_research.import_memo import-memo OMER research/OMER/memo.json

No model is called here.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import unicodedata
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from . import app, improvement

REPO = Path(__file__).resolve().parents[1]
DEFAULT_DATA = Path(os.environ.get('EQUITY_RESEARCH_DATA_DIR', str(Path.home() / 'Library/Application Support/EquityResearch')))
MIN_QUOTE = 15
RELATIONS = ('company', 'competitor', 'customer', 'supplier', 'industry', 'regulator')
OPPORTUNITY_TYPES = ('material_improvement', 'extreme_cheapness', 'both', 'neither')


class MemoRejected(ValueError):
    """Carries every problem found, so Claude Code can fix them all in one pass."""
    def __init__(self, problems):
        self.problems = problems
        super().__init__(f'{len(problems)} problem(s): ' + '; '.join(problems[:5]))


# ------------------------------------------------------------------ text normalization for quote checks
_TRANSLATE = str.maketrans({'‘': "'", '’': "'", '“': '"', '”': '"', '–': '-', '—': '-',
                            ' ': ' ', ' ': ' ', ' ': ' '})


def normalize_text(text):
    """Unicode NFKC, straight quotes/dashes, single spaces. Case and characters are otherwise exact."""
    text = unicodedata.normalize('NFKC', str(text)).translate(_TRANSLATE)
    return re.sub(r'\s+', ' ', text).strip()


def note_id(url, quote):
    return 'N' + hashlib.sha256(f'{url}\n{quote}'.encode()).hexdigest()[:12]


# ------------------------------------------------------------------ source text
def source_text(source, base_dir, db=None):
    """Original text for a source: a local file named in the memo, else the collected document in the DB."""
    if source.get('file'):
        path = (Path(base_dir) / source['file']).resolve()
        raw = path.read_bytes()
        if path.suffix.lower() == '.txt':
            return raw.decode('utf-8', errors='replace')
        from .disclosures import extract
        pages, _, _ = extract(raw, source.get('url', ''))
        return '\n'.join(body for _, body in pages)
    if db is not None and source.get('url'):
        rows = db.execute("""SELECT c.content FROM disclosure_chunks c JOIN disclosures d ON d.id=c.document_id
                             WHERE d.url=? ORDER BY c.ordinal""", (source['url'],)).fetchall()
        if rows:
            return '\n\n'.join(row[0] for row in rows)
    return None


# ------------------------------------------------------------------ validation
def validate(memo, base_dir, db=None, today=None):
    """Return (normalized memo result, report). Raises MemoRejected listing every problem."""
    from .document_research import HEADINGS
    problems, warnings = [], []
    ticker = improvement.ticker(memo.get('ticker', ''))
    try:
        as_of = date.fromisoformat(str(memo.get('as_of')))
    except ValueError:
        raise MemoRejected(['as_of must be an ISO date (the information cutoff)'])
    today = today or date.today()
    if as_of > today:
        problems.append('as_of is in the future')
    historical = as_of < today

    if not isinstance(memo.get('title'), str) or not memo['title'].strip():
        problems.append('title is required')
    sources = {s.get('id'): s for s in memo.get('sources') or [] if isinstance(s, dict)}
    if not sources:
        problems.append('sources must list at least one original document')
    texts = {}
    for sid, source in sources.items():
        if not str(source.get('url', '')).startswith(('https://', 'http://')):
            problems.append(f'source {sid}: url must be http(s)')
        if source.get('relation', 'company') not in RELATIONS:
            problems.append(f'source {sid}: relation must be one of {", ".join(RELATIONS)}')
        published = source.get('published_at')
        if published:
            try:
                if date.fromisoformat(published) > as_of:
                    problems.append(f'source {sid}: published {published}, after the {as_of} cutoff')
            except ValueError:
                problems.append(f'source {sid}: published_at must be an ISO date or null')
        else:
            warnings.append(f'source {sid}: publication date unknown; cutoff not verifiable')
        try:
            text = source_text(source, base_dir, db)
        except OSError as exc:
            text = None
            problems.append(f'source {sid}: cannot read file ({exc.__class__.__name__})')
        if text is None and not any(p.startswith(f'source {sid}: cannot read') for p in problems):
            problems.append(f'source {sid}: no original text (give "file" or gather it into the data dir first)')
        texts[sid] = normalize_text(text) if text else ''

    notes, index, rejected = {}, {}, []
    for note in memo.get('notes') or []:
        nid, sid = note.get('id'), note.get('source')
        quote = note.get('quote') or ''
        if not nid or sid not in sources:
            problems.append(f'note {nid}: unknown source {sid!r}')
            continue
        if note.get('kind', 'reported') not in ('reported', 'management', 'third_party', 'inference', 'contradiction'):
            problems.append(f'note {nid}: invalid kind')
        if not isinstance(note.get('statement'), str) or not note['statement'].strip():
            problems.append(f'note {nid}: statement is required')
        clean_quote = normalize_text(quote)
        if len(clean_quote) < MIN_QUOTE:
            rejected.append(dict(note=nid, source=sid, reason=f'quote shorter than {MIN_QUOTE} characters', quote=quote[:160]))
        elif texts.get(sid) and clean_quote not in texts[sid]:
            rejected.append(dict(note=nid, source=sid, reason='quote not found verbatim in the source text', quote=quote[:160]))
        source = sources[sid]
        key = note_id(source['url'], clean_quote)
        notes[nid] = key
        index[key] = dict(title=source.get('title') or source['url'], url=source['url'], published_at=source.get('published_at'),
                          relation=source.get('relation', 'company'), page=note.get('page'),
                          evidence_status='verified_text' if texts.get(sid) and clean_quote in texts[sid] and len(clean_quote) >= MIN_QUOTE else 'text_not_verified',
                          kind=note.get('kind', 'reported'), statement=note.get('statement'), quote=quote, chunk_id=None, locator=None)
    problems += [f"note {r['note']}: {r['reason']}: \"{r['quote']}\"" for r in rejected]

    sections = memo.get('sections') or []
    if [s.get('heading') for s in sections if isinstance(s, dict)] != HEADINGS:
        problems.append('sections must be exactly, in order: ' + '; '.join(HEADINGS))
    clean_sections = []
    for section in sections:
        body = section.get('body') if isinstance(section, dict) else None
        if not isinstance(body, str) or not body.strip():
            problems.append(f"section {section.get('heading') if isinstance(section, dict) else '?'}: body is required")
            continue
        unknown = [n for n in section.get('note_ids', []) if n not in notes]
        if unknown:
            problems.append(f"section {section['heading']}: unknown note ids {unknown}")
        body = re.sub(r'\s*\((?:N\w{1,16}(?:,\s*)?)+\)', '', body)
        clean_sections.append(dict(heading=section['heading'], body=body,
                                   note_ids=list(dict.fromkeys(notes[n] for n in section.get('note_ids', []) if n in notes))))
    if not any(s['note_ids'] for s in clean_sections):
        problems.append('at least one section must cite notes')

    opportunity = memo.get('opportunity')
    if opportunity is not None:
        if not isinstance(opportunity, dict) or opportunity.get('opportunity_type') not in OPPORTUNITY_TYPES:
            problems.append('opportunity.opportunity_type must be one of ' + ', '.join(OPPORTUNITY_TYPES))
        else:
            opportunity = dict(opportunity, note_ids=[notes[n] for n in opportunity.get('note_ids', []) if n in notes])

    valuation = None
    if memo.get('valuation_spec') is not None:
        try:
            valuation = build_valuation(memo, sources, notes, index, as_of)
        except MemoRejected as exc:
            problems += exc.problems
        except (ValueError, KeyError, TypeError) as exc:
            detail = getattr(exc, 'repair_context', None)
            problems.append('valuation_spec: ' + str(exc)[:500] + (' | calculator diagnostics: ' + json.dumps(detail)[:1500] if detail else ''))
    else:
        warnings.append('no valuation_spec: memo is evidence-only (no Bear/Base/Bull values)')

    if problems:
        raise MemoRejected(problems)
    result = dict(title=memo['title'].strip(), sections=clean_sections, version='document-notes-v1',
                  research_profile='claude-code-v1', as_of=as_of.isoformat(), historical_test=historical,
                  reading=dict(documents=len(sources), total_documents=len(sources)),
                  coverage=dict(mode='claude_code_session', warnings=warnings),
                  review=dict(unresolved=list((memo.get('review') or {}).get('unresolved') or []),
                              method='Written in a Claude Code session; quotes, dates and valuation re-checked by import-memo.'),
                  valuation=valuation, source_index=index, _review_required=True,
                  _usage=dict(provider='claude-code-session', api_equivalent_cost=0.0))
    if opportunity:
        result['opportunity'] = opportunity
    report = dict(ticker=ticker, as_of=as_of.isoformat(), notes=len(index), verified=sum(v['evidence_status'] == 'verified_text' for v in index.values()),
                  warnings=warnings, cases=[dict(case=c['case'], value_per_share=round(c['value_per_share'], 4))
                                            for c in (valuation['dcf'] + [valuation['no_improvement_case']] if valuation else [])])
    return ticker, result, report


def build_valuation(memo, sources, notes, index, as_of):
    """Market anchors + agentic-v3 spec -> the same valuation dict the API path saves."""
    from . import agentic_valuation, driver_dcf, valuation as ratios_module
    from copy import deepcopy
    raw = memo.get('market') or {}
    problems = []
    for key in ('price', 'shares_outstanding', 'debt', 'cash'):
        try:
            driver_dcf.number(raw.get(key), key)
        except ValueError as exc:
            problems.append('market: ' + str(exc))
    for key in ('price_date', 'shares_date', 'balance_date'):
        try:
            if date.fromisoformat(str(raw.get(key))) > as_of:
                problems.append(f'market.{key} is after the cutoff')
        except ValueError:
            problems.append(f'market.{key} must be an ISO date')
    for key in ('shares_source', 'balance_source'):
        if raw.get(key) not in sources:
            problems.append(f'market.{key} must be the id of a listed source')
    if not raw.get('currency'):
        problems.append('market.currency is required')
    if problems:
        raise MemoRejected(problems)
    if raw['price'] <= 0 or raw['shares_outstanding'] <= 0 or min(raw['debt'], raw['cash']) < 0:
        raise MemoRejected(['market: price and shares must be positive; debt and cash non-negative'])
    market = dict(ticker=memo['ticker'], currency=raw['currency'], financial_currency=raw['currency'],
                  price=raw['price'], price_date=raw['price_date'], price_source_url=raw.get('price_source_url'),
                  price_basis=raw.get('price_basis', 'Closing price supplied in the Claude Code session'),
                  shares_outstanding=raw['shares_outstanding'], shares_date=raw['shares_date'],
                  shares_source_url=sources[raw['shares_source']]['url'], debt=raw['debt'], cash=raw['cash'],
                  balance_date=raw['balance_date'], balance_source_url=sources[raw['balance_source']]['url'],
                  historical=raw.get('historical', []))
    market['market_cap'] = market['price'] * market['shares_outstanding']
    market['equity_bridge'] = market['debt'] - market['cash']
    market['enterprise_value'] = market['market_cap'] + market['equity_bridge']
    try:
        market['ratios'] = ratios_module.ratios(market)
    except Exception:
        market['ratios'] = {}
    spec = deepcopy(memo['valuation_spec'])
    for key in ('periods', 'schema_version', '_usage', '_review_required'):
        spec.pop(key, None)
    # Assumptions cite memo note ids; translate them to the saved note keys.
    for item in spec.get('assumptions', []) + spec.get('failure_assumptions', []):
        item['source_note_ids'] = [notes.get(n, n) for n in item.get('source_note_ids', [])]
    by_source = {}
    for key, item in index.items():
        by_source.setdefault(item['url'], []).append(dict(note_id=key))
    note_packets = [dict(url=url, published_at=sources_by_url(sources, url).get('published_at'), observations=obs) for url, obs in by_source.items()]
    timeline = driver_dcf.periods(as_of.isoformat(), 10)
    spec = agentic_valuation.validate_spec(spec, market, note_packets, timeline, require_forward_path=True)
    market.update(operating_dcf=spec, dcf=driver_dcf.cases(market, spec), research_profile='agentic-v3',
                  valuation_status='assumption_based', as_of=as_of.isoformat(),
                  dcf_basis=spec.get('model_basis', 'Claude Code-selected operating assumptions; deterministic cash-flow calculation.'),
                  source='Claude Code session from dated public sources', retrieved_at=app.now(),
                  basis='Observed price and reported anchors are separate from forward assumptions.',
                  warnings=['All forward scenario parameters are assumptions, not reported facts. Dilution is a share-count sensitivity, not a fully funded financing simulation.'],
                  reverse_dcf={'status': 'unavailable', 'reason': 'Agent-selected operating drivers'}, vendor_market_ratios={})
    market['no_improvement_case'] = agentic_valuation.no_improvement(market, spec)
    market['investment_returns'] = agentic_valuation.returns(market, spec)
    return market


def sources_by_url(sources, url):
    return next((s for s in sources.values() if s.get('url') == url), {})


# ------------------------------------------------------------------ saving
def save(ticker, result, data_dir, output_root=None):
    """Latest memo into the data-dir DB (live view); a dated copy under outputs/ keeps history."""
    from . import investment_memo
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    saved = []
    with closing(app.connect(data_dir)) as db:
        investment_memo.initialize(db)
        with db:
            db.execute('INSERT OR REPLACE INTO investment_memos VALUES(?,?,?)', (ticker, json.dumps(result, ensure_ascii=False), app.now()))
        saved.append(str(Path(data_dir) / 'research.sqlite3'))
    run = Path(output_root or REPO / 'outputs' / 'claude-code-research') / f"{ticker.replace('.', '_')}_{result['as_of']}_{stamp}"
    run.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(run / 'research.sqlite3')) as db:
        db.execute('CREATE TABLE IF NOT EXISTS investment_memos (ticker TEXT PRIMARY KEY, result TEXT, created_at TEXT)')
        db.execute('INSERT OR REPLACE INTO investment_memos VALUES(?,?,?)', (ticker, json.dumps(result, ensure_ascii=False), app.now()))
        db.commit()
    (run / 'memo.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    saved.append(str(run))
    return saved


def import_memo(ticker, path, data_dir=DEFAULT_DATA, output_root=None, today=None):
    path = Path(path)
    memo = json.loads(path.read_text(encoding='utf-8'))
    if improvement.ticker(memo.get('ticker', '')) != improvement.ticker(ticker):
        raise MemoRejected([f"memo ticker {memo.get('ticker')!r} does not match {ticker!r}"])
    db_path = Path(data_dir) / 'research.sqlite3'
    db = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True) if db_path.exists() else None
    try:
        ticker, result, report = validate(memo, path.parent, db, today)
    finally:
        if db is not None:
            db.close()
    report['saved'] = save(ticker, result, data_dir, output_root)
    return report


# ------------------------------------------------------------------ gather
def gather(ticker, contact, data_dir=DEFAULT_DATA, out_dir=None, fetcher=app.fetch, as_of=None):
    """Collect SEC filings with the normal collector and export each document as text + manifest."""
    ticker = improvement.ticker(ticker)
    out = Path(out_dir or REPO / 'research' / ticker.replace('.', '_'))
    (out / 'sources').mkdir(parents=True, exist_ok=True)
    with closing(app.connect(data_dir)) as db:
        improvement.initialize(db)
        improvement.save_universe(db, [dict(ticker=ticker)])
        collected = improvement.collect(db, data_dir, ticker, contact, fetcher=fetcher)
        rows = db.execute("""SELECT id,title,url,published_at,relation,scope FROM disclosures
                             WHERE issuer_id=? AND scope!='snippet' ORDER BY published_at DESC""", (improvement.issuer(ticker),)).fetchall()
        manifest = []
        for number, row in enumerate(rows, 1):
            text = '\n\n'.join(r[0] for r in db.execute('SELECT content FROM disclosure_chunks WHERE document_id=? ORDER BY ordinal', (row['id'],)))
            if not text.strip():
                continue
            name = f"{number:02d}_{re.sub(r'[^A-Za-z0-9]+', '_', row['title'])[:60].strip('_')}.txt"
            (out / 'sources' / name).write_text(text, encoding='utf-8')
            manifest.append(dict(id=f'S{number}', title=row['title'], url=row['url'], published_at=row['published_at'],
                                 relation=row['relation'] or 'company', file=f'sources/{name}', characters=len(text)))
    (out / 'sources.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    quote = None
    try:  # dated closing price for the market block (Yahoo Finance); optional
        from .autonomous_valuation import quote as dated_quote
        quote = dated_quote(ticker, as_of or date.today().isoformat())
        (out / 'market_quote.json').write_text(json.dumps(quote, indent=2), encoding='utf-8')
    except Exception as exc:
        quote = dict(error=str(exc)[:200])
    return dict(ticker=ticker, folder=str(out), documents=len(manifest), quote=quote,
                collected=len(collected) if isinstance(collected, list) else collected)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--data-dir', default=str(DEFAULT_DATA))
    subs = parser.add_subparsers(dest='command', required=True)
    g = subs.add_parser('gather', help='collect filings and export them as text for a Claude Code session')
    g.add_argument('ticker')
    g.add_argument('--contact', default=os.environ.get('SEC_USER_AGENT', ''), help='contact email for the SEC User-Agent')
    g.add_argument('--out', help='folder for sources (default research/<TICKER>)')
    g.add_argument('--as-of', help='information cutoff for the closing price (default today)')
    i = subs.add_parser('import-memo', help='validate and save a memo JSON written in Claude Code')
    i.add_argument('ticker')
    i.add_argument('memo')
    i.add_argument('--output-root', help='where the dated run copy is written (default outputs/claude-code-research)')
    args = parser.parse_args(argv)
    try:
        if args.command == 'gather':
            result = gather(args.ticker, args.contact, args.data_dir, args.out, as_of=args.as_of)
        else:
            result = import_memo(args.ticker, args.memo, args.data_dir, args.output_root)
            result['status'] = 'imported'
    except MemoRejected as exc:
        print(json.dumps(dict(status='rejected', problems=exc.problems), indent=2, ensure_ascii=False))
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
