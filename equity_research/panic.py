"""User-selected quality universe; market equity value / last reported FY FCF."""
import json
import math
from datetime import date

FIELDS = ['issuer_id','name','ticker','market_cap','fcf','currency','fy_end','price_date']

def initialize(db):
    db.execute('CREATE TABLE IF NOT EXISTS quality_watchlist (issuer_id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS quality_imports (issuer_id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    db.commit()

def number(value):
    if value is None or str(value).strip() in ('','None','nan','—','-','N/A'): return None
    text=str(value).strip().replace(',','')
    if text.startswith('(') and text.endswith(')'):text='-'+text[1:-1]
    result=float(text)
    if not math.isfinite(result):raise ValueError('Non-finite financial value')
    return result

def normalize(row,scale=1):
    result={k:str(row.get(k,'') or '').strip() for k in FIELDS}
    if not result['issuer_id']:raise ValueError('Company ID is required; use exchange:ticker for manual entries')
    if not result['name']:result['name']=result['issuer_id']
    for key in ('market_cap','fcf','enterprise_value'):
        value=number(row.get(key));result[key]=value*scale if value is not None else None
    for key in ('fy_end','price_date'):
        value=result[key]
        if value:result[key]=date.fromisoformat(value[:10]).isoformat()
    result['currency']=result['currency'].upper()
    if result['currency'] and (len(result['currency'])!=3 or not result['currency'].isalpha()):raise ValueError('Currency must be a three-letter code')
    if result['market_cap'] is not None and result['market_cap']<=0:raise ValueError('Market cap must be positive')
    for key in ('data_source','source_url','retrieved_at'):
        if row.get(key):result[key]=str(row[key])
    for key in ('ev_components','native_enterprise_value','enterprise_value_source','enterprise_value_date','native_market_cap','quote_currency','financial_currency','industry','valuation_method','data_warning','specialist','ocf','capex','fx_rate','fx_date','fx_pair','financial_source','financial_note','filing_date','accession','capex_components','accounting_basis'):
        if key in row:result[key]=row[key]
    return result

def table_name(list_kind):
    if list_kind not in ('manual','capital_iq'):raise ValueError('Unknown list')
    return 'quality_watchlist' if list_kind=='manual' else 'quality_imports'

def save(db,rows,list_kind='manual'):
    table=table_name(list_kind)
    # Validate the full import first; an invalid row cannot partially update the list.
    normalized=[normalize(r) for r in rows]
    ids=[r['issuer_id'] for r in normalized]
    if len(ids)!=len(set(ids)):raise ValueError('Duplicate company IDs in import; use one row per company')
    with db:
        for row in normalized:
            old=db.execute(f'SELECT payload FROM {table} WHERE issuer_id=?',(row['issuer_id'],)).fetchone()
            if old:
                prior=json.loads(old[0])
                if prior.get('price_date') and row.get('price_date') and row['price_date']<prior['price_date']:
                    raise ValueError('Older price snapshot for '+row['issuer_id']+'; import a current snapshot')
                if prior.get('fy_end') and row.get('fy_end') and row['fy_end']<prior['fy_end']:
                    raise ValueError('Older fiscal year for '+row['issuer_id'])
            db.execute(f'INSERT OR REPLACE INTO {table} VALUES(?,?)',(row['issuer_id'],json.dumps(row)))
    return len(normalized)

def evaluate(row,today=None):
    today=today or date.today();r=dict(row);issues=[]
    r['ev_fcf']=None
    if r.get('specialist'):
        r.update(multiple=None,threshold_market_cap=None,status='Not applicable',notes=r.get('data_warning','Specialist valuation required'))
        return r
    if r.get('data_warning'):issues.append(r['data_warning'])
    warnings=issues;issues=[]
    for field in ('market_cap','fcf','currency','fy_end','price_date'):
        if r.get(field) in (None,''):issues.append('Missing '+field)
    for field in ('fy_end','price_date'):
        if r.get(field) and date.fromisoformat(r[field])>today:issues.append('Future '+field)

    r['multiple']=None;r['threshold_market_cap']=None
    if issues:r['status']='Needs data';r['notes']='; '.join(issues+warnings);return r
    if r['fcf']!=0:
        r['multiple']=r['market_cap']/r['fcf']
        if r.get('enterprise_value') is not None:r['ev_fcf']=r['enterprise_value']/r['fcf']
    if r['fcf']<=0:
        r.update(status='Nonpositive FCF',notes='Reported annual FCF is zero or negative; does not meet the positive-FCF screen. '+'; '.join(warnings))
        return r
    if r.get('enterprise_value') is not None:r['ev_fcf']=r['enterprise_value']/r['fcf']
    r['multiple']=r['market_cap']/r['fcf'];r['threshold_market_cap']=10*r['fcf']
    r['status']='Below 10×' if r['multiple']<10 or (r['ev_fcf'] is not None and r['ev_fcf']<10) else 'At or above 10×'
    if (today-date.fromisoformat(r['price_date'])).days>7:issues.append('Price snapshot older than 7 days')
    if (today-date.fromisoformat(r['fy_end'])).days>550:issues.append('FY data older than 18 months; update latest reported FY')
    r['notes']='; '.join(issues+warnings)
    return r

def load(db,list_kind='manual'):
    table=table_name(list_kind)
    return [json.loads(r[0]) for r in db.execute(f'SELECT payload FROM {table} ORDER BY issuer_id')]


def ratio_label(row,key):
    value=row.get(key)
    if value is not None:return f"{value:.2f}×"
    if row.get('specialist'):return 'N/A — financial business'
    if row.get('fcf')==0:return 'Undefined — zero FCF'
    return 'Data unavailable'


def remove_manual(db,issuer_id):
    with db:db.execute('DELETE FROM quality_watchlist WHERE issuer_id=?',(issuer_id,))
