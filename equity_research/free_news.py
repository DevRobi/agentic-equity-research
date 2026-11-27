"""Free, bounded discovery. Headlines are leads, never substituted for articles."""
import json
import time
from urllib.error import HTTPError
from datetime import date, datetime
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl
from . import app

GLOBE='https://www.globenewswire.com/RssFeed/orgclass/1/feedTitle/GlobeNewswire%20-%20News%20about%20Public%20Companies'
PROFILES={
 'CCLD':(['CareCloud'],['revenue cycle management automation','medical billing artificial intelligence']),
 'ACNT':(['Ascent Industries'],['specialty chemicals capacity demand','specialty chemicals customer qualification']),
 'PESI':(['Perma-Fix','Perma Fix'],['nuclear waste treatment contracts','DOE cleanup waste funding']),
 'VPG':(['Vishay Precision'],['precision measurement industrial automation','force sensors weighing demand']),
 '6479.T':(['MinebeaMitsumi','Minebea Mitsumi','ミネベアミツミ'],['precision bearings data center cooling','industrial motors semiconductor demand']),
 'MU':(['Micron Technology'],['high bandwidth memory AI demand','DRAM supply capacity capital expenditure']),
}

def profile(db,ticker):
 row=db.execute('SELECT value FROM improvement_settings WHERE key=?',('news_profile:'+ticker,)).fetchone()
 if row:return json.loads(row[0])
 aliases,topics=PROFILES.get(ticker,([],[]))
 return dict(aliases=aliases,topics=topics)

def save_profile(db,ticker,aliases,topics):
 def clean(values):return list(dict.fromkeys(x.strip() for x in values if x.strip()))
 aliases,topics=clean(aliases),clean(topics)
 if not aliases:raise ValueError('Add at least one company name (not just a short ticker).')
 if len(aliases)>6 or len(topics)>6 or any(len(x)>150 for x in aliases+topics):raise ValueError('Use at most six aliases and six topics, each at most 150 characters.')
 with db:db.execute('INSERT OR REPLACE INTO improvement_settings VALUES(?,?)',('news_profile:'+ticker,json.dumps(dict(aliases=aliases,topics=topics))))

def register(db,ticker):
 from . import research_sources as src
 p=profile(db,ticker)
 if not p['aliases']:return []
 desired=[]
 # Individual searches preserve product/industry discoveries even without ticker mentions.
 for relation,queries in [('company',p['aliases']),('industry',p['topics'])]:
  for query in queries:
   q='"'+query.replace('"','')+'"' if relation=='company' else query
   gdelt='https://api.gdeltproject.org/api/v2/doc/doc?'+urlencode(dict(query=q,mode='artlist',format='json',maxrecords=20,timespan='3months',sort='datedesc'))
   google='https://news.google.com/rss/search?'+urlencode(dict(q=q+' when:90d',hl='en-US',gl='US',ceid='US:en'))
   desired.extend([(relation,'gdelt',gdelt),(relation,'news_search',google)])
 desired.append(('company','press_feed',GLOBE))
 ids=[]
 for relation,kind,url in desired:
  ids.append(src.save(db,ticker,kind,url,relation,'publisher claims / discovery',
   'Managed free discovery v1. Search match is not a verified issuer relationship. Headlines/feed text require original-source verification.',validation={'managed':'free_news_v1'}))
 # Only retire this module's superseded queries, never hand-added sources.
 with db:
  for source in src.sources(db,ticker):
   if source.get('validation',{}).get('managed')=='free_news_v1' and source['id'] not in ids:
    db.execute('DELETE FROM improvement_sources WHERE id=?',(source['id'],))
 return ids

def canonical(url):
 p=urlsplit(url)
 if p.scheme not in ('http','https') or not p.hostname or p.username or p.password:return None
 return urlunsplit((p.scheme,p.netloc,p.path,urlencode([(k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith('utm_') and k not in ('fbclid','gclid')]),''))

def collect(db,root,source,get,limit):
 from . import research_sources as src
 kind=source['kind'];items=[]
 if kind=='gdelt':
  row=db.execute("SELECT value FROM improvement_settings WHERE key='gdelt_next_request'").fetchone()
  wait=max(0,float(row[0])-time.time()) if row else 0
  if wait>6:raise ValueError('GDELT cooldown after rate limiting; other discovery sources continue. Retry later.')
  if wait:time.sleep(wait)
  with db:db.execute("INSERT OR REPLACE INTO improvement_settings VALUES('gdelt_next_request',?)",(str(time.time()+6),))
 try:raw=get(source['url'])
 except HTTPError as exc:
  if kind=='gdelt' and exc.code==429:
   with db:db.execute("INSERT OR REPLACE INTO improvement_settings VALUES('gdelt_next_request',?)",(str(time.time()+600),))
  raise
 app.archive(root,raw)
 if kind=='gdelt':
  payload=json.loads(raw)
  if not isinstance(payload,dict) or not isinstance(payload.get('articles'),list):raise ValueError('GDELT returned no article list; provider may be throttled or unavailable.')
  for row in payload['articles']:
   seen=row.get('seendate','');day=None
   try:day=datetime.strptime(seen,'%Y%m%dT%H%M%SZ').date().isoformat()
   except (ValueError,TypeError):pass
   items.append(dict(title=row.get('title','News lead'),url=row.get('url',''),content='',published_at=None,observed=day,
                     publisher=row.get('domain'),language=row.get('language')))
 else:
  aliases=profile(db,source['ticker'])['aliases']
  items=[i for i in app.parse_feed(raw) if any(a.casefold() in (i['title']+' '+i['content']).casefold() for a in aliases)]
 out=[];seen=set()
 for item in items:
  if len(seen)>=limit:break
  url=canonical(item.get('url',''))
  day=(item.get('published_at') or '')[:10] or None
  if not url or url in seen or (day and day>date.today().isoformat()) or (item.get('observed') and item['observed']>date.today().isoformat()):continue
  seen.add(url)
  child={**source,'original_url':url,'publisher':item.get('publisher') or urlsplit(url).hostname,
         'observed_by_provider':item.get('observed'),'language':item.get('language'),
         'perspective':'management press release' if kind=='press_feed' else 'unverified news discovery'}
  body=(item['title']+'\n'+item.get('content','')+'\nDiscovery lead only; not an independently verified fact or downloaded full article. '+
        'Retrieve original supporting documents before concluding business improvement.').encode()
  r=src.ingest(db,root,source['ticker'],body,item['title']+' [discovery lead]',url,child,day,'snippet')
  out.append(dict(url=url,**r))
 out.append(dict(status='feed_coverage',available=len(items),selected=len(seen),note='Bounded discovery; zero matches is not proof of no news. GDELT observation time is not publication time.'))
 return out

def collect_free(db,root,ticker,contact='',fetcher=app.fetch,progress=lambda message:None):
 from . import research_sources as src
 register(db,ticker);out=[];cache={}
 def cached(url,agent):
  if url not in cache:cache[url]=fetcher(url,agent)
  return cache[url]
 for s in src.sources(db,ticker):
  if s.get('validation',{}).get('managed')=='free_news_v1':
   progress(ticker+' · '+s['kind']+' · '+s['relation'])
   out.extend(src.collect_source(db,root,s,contact,fetcher=cached,limit=8,progress=progress))
 from . import news_articles
 out.extend(news_articles.collect(db,root,ticker,limit=8,progress=progress))
 return out
