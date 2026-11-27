"""Check supplied official source URLs and discover explicitly linked feeds/PDFs."""
import json,re,sys
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin,urlparse
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,disclosures
class Links(HTMLParser):
 def __init__(self):super().__init__();self.links=[]
 def handle_starttag(self,t,attrs):
  a=dict(attrs)
  if t in ('a','link') and a.get('href'):self.links.append((a['href'],a.get('type','')))

def inspect(row):
 additions=[]
 for source in list(row['sources']):
  url=source['url']
  try:
   raw=app.fetch(url,'EquityResearch personal research source validation')
   pages,_,_=disclosures.extract(raw,url)
   source['check']='retrieved';source['checked_at']=app.now();source['extracted_characters']=sum(len(t) for _,t in pages)
   if raw.startswith(b'%PDF'):continue
   p=Links();p.feed(raw.decode('utf-8',errors='replace'))
   feeds=[];pdfs=[]
   for href,typ in p.links:
    link=urljoin(url,href)
    if urlparse(link).scheme!='https':continue
    if 'rss' in typ or 'atom' in typ or re.search(r'(rss|feed)([/.?]|$)',link,re.I):feeds.append(link)
    elif re.search(r'\.pdf(?:\?|$)',link,re.I) and not re.search(r'(privacy|cookie|terms|policy|remuneration)',link,re.I):pdfs.append(link)
   for link in list(dict.fromkeys(feeds))[:2]:
    try:
     items=app.parse_feed(app.fetch(link,'EquityResearch source validation'))
     if items:additions.append(dict(kind='rss',url=link,notes='Feed linked by official issuer page; no automatic inference of independent corroboration.',check='feed parsed',items=len(items)))
    except Exception:pass
   # Register a small initial subset, preserving index for future discovery. Not exhaustive.
   for link in list(dict.fromkeys(pdfs))[:2]:
    additions.append(dict(kind='document',url=link,notes='Document link discovered on official IR index '+url+'. Not yet downloaded; date unknown until verified.',check='linked, not fetched'))
  except Exception as e:source['check']='fetch failed';source['error']=str(e)[:200]
 row['sources']+=additions
 print(row['ticker'],row['sources'][0]['check'],len(additions),'discovered',flush=True)
 return row
path=Path('config/improvement_toy_universe.json');rows=json.loads(path.read_text())
with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(inspect,rows))
path.write_text(json.dumps(rows,indent=2))
