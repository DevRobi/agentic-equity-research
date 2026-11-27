"""Isolated point-in-time research from frozen, dated source manifests."""
import argparse
from datetime import date,datetime,timezone
from zoneinfo import ZoneInfo
import fcntl
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse

from . import app, disclosures, document_research, improvement, investment_memo, patient_dcf, valuation, driver_dcf


def available_packets(packet_dir):
    """List saved ticker/date packets without a separate UI registry."""
    packets = []
    for path in Path(packet_dir).glob('*.json'):
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
            ticker = improvement.ticker(payload['ticker'])
            day = date.fromisoformat(payload['as_of']).isoformat()
        except (OSError, ValueError, TypeError, KeyError):
            continue
        suffix = ' · Independent' if payload.get('research_profile') == 'independent-v1' else ''
        priority=1 if suffix else 0
        stamp=payload.get('generated_at','')
        if payload.get('research_profile') in ('autonomous-v2','agentic-v3'):
            priority=3 if payload.get('research_profile')=='agentic-v3' else 2
            try:
                when=datetime.fromisoformat(stamp) if stamp else datetime.strptime(payload['run_id'].rsplit('_',1)[-1],'%Y%m%dT%H%M%S%fZ').replace(tzinfo=timezone.utc)
                label=when.astimezone(ZoneInfo('America/New_York')).strftime('%b %d %H:%M:%S %Z')
            except (ValueError,KeyError):label=path.stem[-10:]
            suffix=(' · Agentic · ' if priority==3 else ' · Autonomous · ')+label
        packets.append((day, ticker, priority, stamp, suffix, path))
    return {ticker + ' · ' + day + suffix: path
            for day, ticker, priority, stamp, suffix, path in sorted(packets, reverse=True)}


def saved_run_root(history_root, audit):
    """Find the newest matching saved replay, including CLI output folders."""
    history_root = Path(history_root)
    name = (audit['ticker'].replace('.', '_') + '_' + audit['as_of'] + '_'
            + audit['manifest_sha256'][:10])
    canonical = history_root / 'runs' / name
    candidates = [path for path in history_root.glob('*/' + name) if path.is_dir()]
    if not candidates:
        return canonical

    def rank(path):
        status = path / 'status.json'
        try:
            report = json.loads(status.read_text(encoding='utf-8'))
            matches = (report.get('ticker') == audit['ticker']
                       and report.get('as_of') == audit['as_of']
                       and report.get('manifest_sha256') == audit['manifest_sha256'])
            complete = matches and report.get('job_status') == 'complete'
        except (OSError, ValueError, TypeError):
            complete = False
        marker = status if status.exists() else path / 'research.sqlite3'
        return complete, marker.stat().st_mtime_ns if marker.exists() else 0

    return max(candidates, key=rank)


def _day(value, label, cutoff):
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(label + ' needs a verified YYYY-MM-DD release date') from exc
    if parsed > cutoff:
        raise ValueError(label + ' is after the historical cutoff')
    return parsed.isoformat()


