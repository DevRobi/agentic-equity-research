"""SEC annual XBRL cash flows, with matched periods, units and accession numbers."""
import json
import os
import time
from datetime import date, datetime
from pathlib import Path
from urllib.request import Request,urlopen

ROOT=Path(__file__).resolve().parent.parent
CACHE=ROOT/'.cache'/'sec'
FORMS={'10-K','10-K/A','20-F','20-F/A','40-F','40-F/A'}
OCF='NetCashProvidedByUsedInOperatingActivities'
PPE='PaymentsToAcquirePropertyPlantAndEquipment'
# Separate cash investment components; never substitute total investing cash flow.
EXTRAS=['PaymentsToAcquireIntangibleAssets','PaymentsToDevelopSoftware']
# Tradeweb's 10-K cash-flow statement reports software development cash payments
# separately from PP&E using PaymentsForSoftware (not accrual software additions).
ISSUER_EXTRAS={1758730:['PaymentsForSoftware']}

def fetch_json(url,key,ttl=21600):
    CACHE.mkdir(parents=True,exist_ok=True);path=CACHE/(key+'.json')
    if path.exists() and time.time()-path.stat().st_mtime<ttl:return json.loads(path.read_text())
    time.sleep(.15)
    request=Request(url,headers={'User-Agent':os.environ.get('SEC_USER_AGENT','EquityResearch/0.3 personal investment research'),'Accept':'application/json'})
    with urlopen(request,timeout=25) as response:raw=response.read(30_000_000)
    value=json.loads(raw);temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value));temp.replace(path)
    return value

def annual_cashflow(data,cik):
    facts=data.get('facts',{}).get('us-gaap',{})
    candidates=[]
    for currency,values in facts.get(OCF,{}).get('units',{}).items():
        if len(currency)!=3:continue
        for value in values:
            if value.get('form') not in FORMS or not value.get('start'):continue
            days=(date.fromisoformat(value['end'])-date.fromisoformat(value['start'])).days
            if 330<=days<=380 and value.get('filed','9999')<=date.today().isoformat():candidates.append((value,currency))
    if not candidates:raise ValueError('No supported annual SEC operating cash flow tag')
    # Pick newest annual period, then newest filing vintage. Do not retreat to an older FY for missing capex.
    latest_end=max(v['end'] for v,u in candidates)
    candidates=sorted(((v,u) for v,u in candidates if v['end']==latest_end),key=lambda x:x[0]['filed'],reverse=True)
    for ocf,currency in candidates:
        def matched(tag):
            values=[x for x in facts.get(tag,{}).get('units',{}).get(currency,[]) if all(x.get(k)==ocf.get(k) for k in ('start','end','accn'))]
            unique={x['val'] for x in values}
            if len(unique)>1:raise ValueError('Conflicting SEC facts for '+tag)
            return next(iter(unique)) if unique else None
        ppe=matched(PPE)
        if ppe is None:continue
        components={PPE:abs(ppe)}
        for tag in EXTRAS+ISSUER_EXTRAS.get(int(cik),[]):
            value=matched(tag)
            if value is not None:components[tag]=abs(value)
        capex=sum(components.values());acc=ocf['accn'];directory=f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace("-","")}/'
        return dict(ocf=ocf['val'],capex=capex,fcf=ocf['val']-capex,financial_currency=currency,fy_end=ocf['end'],
            financial_source='SEC XBRL annual filing',source_url=directory+acc+'-index.html',filing_date=ocf['filed'],
            accession=acc,capex_components=components,accounting_basis='US GAAP',
            financial_note='Standard SEC cash investment tags: PP&E plus separately tagged intangible purchases and software development. Custom or overlapping issuer tags may require manual reconciliation.')
    raise ValueError('Latest SEC annual period lacks a matching cash PP&E tag; issuer-specific mapping required')

def lookup(symbol):
    # Reviewed regulator extraction for non-SEC companies. Explicit as-of date, never an invented live feed.
    reviewed=json.loads((ROOT/'config'/'verified_financials.json').read_text())
    if symbol in reviewed:return reviewed[symbol].copy()
    tickers=fetch_json('https://www.sec.gov/files/company_tickers.json','tickers',86400)
    ticker=symbol.upper().replace('.','-')
    match=next((r for r in tickers.values() if r['ticker'].upper()==ticker),None)
    if not match:return None
    cik=match['cik_str'];data=fetch_json(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json',str(cik))
    return annual_cashflow(data,cik)
