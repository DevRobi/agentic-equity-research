"""Persisted evidence connectors with source provenance and honest retrieval scope."""
import csv
import io
import json
import re
import time
from datetime import date
from urllib.parse import urljoin, urlparse
from . import app, disclosures

KINDS=('gdelt','press_feed','exchange','sec','index','news_search','document','rss','transcript','research','economic_csv','fred','valuation')
RELATIONS=('company','competitor','customer','supplier','industry','regulator','macro')

def initialize(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS improvement_settings(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS improvement_sources(id TEXT PRIMARY KEY,ticker TEXT,payload TEXT);
    CREATE TABLE IF NOT EXISTS improvement_source_runs(id INTEGER PRIMARY KEY,source_id TEXT,created_at TEXT,result TEXT);
    CREATE TABLE IF NOT EXISTS disclosure_provenance(document_id TEXT PRIMARY KEY,payload TEXT);
    ''')

def save(db,s,kind,url,relation='company',perspective='primary',notes='',published=None,validation=None):
    from .improvement import ticker
    s=ticker(s)
    if kind not in KINDS or relation not in RELATIONS:raise ValueError('Invalid source type or relationship')
    if kind=='exchange':
        from .international_filings import PROFILES
        if s not in PROFILES or url!=PROFILES[s][1]:raise ValueError('Exchange connectors require a researched issuer mapping and its registered URL')
    elif kind=='sec':
        if not re.fullmatch(r'[0-9]{1,10}',url):raise ValueError('Enter a numeric SEC CIK')
    elif kind=='fred':
        if not re.fullmatch(r'[A-Za-z0-9_]+',url):raise ValueError('Enter a FRED series ID')
    elif kind!='valuation':
        if urlparse(url).scheme!='https':raise ValueError('Source URL must use HTTPS')
    if published:date.fromisoformat(published)
    source=dict(ticker=s,kind=kind,url=url,relation=relation,perspective=perspective,notes=notes,published=published)
    if validation:source['validation']=validation
    sid=app.digest(json.dumps([s,kind,url,relation]).encode())
    with db:db.execute('INSERT OR REPLACE INTO improvement_sources VALUES(?,?,?)',(sid,s,json.dumps(source)))
    return sid

def sources(db,s):
    return [dict(id=r['id'],**json.loads(r['payload'])) for r in db.execute('SELECT * FROM improvement_sources WHERE ticker=?',(s,))]

def profile(db,document_id):
    row=db.execute('SELECT payload FROM disclosure_provenance WHERE document_id=?',(document_id,)).fetchone()
    if row:
        try:
            value=json.loads(row[0])
            if isinstance(value,dict):return value
        except (ValueError,TypeError):pass
    return {'kind':'filing_or_supplemental','perspective':'source claims require verification','coverage_gap':'Source provenance missing or unreadable'}

def ingest(db,root,s,raw,title,url,source,day=None,scope='full_text'):
    from .improvement import issuer
    result=disclosures.ingest(db,root,issuer_id=issuer(s),raw=raw,title=title,url=url,
            published_at=day,doc_type=source.get('doc_type', 'transcript' if source['kind']=='transcript' else 'other'),
            relation=source['relation'],allow_ai=True,scope=scope)
    provenance=dict(source,scope=scope,retrieved_at=app.now(),publication_date=day,
                    caution='Source category/relationship are user labels, not verified independence or reliability.')
    with db:db.execute('INSERT OR REPLACE INTO disclosure_provenance VALUES(?,?)',(result['document_id'],json.dumps(provenance)))
    return result

def economic_text(raw,source):
    # Preserve labels and values; do not infer units, revisions or causality from correlations.
    if raw.lstrip().startswith(b'<'):raise ValueError('Expected CSV, received an HTML/XML response')
    rows=list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
    if len(rows)<2 or len(rows[0])<2:raise ValueError('Expected a CSV table with a header and observations')
    header=rows[0];data=rows[1:];selected=data[-240:]
    body=io.StringIO();writer=csv.writer(body);writer.writerow(header);writer.writerows(selected)
    return (f"Economic series: {source['url']}\nSource notes/units: {source['notes'] or 'Not supplied; do not infer units'}\n"
        f"Retrieved: {app.now()}. Current available vintage, NOT point-in-time historical data. Observation dates are not publication dates.\n"
        f"Showing last {len(selected)} of {len(data)} rows in provider order.\n"+body.getvalue()).encode()

def valuation_text(s,factory=None):
    if factory is None:
        import yfinance as yf
        factory=yf.Ticker
    info=factory(s).get_info()
    fields=['longName','currency','financialCurrency','regularMarketPrice','regularMarketTime','marketCap',
            'trailingPE','forwardPE','priceToBook','totalCash','totalDebt','totalRevenue','operatingCashflow',
            'freeCashflow','profitMargins','operatingMargins','returnOnEquity','sharesOutstanding','lastFiscalYearEnd','mostRecentQuarter']
    return ('Valuation context from Yahoo Finance, retrieved '+app.now()+'. Vendor data, not filing-verified. '
        'Price and marketCap use currency; cash/debt/financial amounts use financialCurrency. '
        'Never mix these currencies. Cash-flow summary is provider-defined, not verified FY. '
        'Trailing/forward earnings can be cyclical or estimated; valuation ratios are not protection guarantees. '
        'Balance-sheet maturity schedule, restricted cash and maintenance capex require filings.\n'+json.dumps({k:info.get(k) for k in fields},indent=2)).encode()

def collect_source(db,root,source,contact='',fetcher=app.fetch,factory=None,limit=8,progress=lambda msg:None):
    if not 1<=limit<=20:raise ValueError('Feed limit must be 1–20')
    s=source['ticker'];kind=source['kind'];url=source['url'];out=[]
    agent='EquityResearch evidence '+contact
    started=time.monotonic()
    def get(target):
        if time.monotonic()-started>60:raise TimeoutError('Source collection budget exceeded (60 seconds); remaining links skipped. Retry this source later.')
        progress('Downloading '+target)
        if (urlparse(target).hostname or '').endswith('sec.gov') and '@' not in contact:raise ValueError('SEC needs a contact email')
        return fetcher(target,agent)
    def add(raw,title,target,day=None,scope='full_text'):
        r=ingest(db,root,s,raw,title,target,source,day,scope);out.append(dict(url=target,**r))
    try:
        if kind in ('gdelt','press_feed'):
            from .free_news import collect
            out.extend(collect(db,root,source,get,limit))
        elif kind=='exchange':
            from . import international_filings
            out.extend(international_filings.collect(s,get,add,limit))
        elif kind=='sec':
            from .improvement import recent_filings
            cik=int(url)
            data=json.loads(get(f'https://data.sec.gov/submissions/CIK{cik:010d}.json'))
            selected=recent_filings(data)
            if source['relation']!='company':
                annual=next((f for f in selected if f['kind']=='annual'),None)
                selected=([annual] if annual else [])+[f for f in selected if f is not annual][:1]
            if not selected:out.append(dict(url=url,status='failed',error='No supported recent filings'))
            for filing in selected:
                acc=filing['acc'];doc=filing['document']
                if not re.fullmatch(r'[0-9-]+',acc) or not re.fullmatch(r'[\w.-]+',doc):continue
                target=f'https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}'
                source={**source,'doc_type':filing['kind']}
                try:add(get(target),data.get('name',s)+' '+filing['form']+' '+filing['date'],target,filing['date'])
                except Exception as exc:out.append(dict(url=target,status='failed',error=str(exc)[:400]))
                if filing['form'] in ('8-K','6-K'):
                    base=target.rsplit('/',1)[0]+'/'
                    try:
                        index=json.loads(get(base+'index.json'))
                        names=[x['name'] for x in index['directory']['item'] if re.search(r'(ex.?99|exhibit.?99)',x['name'],re.I) and re.fullmatch(r'[\w.-]+\.html?',x['name'],re.I)]
                        for name in names[:2]:
                            source={**source,'doc_type':'results'}
                            try:add(get(base+name),data.get('name',s)+' exhibit '+name,base+name,filing['date'])
                            except Exception as exc:out.append(dict(url=base+name,status='failed',error=str(exc)[:300]))
                    except Exception as exc:out.append(dict(url=base,status='failed',error='Exhibit discovery: '+str(exc)[:300]))
        elif kind=='index':
            from .source_discovery import inspect_index
            raw,links,total=inspect_index(url,fetcher=lambda u,a:get(u),limit=limit)
            app.archive(root,raw)
            # Keep visible index data (e.g. monthly revenue), explicitly scoped as an excerpt.
            add(raw,'Publisher index snapshot '+url,url,None,'excerpt')
            if not links:out.append(dict(url=url,status='failed',error='No relevant document links found; index may require JavaScript or a dedicated connector.'))
            for link in links:
                child={**source,'kind':link['kind'],'url':link['url'],
                       'notes':source.get('notes','')+' Discovered from '+url}
                if link['kind']=='rss':
                    try:
                        feed=get(link['url']);app.parse_feed(feed)
                        child['id']=save(db,s,'rss',link['url'],source['relation'],source['perspective'],child['notes'])
                        out.append(dict(url=link['url'],status='feed_discovered'))
                        out.extend(collect_source(db,root,child,contact,fetcher,factory,limit))
                    except Exception as exc:out.append(dict(url=link['url'],status='failed',error=str(exc)[:300]))
                    continue
                try:
                    content=get(link['url'])
                    r=ingest(db,root,s,content,link['title'],link['url'],child,None)
                    out.append(dict(url=link['url'],**r))
                except Exception as exc:out.append(dict(url=link['url'],status='failed',error=str(exc)[:300]))
            out.append(dict(status='index_coverage',available=total,selected=len(links),
                            note='Bounded linked-document discovery; no claim of exhaustive coverage or publication dates.'))
        elif kind=='news_search':
            raw=get(url);app.archive(root,raw);items=app.parse_feed(raw)
            items=[i for i in items if not i.get('published_at') or i['published_at'][:10]<=date.today().isoformat()]
            for item in items[:limit]:
                # Aggregator redirects are discovery leads, never full articles or independent corroboration.
                body=(item['title']+'\n'+item['content']+'\nNews discovery lead only. Verify identity and original publisher before using as evidence.').encode()
                add(body,item['title']+' [news search snippet]',item['url'],item['published_at'][:10] if item.get('published_at') else None,'snippet')
            out.append(dict(status='feed_coverage',available=len(items),selected=min(limit,len(items))))
        elif kind=='valuation':
            add(valuation_text(s,factory),'Current valuation context '+s,'https://finance.yahoo.com/quote/'+s+'/',date.today().isoformat())
        elif kind=='rss':
            raw=get(url);app.archive(root,raw)
            items=app.parse_feed(raw)
            items=sorted(items,key=lambda x:x.get('published_at') or '',reverse=True)
            items=[i for i in items if not i.get('published_at') or i['published_at'][:10]<=date.today().isoformat()]
            for item in items[:limit]:
                target=urljoin(url,item['url']);day=item['published_at'][:10] if item.get('published_at') else None
                try:
                    if not item['url']:raise ValueError('Feed item lacks article URL')
                    add(get(target),item['title'],target,day)
                except Exception as exc:
                    out.append(dict(url=target,status='article_failed',error=str(exc)[:300]))
                    # The abstract remains explicitly a snippet, never represented as the article.
                    if item['content']:add(item['content'].encode(),item['title']+' [feed summary only]',target,day,'snippet')
            out.append(dict(status='feed_coverage',available=len(items),selected=min(limit,len(items))))
        elif kind in ('fred','economic_csv'):
            target='https://fred.stlouisfed.org/graph/fredgraph.csv?id='+url if kind=='fred' else url
            raw=get(target);app.archive(root,raw)
            add(economic_text(raw,source),'Economic data '+url,target,None,'excerpt')
        else:add(get(url),kind+' '+url,url,source.get('published'))
    except Exception as exc:out.append(dict(url=url,status='failed',error=str(exc)[:400]))
    if kind in ('news_search','gdelt','press_feed') and fetcher is app.fetch:
        from . import news_articles
        ids={r['document_id'] for r in out if r.get('document_id')}
        if ids:out.extend(news_articles.collect(db,root,s,limit=3,lead_ids=ids,progress=progress))
    with db:db.execute('INSERT INTO improvement_source_runs(source_id,created_at,result) VALUES(?,?,?)',(source['id'],app.now(),json.dumps(out)))
    return out

def collect_registered(db,root,s,contact='',fetcher=app.fetch,progress=lambda msg:None):
    output=[]
    registered=sources(db,s)
    for number,source in enumerate(registered,1):
        prefix=f'Source {number}/{len(registered)} · '
        progress(prefix+'Collecting '+source['kind']+' '+source['url'])
        output.extend(collect_source(db,root,source,contact,fetcher,progress=lambda message:progress(prefix+message)))
    return output

def discover_registered(db,s,contact='',fetcher=app.fetch,progress=lambda msg:None):
    """Register links from saved publisher indexes, preserving manually supplied metadata."""
    from .source_discovery import inspect_index
    existing={(x['kind'],x['url']) for x in sources(db,s)};out=[]
    for source in [x for x in sources(db,s) if x['kind']=='index'][:12]:
        progress('Discovering '+source['url'])
        try:
            raw,links,total=inspect_index(source['url'],fetcher,agent='EquityResearch discovery '+contact,limit=20)
            for link in links:
                # Keep HTML index traversal bounded to saved seeds; direct reports and feeds are persistent.
                if not link['terminal'] and link['kind']!='rss':continue
                if (link['kind'],link['url']) in existing:continue
                validation={'check':'linked, not fetched','checked_at':app.now()}
                if link['kind']=='rss':
                    items=app.parse_feed(fetcher(link['url'],'EquityResearch discovery '+contact))
                    validation.update(check='feed parsed',items=len(items))
                save(db,s,link['kind'],link['url'],source['relation'],source['perspective'],
                     link['title']+' | Discovered from '+source['url'],validation=validation)
                existing.add((link['kind'],link['url']));out.append(dict(url=link['url'],status='registered'))
            out.append(dict(url=source['url'],status='discovery_coverage',available=total,selected=len(links)))
        except Exception as exc:out.append(dict(url=source['url'],status='failed',error=str(exc)[:300]))
    return out

def health(db,s):
    rows=[]
    for source in sources(db,s):
        validation=source.get('validation',{});status=validation.get('check','not checked')
        last=db.execute('SELECT created_at,result FROM improvement_source_runs WHERE source_id=? ORDER BY id DESC LIMIT 1',(source['id'],)).fetchone()
        checked=validation.get('checked_at');error=validation.get('error','')
        if last:
            results=json.loads(last['result']);failed=[r for r in results if r.get('status') in ('failed','article_failed')]
            status='partial / failed' if failed else 'collected';checked=last['created_at'];error='; '.join(r.get('error','') for r in failed)[:400]
        rows.append(dict(company=s,kind=source['kind'],relation=source['relation'],url=source['url'],status=status,checked_at=checked,error=error))
    return rows