def prepare(manifest_path):
    """Validate every document and financial input before allowing an API call."""
    path = Path(manifest_path).expanduser().resolve()
    payload = json.loads(path.read_text(encoding='utf-8'))
    profile = payload.get('research_profile', 'standard')
    prompts = document_research.research_prompts(profile)
    ticker = improvement.ticker(payload['ticker'])
    cutoff = date.fromisoformat(payload['as_of'])
    if cutoff >= date.today():
        raise ValueError('Historical cutoff must precede today')
    docs = payload.get('documents')
    if not isinstance(docs, list) or not docs:
        raise ValueError('Historical test needs frozen source documents')
    verified = []
    source_dates = {}
    for index, doc in enumerate(docs, 1):
        if not isinstance(doc, dict):
            raise ValueError('Document entry must be an object')
        if doc.get('doc_type', 'other') not in disclosures.DOC_TYPES:
            raise ValueError('Unsupported historical document type')
        published = _day(doc.get('published_at'), f'Document {index}', cutoff)
        url = doc.get('url', '')
        if urlparse(url).scheme != 'https':
            raise ValueError('Document URL must be HTTPS')
        source = (path.parent / doc['file']).resolve()
        if not source.is_relative_to(path.parent):
            raise ValueError('Document file must be inside the manifest directory')
        raw = source.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != doc.get('sha256'):
            raise ValueError('Document checksum mismatch: ' + str(source))
        if not raw.strip():
            raise ValueError('Empty historical document: ' + str(source))
        source_dates[url] = published
        verified.append((doc, raw, published, digest))
    market = payload.get('market')
    if market is None:
        raise ValueError('Historical thesis requires a frozen dated market and valuation packet')
    if market is not None:
        market = dict(market)
        market['research_profile'] = profile
        if urlparse(market.get('price_source_url', '')).scheme != 'https':
            raise ValueError('Historical price needs an HTTPS source URL')
        for field in ('price_date', 'shares_date', 'balance_date', 'balance_filed_at'):
            _day(market.get(field), 'Market '+field, cutoff)
        if (cutoff - date.fromisoformat(market['price_date'])).days > 10:
            raise ValueError('Historical closing price is more than ten calendar days before cutoff')
        for row in market.get('historical') or []:
            _day(row.get('period_end'), 'Financial period', cutoff)
            _day(row.get('filed_at'), 'Financial filing', cutoff)
            if row.get('source_url') not in source_dates:
                raise ValueError('Financial row lacks a frozen source document')
            if row['filed_at'] != source_dates[row['source_url']]:
                raise ValueError('Financial filing date differs from frozen document release date')
        if market.get('shares_source_url') not in source_dates or market.get('balance_source_url') not in source_dates:
            raise ValueError('Shares and balance sheet must trace to frozen documents')
        if market['balance_filed_at'] != source_dates[market['balance_source_url']]:
            raise ValueError('Balance sheet filing date differs from frozen document release date')
        if date.fromisoformat(market['shares_date']) > date.fromisoformat(source_dates[market['shares_source_url']]):
            raise ValueError('Share count date follows its source release')
        if date.fromisoformat(market['balance_date']) > date.fromisoformat(market['balance_filed_at']):
            raise ValueError('Balance sheet date follows filing date')
        price = valuation.number(market.get('price'))
        shares = valuation.number(market.get('shares_outstanding'))
        debt = valuation.number(market.get('debt'))
        cash = valuation.number(market.get('cash'))
        if not price or price <= 0 or not shares or shares <= 0 or debt is None or cash is None:
            raise ValueError('Historical price, shares, debt and cash must be finite dated values')
        if market.get('currency') != market.get('financial_currency'):
            raise ValueError('Quote and financial currencies differ; a dated FX rate is required')
        market['ticker'] = ticker
        market['market_cap'] = price * shares
        market['equity_bridge'] = debt - cash + (valuation.number(market.get('minority_interest')) or 0) + (valuation.number(market.get('preferred_equity')) or 0)
        market['enterprise_value'] = market['market_cap'] + market['equity_bridge']
        market['retrieved_at'] = payload['as_of'] + 'T23:59:59'
        market['source'] = 'Historical reconstruction from frozen dated sources'
        market['basis'] = 'Only pre-cutoff documents and a pre-cutoff closing price; analyst DCF assumptions are illustrative. ' + str(market.get('price_basis', '')).rstrip('. ') + '. ' + str(market.get('bridge_basis', ''))
        market['ratios'] = valuation.ratios(market)
        if 'annualized' in str((market.get('historical') or [{}])[0].get('period_type', '')).lower():
            for prefix in ('P', 'EV'):
                key = prefix + ' / annual sales'
                market['ratios'][prefix + ' / annualized quarterly sales'] = market['ratios'].pop(key)
        if market.get('valuation_status') == 'insufficient_evidence':
            if profile != 'independent-v1' or not market.get('valuation_gaps'):
                raise ValueError('Only independent research may publish a clearly labeled evidence-only memo')
            market['dcf'] = []
        elif market.get('operating_dcf'):
            market['dcf']=driver_dcf.cases(market,market['operating_dcf'])
            if profile=='agentic-v3':
                from . import agentic_valuation
                market['as_of']=payload['as_of']
                market['no_improvement_case']=agentic_valuation.no_improvement(market,market['operating_dcf'])
                market['investment_returns']=agentic_valuation.returns(market,market['operating_dcf'])
        elif market.get('patient_dcf'):
            evidence = market['patient_dcf'].get('evidence', {})
            if not all(url in source_dates for url in evidence.values()) or not {'transplants', 'incidence', 'price'} <= set(evidence):
                raise ValueError('Patient-model market and price inputs require frozen pre-cutoff sources')
            market['dcf'] = patient_dcf.cases(market, market['patient_dcf'])
        else:
            market['dcf'] = valuation.dcf_cases(market, market.get('dcf_assumptions'))
        market['reverse_dcf'] = valuation.reverse_dcf(market) if market['dcf'] and not market.get('dcf_assumptions') and not market.get('patient_dcf') and not market.get('operating_dcf') else {'status': 'unavailable', 'reason': 'Custom assumptions or valuation not established; no mechanical reverse DCF'}
        market.setdefault('vendor_market_ratios', {})
        market.setdefault('warnings', [])
    signature = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    audit = dict(ticker=ticker, as_of=payload['as_of'], cutoff_basis='end of day', manifest=str(path),
                 research_profile=profile,
                 prompt_sha256={key: hashlib.sha256(value.encode()).hexdigest() for key, value in prompts.items()},
                 manifest_sha256=signature, documents=[dict(title=doc['title'], published_at=day,
                 date_basis=doc.get('date_basis'), scope=doc.get('scope', 'full_text'),
                 url=doc['url'], sha256=digest) for doc, _, day, digest in verified],
                 market_dates={k: market.get(k) for k in ('price_date', 'shares_date', 'balance_date', 'balance_filed_at')} if market else None,
                 price_input={'price': market['price'], 'currency': market['currency'],
                              'source_url': market['price_source_url'], 'basis': market.get('price_basis')} if market else None,
                 balance_input={'shares': market.get('shares_outstanding'), 'shares_source_url': market.get('shares_source_url'),
                                'debt': market.get('debt'), 'cash': market.get('cash'),
                                'balance_source_url': market.get('balance_source_url'),
                                'bridge_basis': market.get('bridge_basis')} if market else None,
                 dcf_basis=market.get('dcf_basis') if market else None,
                 valuation_status=market.get('valuation_status', 'illustrative_scenarios'),
                 operating_model_schema=(market.get('operating_dcf') or {}).get('schema_version'),
                 valuation_ready=bool(market and {c.get('case') for c in market['dcf']} == {'Bear', 'Base', 'Bull'} and all(c.get('status') == 'illustrative' for c in market['dcf'])),
                 limitation='Original documents and historical price bars were retrieved later. Dated source excerpts were frozen later and verified only against their stated passages; some exact release days are unavailable, as recorded in date_basis. Publisher revisions, vendor price corrections and latent later model knowledge cannot be ruled out. No later source is sent.')
    document_research.require_publishable_valuation(market)
    return payload, verified, market, audit


