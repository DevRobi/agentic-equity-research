"""Autonomous fact extraction, underwriting and deterministic valuation."""
from copy import deepcopy
from datetime import date,timedelta
import json
import re
from pathlib import Path

from . import app, document_research as research, driver_dcf, valuation
from . import autonomous_profile as profile


def quote(ticker,as_of):
    import yfinance as yf
    cutoff=date.fromisoformat(as_of)
    provider=yf.Ticker(ticker)
    bars=provider.history(start=(cutoff-timedelta(days=10)).isoformat(),
                          end=(cutoff+timedelta(days=1)).isoformat(),auto_adjust=False)
    if bars.empty:raise ValueError('No pre-cutoff closing price found')
    latest=bars.iloc[-1]
    day=bars.index[-1].date().isoformat()
    currency=provider.get_history_metadata().get('currency')
    if not currency:raise ValueError('Historical quote currency unavailable')
    price=float(latest['Close'])
    native_currency=currency
    if currency in ('GBp','GBX'):price/=100;currency='GBP'
    return dict(ticker=ticker,price=price,price_date=day,currency=currency,
        native_quote_currency=native_currency,price_source_url=f'https://finance.yahoo.com/quote/{ticker}/history/',
        price_basis=f'Unadjusted closing bar dated {day}, retrieved {app.now()}; quote units converted to {currency} where necessary')


def normalize_history(market):
    rows=sorted(market['historical'],key=lambda row:row['period_end'],reverse=True)
    normalized=[]
    if rows and 0<rows[0].get('months',12)<12:
        latest=rows[0];annualized=deepcopy(latest)
        scale=12/latest['months']
        for key in ('revenue','operating_income','operating_cash_flow','capex','fcf_after_capex',
                    'depreciation_amortization','ebitda','net_income'):
            annualized[key]=latest[key]*scale if latest.get(key) is not None else None
        annualized['period_type']=f"Reported {latest['months']}-month period mechanically annualized; diagnostic, not forecast"
        annualized['basis']='Calculated from separately retained reported observations; missing data remain null.'
        normalized.append(annualized)
    for row in rows:
        row['period_type']=f"Reported {row.get('months',12)}-month period; not annualized"
        normalized.append(row)
    market['historical']=normalized
    return market


_SHARES=re.compile(r'(?P<n>\d{1,3}(?:,\d{3}){2,})\s+(?:shares\b[^.\n]{0,120}?\boutstanding|outstanding\s+shares)',re.I)
_DATE=re.compile(r'(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}')


def cover_share_note(db,ticker,as_of):
    """The latest 10-Q/10-K cover-page share count as a verified note, or None.

    Every periodic report states total shares outstanding on its cover page. Reading notes
    often skip that boilerplate, which leaves the valuation without a share count; this
    finds the exact sentence in the stored filing text so the anchor step can cite it.
    """
    docs=[d for d in research.documents(db,ticker,as_of)
          if d['relation']=='company' and re.search(r'\b10-[QK]\b',d['title'] or '') and (d['published_at'] or '')<=as_of]
    for doc in sorted(docs,key=lambda d:d['published_at'] or '',reverse=True):
        rows=db.execute('SELECT content FROM disclosure_chunks WHERE document_id=? ORDER BY ordinal LIMIT 3',(doc['id'],)).fetchall()
        text='\n'.join(r[0] for r in rows)[:30000]
        match=_SHARES.search(text.replace('\xa0',' '))
        if not match:continue
        # Same offsets in the original text (the \xa0 swap keeps lengths), widened to the sentence.
        start=max(text.rfind('\n',0,match.start()),text.rfind('. ',0,match.start()))+1
        end=min([i for i in (text.find('\n',match.end()),text.find('. ',match.end())) if i!=-1] or [len(text)])
        sentence=text[start:end+1].strip()
        when=_DATE.search(sentence.replace('\xa0',' '))
        count=int(match.group('n').replace(',',''))
        statement=f"{count:,} shares outstanding"+(f" as of {when.group(0)}" if when else '')+f" (cover page of the {doc['title']})."
        return dict(document_id=doc['id'],title=doc['title']+' (cover page)',url=doc['url'],published_at=doc['published_at'],
                    relation='company',scope='full_text',format='text',summary='Cover-page share count.',
                    observations=[dict(kind='reported',statement=statement,support=sentence,page=None,
                                       evidence_status='verified_text',note_id='Ncover'+doc['id'][:8])],
                    questions=[],limitations=['Cover-page count; class structure may need checking.'])
    return None


