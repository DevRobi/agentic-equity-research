"""Refresh the researched source manifest without LLM calls. Bounded per issuer."""
import json,sys,logging
logging.getLogger("pypdf").setLevel(logging.ERROR)
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,disclosures
from equity_research.source_discovery import discover

PATH=Path(__file__).resolve().parents[1]/'config/improvement_toy_universe.json'

def inspect(row):
    saved={(s['kind'],s['url']):s for s in row['sources']};queue=[s for s in row['sources'] if s['kind']=='index'];checked=set();checked_pages=0
    def verify(source):
        if '--indexes-only' in sys.argv and source['kind']!='index' and source.get('check') in ('retrieved','feed parsed','CSV retrieved'):return None
        url=source['url'];target='https://fred.stlouisfed.org/graph/fredgraph.csv?id='+url if source['kind']=='fred' else url
        source.pop('error',None)
        try:
            raw=app.fetch(target,'EquityResearch public source discovery');source['checked_at']=app.now()
            cache=PATH.parent.parent/'.cache/source_validation';cache.mkdir(parents=True,exist_ok=True)
            (cache/app.digest(target.encode())).write_bytes(raw)
            if source['kind'] in ('rss','news_search'):
                items=app.parse_feed(raw);source.update(check='feed parsed',items=len(items))
            elif source['kind']=='fred':
                if b'DATE' not in raw.upper()[:100]:raise ValueError('Not an economic CSV')
                source['check']='CSV retrieved'
            else:
                pages,_,_=disclosures.extract(raw,target)
                n=sum(len(t) for _,t in pages);source.update(check='retrieved' if n>=300 else 'thin page / coverage gap',extracted_characters=n)
            return raw
        except Exception as exc:source.update(check='fetch failed',error=str(exc)[:240]);return None
    while queue and checked_pages<8:
        s=queue.pop(0)
        if s['url'] in checked:continue
        checked.add(s['url']);checked_pages+=1;raw=verify(s)
        if raw is None:continue
        links=discover(raw,s['url'])
        # bounded expansion: 4 additional indexes, 12 directly linked research documents per company
        for link in links:
            kind=link['kind'] if link['terminal'] or link['kind']=='rss' else 'index'
            if (kind,link['url']) in saved:continue
            if kind=='index' and sum(x.get('auto_discovered',False) and x['kind']=='index' for x in saved.values())>=4:continue
            if kind in ('document','transcript') and sum(x.get('auto_discovered',False) and x['kind'] in ('document','transcript') for x in saved.values())>=12:continue
            child=dict(kind=kind,url=link['url'],notes=link['title']+' | Linked by '+s['url'],auto_discovered=True,check='linked, not fetched')
            saved[(kind,child['url'])]=child
            if kind=='index':queue.append(child)
    # Validate all terminal documents and feeds, retaining failures rather than silently dropping them.
    for s in saved.values():
        if s['url'] not in checked:verify(s)
    row['sources']=list(saved.values())
    print(row['ticker'],len(saved),'sources;',sum(s.get('check')=='fetch failed' for s in saved.values()),'failed',flush=True)
    return row

if __name__=='__main__':
    rows=json.loads(PATH.read_text())
    selected={x for x in sys.argv[1:] if not x.startswith('--')}
    todo=[r for r in rows if not selected or r['ticker'] in selected]
    with ThreadPoolExecutor(max_workers=4) as pool:updated={r['ticker']:r for r in pool.map(inspect,todo)}
    rows=[updated.get(r['ticker'],r) for r in rows]
    PATH.write_text(json.dumps(rows,indent=2))
    report=['# Improvement source coverage','',f'Checked {app.now()}. Registered sources are not a guarantee of complete coverage.','', '| Company | Sources | Retrieved/parsed | Failed | Thin pages |','|---|---:|---:|---:|---:|']
    for r in rows:
        ss=r['sources'];report.append(f"| {r['ticker']} — {r['name']} | {len(ss)} | {sum(s.get('check') in ('retrieved','feed parsed','CSV retrieved') for s in ss)} | {sum(s.get('check')=='fetch failed' for s in ss)} | {sum('thin' in s.get('check','') for s in ss)} |")
    report+=['','SEC CIK connectors and valuation snapshots are additional. SEC downloads require a contact email. News-search results are snippets, not articles. No audio transcription or paid research access.','']
    for r in rows:
        report+=['## '+r['ticker']+' — '+r['name'],'']
        for s in r['sources']:report.append(f"- {s['kind']}: {s['url']} — {s.get('check','unchecked')}"+((' — '+s['error']) if s.get('error') else ''))
    (PATH.parent.parent/'docs'/'SOURCE_COVERAGE.md').write_text('\n'.join(report))