def run(manifest_path, output_root, dry_run=False):
    payload, verified, market, audit = prepare(manifest_path)
    if dry_run:
        return audit
    root = Path(output_root).expanduser().resolve() / (audit['ticker'].replace('.', '_') + '_' + audit['as_of'] + '_' + audit['manifest_sha256'][:10])
    root.mkdir(parents=True, exist_ok=True)
    with (root / '.historical-run.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return dict(**audit, job_status='running', job_message='Historical replay is already active', run_dir=str(root))
        return _execute(root, verified, market, audit)


def _execute(root, verified, market, audit):
    (root / 'audit.json').write_text(json.dumps(audit, indent=2), encoding='utf-8')
    (root / 'research_prompts.json').write_text(json.dumps(dict(
        profile=audit['research_profile'], prompts=document_research.research_prompts(audit['research_profile']),
        historical_instructions=document_research.HISTORICAL_INSTRUCTIONS.format(as_of=audit['as_of'])), indent=2), encoding='utf-8')
    db = app.connect(root)
    try:
        document_research.initialize(db)
        for doc, raw, day, _ in verified:
            disclosures.ingest(db, root, issuer_id=improvement.issuer(audit['ticker']),
                               title=doc['title'], url=doc['url'], published_at=day, raw=raw,
                               doc_type=doc.get('doc_type', 'other'), relation=doc.get('relation', 'company'),
                               allow_ai=True, scope=doc.get('scope', 'full_text'))
        previous = db.execute('''SELECT h.job_id FROM historical_research_jobs h
                                 JOIN document_research_jobs j ON j.id=h.job_id
                                 WHERE j.ticker=? AND h.as_of=? AND h.manifest_hash=?
                                 ORDER BY h.job_id DESC LIMIT 1''',
                              (audit['ticker'], audit['as_of'], audit['manifest_sha256'])).fetchone()
        if previous:
            # Recompute derived DCF/ratio arithmetic from the frozen manifest on
            # retry; saved source notes stay reusable after a model or code fix.
            with db:
                db.execute('UPDATE historical_research_jobs SET market_snapshot=? WHERE job_id=?',
                           (json.dumps(market, ensure_ascii=False), previous[0]))
        jid = previous[0] if previous else document_research.enqueue_historical(
            db, audit['ticker'], audit['as_of'], market, audit['manifest_sha256'])
        status = db.execute('SELECT status FROM document_research_jobs WHERE id=?', (jid,)).fetchone()[0]
        if status != 'complete':
            document_research.run_job(db, root, jid)
        job = dict(db.execute('SELECT * FROM document_research_jobs WHERE id=?', (jid,)).fetchone())
        saved = db.execute('SELECT result FROM investment_memos WHERE ticker=?', (audit['ticker'],)).fetchone()
        if saved:
            memo = json.loads(saved[0])
            (root / 'thesis.md').write_text(investment_memo.markdown(memo), encoding='utf-8')
        report = dict(**audit, job_status=job['status'], job_message=job['message'], run_dir=str(root),
                      thesis_file=str(root / 'thesis.md') if saved else None,
                      notes_file=str(root / 'research_notes' / (audit['ticker'] + '.md')))
        (root / 'status.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        return report
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description='Run an isolated historical research simulation')
    parser.add_argument('manifest')
    parser.add_argument('--output-root', default='outputs/historical-tests/runs')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    result = run(args.manifest, args.output_root, args.dry_run)
    print(json.dumps(result, indent=2))
    if not args.dry_run and result.get('job_status') != 'complete':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