def pipeline_anchor_note(db,ticker,notes):
    """Standardized SEC XBRL figures from the universe pipeline (pl_quarterly / pl_financials), attached to the
    filing note they come from, so the model copies exact shares, cash and debt instead of re-deriving them."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='pl_quarterly'").fetchone():return None
    by,annual,quarters={},{},{}
    for target,table in ((quarters,'pl_quarterly'),(annual,'pl_financials')):
        for period,field,value in db.execute(f"SELECT period_end,field,value FROM {table} WHERE ticker=? AND source='sec'",(ticker,)):
            target.setdefault(period,{})[field]=value;by.setdefault(period,{})[field]=value
    periods=[p for p in sorted(by) if by[p].get('shares_outstanding') and by[p].get('cash') is not None]
    if not periods:return None
    period=periods[-1];values=by[period]
    filings=[n for n in notes if 'sec.gov/Archives' in (n.get('url') or '') and (n.get('published_at') or '')>=period
             and re.search(r'10-Q|10-K|20-F|40-F',n.get('title') or '')]
    if not filings:return None
    filing=min(filings,key=lambda n:n['published_at'])
    debt=(values.get('debt') or 0)+(values.get('short_term_debt') or 0)
    facts=[f"Shares outstanding: {values['shares_outstanding']:,.0f} at {period}.",
           f"Cash and cash equivalents: {values['cash']:,.0f} at {period}.",
           f"Total debt (long-term plus current portion): {debt:,.0f} at {period}."]
    for label,source,count in (('Fiscal year ended',annual,5),('Quarter ended',quarters,4)):
        for p in sorted(source)[-count:]:
            v=source[p];line=', '.join(f"{k} {v[k]:,.0f}" for k in ('revenue','operating_income','net_income','ocf','capex') if v.get(k) is not None)
            if line:facts.append(f"{label} {p}: {line}.")
    return dict(document_id='standard-'+ticker,title=filing.get('title','')+' (standardized XBRL figures)',url=filing['url'],
                published_at=filing['published_at'],relation='company',scope='full_text',format='text',
                summary='Exact figures from the SEC XBRL filing data; use these for shares, cash and debt anchors.',
                observations=[dict(kind='reported',statement=f,support=f,page=None,evidence_status='verified_text',
                                   note_id='Nxbrl'+str(i)) for i,f in enumerate(facts)],
                questions=[],limitations=['Standardized from XBRL; segment detail is in the filing itself.'])


def validate_anchors(value,notes,as_of):
    if not isinstance(value,dict) or not isinstance(value.get('market'),dict):raise ValueError('Return market financial anchors')
    market=value['market'];sources={note['url']:note['published_at'] for note in notes}
    for key in ('shares_outstanding','debt','cash'):
        driver_dcf.number(market[key],key)
    if market['shares_outstanding']<=0 or min(market['debt'],market['cash'])<0:raise ValueError('Invalid reported equity bridge')
    for key in ('shares_date','balance_date','balance_filed_at'):
        if date.fromisoformat(market[key])>date.fromisoformat(as_of):raise ValueError('Financial anchor is after cutoff')
    # The model sometimes cites a supplied URL with cosmetic differences (scheme, www, trailing slash, query,
    # fragment). Map those to the exact supplied URL; anything else is still rejected.
    def canonical(url):
        u=str(url or '').strip().lower().split('#')[0].split('?')[0].rstrip('/')
        return u.replace('http://','https://').replace('://www.','://')
    lookup={canonical(url):url for url in sources}
    for key in ('shares_source_url','balance_source_url'):
        if market.get(key) not in sources and canonical(market.get(key)) in lookup:
            market[key]=lookup[canonical(market[key])]
    if market['shares_source_url'] not in sources or market['balance_source_url'] not in sources:
        cited=', '.join(str(market.get(k)) for k in ('shares_source_url','balance_source_url'))
        raise ValueError('Share and balance anchors must cite supplied source URLs, copied exactly from a supplied note '
                         'url field (the latest 10-Q/10-K or annual/interim report). Cited: '+cited[:300])
    if market['balance_filed_at']!=sources[market['balance_source_url']]:raise ValueError('Use actual source filing date')
    if not market.get('historical'):raise ValueError('Reported historical financial row required')
    for row in market['historical']:
        if row['source_url'] not in sources or row['filed_at']!=sources[row['source_url']]:
            raise ValueError('Financial row source or release date is not in supplied notes')
        if row['period_end']>row['filed_at'] or row['filed_at']>as_of:raise ValueError('Invalid financial period/date')
        for field in ('revenue','operating_income','operating_cash_flow','capex','fcf_after_capex',
                      'depreciation_amortization','ebitda','net_income'):
            if row.get(field) is not None:driver_dcf.number(row[field],field)
    return value


def translate_currency(market,as_of):
    if market['financial_currency']==market['currency']:return market
    import yfinance as yf
    native=market['financial_currency'];target=market['currency'];cutoff=date.fromisoformat(as_of)
    bars=yf.Ticker(native+target+'=X').history(start=(cutoff-timedelta(days=10)).isoformat(),
        end=(cutoff+timedelta(days=1)).isoformat(),auto_adjust=False)
    if bars.empty:raise ValueError('Dated FX quote unavailable; automatic retry required')
    rate=float(bars.iloc[-1]['Close']);day=bars.index[-1].date().isoformat()
    for key in ('debt','cash'):market[key]*=rate
    for row in market['historical']:
        for key in ('revenue','operating_income','operating_cash_flow','capex','fcf_after_capex',
                    'depreciation_amortization','ebitda','net_income'):
            if row.get(key) is not None:row[key]*=rate
    market.update(financial_currency=target,fx=dict(native_currency=native,target_currency=target,
        rate=rate,date=day,basis='Translate reported monetary anchors at pre-cutoff reference FX; shares unchanged'))
    return market


def resolve_path(case,path):
    node=case
    for part in path.strip('/').split('/'):
        node=node[int(part)] if isinstance(node,list) else node[part]
    return node


def validate_spec(value,market,notes,timeline,biomedical=False):
    if not isinstance(value,dict) or value.get('missing_inputs') or 'cases' not in value:
        raise ValueError('Unknown future variables MUST receive numerical bear/base/bull assumptions; missing_inputs is not a model. Return all three cases and an assumption register.')
    value=deepcopy(value)
    if len(value.get('assumptions',[]))<8:raise ValueError('Register at least eight material assumptions with explicit case values')
    scales={'units':1,'thousands':1000,'millions':1000000}
    money_arrays=('annual_fixed_opex','annual_depreciation','annual_capex')
    money_scalars=('opening_working_capital','net_claims_adjustment','nonoperating_value')
    if not isinstance(value['cases'],dict):raise ValueError('cases must be an object with Bear, Base and Bull')
    # Keep only the three scenario cases; models sometimes add placeholder keys (e.g. a null
    # "failure_case_placeholder") that are not scenarios.
    value['cases']={name:value['cases'][name] for name in ('Bear','Base','Bull') if name in value['cases']}
    missing=[name for name in ('Bear','Base','Bull') if not isinstance(value['cases'].get(name),dict)]
    if missing:raise ValueError('cases must include complete objects for: '+', '.join(missing))
    for name,case in value['cases'].items():
        if case.get('money_unit') not in scales:
            raise ValueError(name+' must declare money_unit as units, thousands or millions; declare the scale instead of guessing.')
        scale=scales[case['money_unit']]
        if case['money_unit']!='units' or 'original_money_unit' not in case:case['original_money_unit']=case['money_unit']
        for field in money_arrays:case[field]=[driver_dcf.number(x,field)*scale for x in case[field]]
        for field in money_scalars:case[field]=driver_dcf.number(case[field],field)*scale
        case['money_unit']='units'
        for i,driver in enumerate(case['drivers']):
            if driver.get('price_unit') not in scales:
                raise ValueError(f'{name}.drivers/{i} must declare price_unit as units, thousands or millions, separately from costs.')
            price_scale=scales[driver['price_unit']]
            if driver['price_unit']!='units' or 'original_price_unit' not in driver:driver['original_price_unit']=driver['price_unit']
            driver['net_revenue_per_unit']=[driver_dcf.number(x,'net revenue per unit')*price_scale for x in driver['net_revenue_per_unit']]
            driver['price_unit']='units'
            stage=driver.get('population_stage')
            if stage not in ('upstream','incident','eligible','served') or not driver.get('unit_definition'):
                raise ValueError('Each driver must define its counted population and population_stage to prevent double counting.')
            one_fields=[] if stage=='upstream' else ['incidence'] if stage=='incident' else ['incidence','eligible_share'] if stage=='eligible' else ['incidence','eligible_share','penetration']
            if any(any(x!=1 for x in driver[field]) for field in one_fields):
                raise ValueError(f'{name}.drivers/{i} already counts {stage} units: '+', '.join(one_fields)+' must equal 1. Estimate an upstream population instead if applying those fractions.')
    ids={obs['note_id'] for note in notes for obs in note['observations']}
    for item in value['assumptions']:
        paths=item.get('paths')
        if not isinstance(paths,list) or not paths:
            raise ValueError('Every assumption needs exact CASE paths, such as drivers/0/annual_market_units or discount_rate. Do not supply separate bear/base/bull numbers; code resolves them from these paths.')
        for case,label in (('Bear','bear'),('Base','base'),('Bull','bull')):
            try:resolved={path:deepcopy(resolve_path(value['cases'][case],path)) for path in paths}
            except (KeyError,IndexError,TypeError,ValueError):
                raise ValueError('Invalid assumption path in '+item['parameter']+': '+str(paths)+'. Paths are within CASE, not the whole response.')
            item[label]=next(iter(resolved.values())) if len(resolved)==1 else resolved
        money_paths=[path for path in paths if path.rsplit('/',1)[-1] in money_arrays+money_scalars+('net_revenue_per_unit',)]
        if money_paths:
            item.setdefault('original_register_units',item['units'])
            item['units']=market.get('currency','reporting currency')+' currency units'+('; other components retain their declared units' if len(money_paths)<len(paths) else '')
        invalid=[note_id for note_id in item.get('source_note_ids',[]) if note_id not in ids]
        if invalid:
            item['unverified_source_note_ids']=invalid
            item['source_note_ids']=[note_id for note_id in item.get('source_note_ids',[]) if note_id in ids]
            flag=' Source reference could not be verified; treat the numerical input and its rationale as an unsupported analyst assumption, not a reported fact.'
            if flag not in item['uncertainty']:item['uncertainty']+=flag
    if biomedical:
        for name,case in value['cases'].items():
            for driver in case['drivers']:
                active=any(units*inc*eligible*penetration*prob>0 for units,inc,eligible,penetration,prob in zip(
                    driver['annual_market_units'],driver['incidence'],driver['eligible_share'],driver['penetration'],driver['approval_probability']))
                if driver.get('unit_type') not in ('procedures','patients') or (active and max(driver['net_revenue_per_unit'])==1):
                    raise ValueError('Biomedical cases must estimate procedure/patient populations and net course pricing with an explicit price_unit. Aggregate dollar pools with price 1 are not permitted. Unknown volumes and pricing must be explicit numerical assumptions.')
    value['periods']=timeline
    value['schema_version']=2
    driver_dcf.cases(market,value)
    return value


def build(db,root,ticker,as_of,notes,market_quote=None,progress=lambda message:None,source_warnings=None,research_profile='autonomous-v2',diligence=None,finalize=True):
    """No stock-specific inputs, old packets or hand-entered assumptions are read."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    if research_profile=='agentic-v3':
        from .research_memory import valuation_context
        notes,diligence=valuation_context(notes,diligence)
    packet=dict(ticker=ticker,as_of=as_of,historical_test=True,notes=notes,source_retrieval_gaps=source_warnings or [])
    if research_profile=='agentic-v3':packet.update(diligence=diligence,research_profile=research_profile)
    quote_file=root/'autonomous_quote.json'
    if market_quote is None:
        if quote_file.exists():market_quote=json.loads(quote_file.read_text())
        else:
            market_quote=quote(ticker,as_of)
            quote_file.write_text(json.dumps(market_quote,indent=2))
    progress('Extracting dated reported financial anchors')
    fact_packet={key:value for key,value in packet.items() if key not in ('diligence','source_retrieval_gaps')}
    issuer_notes=[note for note in notes if note.get('relation')=='company']
    try:cover=cover_share_note(db,ticker,as_of) if db is not None else None
    except Exception:cover=None  # a helper must never block valuation
    if cover:issuer_notes=issuer_notes+[cover]
    try:standard=pipeline_anchor_note(db,ticker,issuer_notes) if db is not None else None
    except Exception:standard=None  # optional: the pipeline's standardized statements may be absent
    if standard:issuer_notes=issuer_notes+[standard]
    anchor_packet=dict(fact_packet,notes=issuer_notes or notes,quote=market_quote)
    anchors=research.cached_output(db,ticker,'autonomous_financial_anchors',anchor_packet,
        profile.ANCHORS,lambda result:validate_anchors(result,notes,as_of),10000)
    market=deepcopy(anchors['market']);market.update({key:market_quote[key] for key in
        ('price','price_date','price_source_url','price_basis','currency')})
    market['ticker']=ticker
    market=normalize_history(translate_currency(market,as_of))
    market['market_cap']=market['price']*market['shares_outstanding']
    market['equity_bridge']=market['debt']-market['cash']
    market['enterprise_value']=market['market_cap']+market['equity_bridge']
    market['ratios']=valuation.ratios(market)
    if 'annualized' in market['historical'][0]['period_type']:
        for prefix in ('P','EV'):
            market['ratios'][prefix+' / annualized quarterly sales']=market['ratios'].pop(prefix+' / annual sales')
    timeline=driver_dcf.periods(as_of,years=10 if research_profile=='agentic-v3' else 5)
    plan_file=root/'source_plan.json'
    plan=json.loads(plan_file.read_text()) if plan_file.exists() else {}
    if 'biomedical' in plan:
        biomedical=bool(plan['biomedical'])
    else:
        classifier='''Return JSON {biomedical:boolean,reason:string}. Decide from the supplied issuer notes whether material revenue economics should be modeled from patients/procedures and a marketed or prospective medical treatment. Do not classify an ordinary company as biomedical merely because it mentions health insurance, pharmaceutical customers or FDA regulations. Select the business model yourself from the evidence.'''
        classification=research.cached_output(db,ticker,'autonomous_model_classification',fact_packet,classifier,
            lambda result:result if isinstance(result,dict) and isinstance(result.get('biomedical'),bool) else (_ for _ in ()).throw(ValueError('Return biomedical boolean')),1500)
        biomedical=classification['biomedical']
    progress('Autonomously choosing numerical bear/base/bull assumptions')
    request=dict(**packet,market_snapshot=market,forecast_periods=timeline,business_model='biomedical' if biomedical else 'operating')
    checks=None
    if research_profile=='agentic-v3':
        from . import agentic_profile,agentic_valuation,research_committee,valuation_checks
        prompt=agentic_profile.ASSUMPTIONS
        try:leverage=valuation_checks.operating_leverage(db,ticker)
        except Exception:leverage=None  # optional: the pipeline's statements may be absent
        searched=any(isinstance(w,dict) and w.get('comparables_searched') for w in source_warnings or [])
        checks=dict(evidence=leverage,comparables_searched=searched)
        request['measured_operating_leverage']=leverage or 'Not available from standardized statements; measure from segment disclosures.'
        validator=lambda result:agentic_valuation.validate_spec(result,market,notes,timeline,biomedical=biomedical,
                                                                require_forward_path=True,checks=checks)
    else:
        prompt=profile.ASSUMPTIONS
        validator=lambda result:validate_spec(result,market,notes,timeline,biomedical=biomedical)
    # Audit the actual strategy prompt, including counterfactual and exit assumptions.
    (root/'autonomous_assumption_request.json').write_text(json.dumps(dict(prompt=prompt,input=request),indent=2))
    spec=research.cached_output(db,ticker,'autonomous_assumptions',request,prompt,validator,32000 if research_profile=='agentic-v3' else 18000)
    committee=None
    if research_profile=='agentic-v3' and finalize:
        from . import memo_checks,valuation_audit
        ids={o['note_id'] for note in notes for o in note['observations']}
        calculated=dict(market,as_of=as_of,operating_dcf=spec,dcf=valuation_checks.triangulate(market,spec,driver_dcf.cases(market,spec)))
        calculated['no_improvement_case']=agentic_valuation.no_improvement(calculated,spec)
        calculated['investment_returns']=agentic_valuation.returns(calculated,spec)
        challenge=dict(**request,calculation_facts=memo_checks.facts(calculated),
            economic_diagnostics=valuation_audit.diagnostics(market,spec),
            calculated_cases=calculated['dcf']+[calculated['no_improvement_case']],
            calculated_returns=calculated['investment_returns'])
        spec,committee=research_committee.reconcile_model(db,root,ticker,challenge,spec,validator,ids,progress)
    (root/'autonomous_assumptions.json').write_text(json.dumps(spec,indent=2))
    cases=driver_dcf.cases(market,spec)
    if research_profile=='agentic-v3':
        from . import valuation_checks
        cases=valuation_checks.triangulate(market,spec,cases)
    market.update(operating_dcf=spec,dcf=cases,
        research_profile=research_profile,valuation_status='assumption_based',
        dcf_basis=spec.get('model_basis','Agent-selected operating assumptions; deterministic cash-flow calculation.'),
        source='Autonomous reconstruction from dated public sources',retrieved_at=app.now(),
        basis='Observed price and reported financial anchors are separate from agent-selected forward assumptions. '+market.get('bridge_basis',''),
        warnings=['All forward scenario parameters are assumptions, not reported facts. Dilution is a share-count sensitivity, not a fully funded financing simulation.'],
        reverse_dcf={'status':'unavailable','reason':'Agent-selected operating drivers; see the explicit assumption register'},vendor_market_ratios={})
    if research_profile=='agentic-v3':
        from . import valuation_audit
        market['as_of']=as_of
        market['no_improvement_case']=agentic_valuation.no_improvement(market,spec)
        market['investment_returns']=agentic_valuation.returns(market,spec)
        market['model_debate']=committee
        market['economic_diagnostics']=valuation_audit.diagnostics(market,spec)
    (root/'autonomous_market.json').write_text(json.dumps(market,indent=2))
    return market
