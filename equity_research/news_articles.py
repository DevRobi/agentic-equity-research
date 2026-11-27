"""Resolve news leads and extract accessible publisher text without paid services."""
import json,re,time
from datetime import datetime,timezone
from urllib.parse import urlsplit,urljoin
from urllib.request import Request,build_opener
from urllib.error import HTTPError
from urllib.robotparser import RobotFileParser
from bs4 import BeautifulSoup
from . import app

AGENT='EquityResearch/1.0'

def initialize(db):
 db.execute('''CREATE TABLE IF NOT EXISTS news_article_attempts(
 lead_id TEXT PRIMARY KEY,status TEXT,document_id TEXT,url TEXT,error TEXT,checked_at TEXT)''');db.commit()

class PublisherClient:
 def __init__(self):self.robots={};self.last={}
 def allowed(self,url):
  app.public_url(url);p=urlsplit(url);base=f'{p.scheme}://{p.netloc}'
  if base not in self.robots:
   rp=RobotFileParser()
   try:raw=app.fetch(base+'/robots.txt',AGENT).decode('utf-8',errors='replace');rp.parse(raw.splitlines())
   except HTTPError as exc:
    if exc.code==404:rp.parse([])
    else:raise ValueError('Publisher robots policy unavailable: HTTP '+str(exc.code))
   self.robots[base]=rp
  if not self.robots[base].can_fetch(AGENT,url):raise ValueError('Publisher robots policy disallows automated collection')
  wait=1-(time.monotonic()-self.last.get(base,0))
  if wait>0:time.sleep(wait)
  self.last[base]=time.monotonic()
 def fetch(self,url):
  self.allowed(url);client=self
  class Redirect(app.SafeRedirect):
   def redirect_request(self,req,fp,code,msg,headers,newurl):
    client.allowed(newurl)
    return super().redirect_request(req,fp,code,msg,headers,newurl)
  with build_opener(Redirect()).open(Request(url,headers={'User-Agent':AGENT,'Accept':'text/html'}),timeout=20) as response:
   raw=response.read(5_000_001);final=response.geturl();mime=response.headers.get_content_type()
  if len(raw)>5_000_000:raise ValueError('Publisher page exceeds 5 MB limit')
  if mime not in ('text/html','application/xhtml+xml'):raise ValueError('Not an HTML article; use document collection for PDFs')
  return raw,final

def resolve(url):
 app.public_url(url)
 if urlsplit(url).hostname=='news.google.com':
  from googlenewsdecoder import gnewsdecoder
  result=gnewsdecoder(url,timeout=15)
  if not result.get('success'):raise ValueError('Google URL resolution failed: '+result.get('message','unknown'))
  url=result['decoded_url']
  app.public_url(url)
  if urlsplit(url).hostname=='news.google.com':raise ValueError('Google link did not resolve to a publisher')
 return url

def extract(raw,url,expected_title=''):
 import trafilatura
 soup=BeautifulSoup(raw,'html.parser')
 if re.search(r'"isAccessibleForFree"\s*:\s*(?:false|"false")',str(soup),re.I):
  raise ValueError('Publisher marks article as paywalled')
 title=(soup.find('meta',property='og:title') or {}).get('content') or (soup.title.get_text(' ',strip=True) if soup.title else '')
 # Reject interstitials before extraction; do not mistake challenge pages for articles.
 if re.search(r'access denied|just a moment|verify you are human|captcha|sign in to continue',title,re.I):raise ValueError('Publisher returned an access challenge')
 body=trafilatura.extract(raw,url=url,include_comments=False,include_tables=True,favor_precision=True)
 if not body or len(body)<700:raise ValueError('Insufficient readable article text; retain discovery lead')
 if re.search(r'subscribe to (?:continue|read)|sign in to (?:continue|read)|unlock (?:this|the) article',body,re.I):raise ValueError('Article appears gated or truncated')
 tokens=lambda x:set(re.findall(r'[^\W_]{4,}',x.casefold()))-{'news','group','with','from','that','this','about','company','search','snippet','discovery','lead'}
 wanted=tokens(expected_title);overlap=wanted & tokens(title+' '+body[:1800])
 if wanted and len(overlap)<min(3,len(wanted)):raise ValueError('Publisher text does not match the discovered headline')
 day=None
 meta=soup.find('meta',property='article:published_time') or soup.find('meta',attrs={'name':'date'})
 if meta:
  try:day=datetime.fromisoformat(meta.get('content','').replace('Z','+00:00')).date().isoformat()
  except ValueError:pass
 return dict(title=title or expected_title,text=body,published_at=day)

def collect(db,root,ticker,limit=8,lead_ids=None,progress=lambda msg:None,fetcher=None,resolver=resolve):
 from . import improvement,research_sources as src
 initialize(db)
 if not 1<=limit<=30:raise ValueError('Article limit must be 1–30')
 client=PublisherClient();fetcher=fetcher or client.fetch
 rows=db.execute("SELECT * FROM disclosures WHERE issuer_id=? AND scope='snippet' AND llm_allowed=1 ORDER BY CASE WHEN relation='company' THEN 0 ELSE 1 END, coalesce(published_at,created_at) DESC",(improvement.issuer(ticker),)).fetchall()
 out=[];attempted=0;started=time.monotonic()
 for row in rows:
  lead=dict(row)
  if lead_ids is not None and lead['id'] not in lead_ids:continue
  source=src.profile(db,lead['id'])
  if source.get('kind') not in ('news_search','gdelt','press_feed','rss'):continue
  prior=db.execute('SELECT * FROM news_article_attempts WHERE lead_id=?',(lead['id'],)).fetchone()
  if prior:
   if prior['status']=='collected':continue
   if (datetime.now(timezone.utc)-datetime.fromisoformat(prior['checked_at'])).total_seconds()<86400:continue
  if attempted>=limit or time.monotonic()-started>120:break
  attempted+=1;target=lead['url'];doc_id=None;error=''
  progress(ticker+' · Reading publisher article · '+lead['title'])
  try:
   target=resolver(target)
   raw,target=fetcher(target);packet=extract(raw,target,lead['title'])
   raw_hash=app.archive(root,raw)
   day=packet['published_at'] or lead['published_at']
   if day and day[:10]>datetime.now(timezone.utc).date().isoformat():raise ValueError('Future article date; verification required')
   child={**source,'kind':'news_article','url':target,'discovery_url':lead['url'],'lead_id':lead['id'],
          'publisher':urlsplit(target).hostname,'raw_html_hash':raw_hash,'extractor':'trafilatura',
          'publication_date_basis':'publisher metadata' if packet['published_at'] else 'discovery feed',
          'coverage_gap':'Extracted readable HTML; images, embeds and completeness not verified. Publisher claims require corroboration.'}
   result=src.ingest(db,root,ticker,packet['text'].encode(),packet['title'],target,child,day,'excerpt')
   if result.get('status') not in ('ready','already_registered'):raise ValueError('Article ingest failed: '+str(result))
   doc_id=result['document_id'];status='collected'
   out.append(dict(status=status,url=target,document_id=doc_id,characters=len(packet['text'])))
  except Exception as exc:
   status='article_failed';error=str(exc)[:400];out.append(dict(status=status,url=target,error=error))
  with db:db.execute('INSERT OR REPLACE INTO news_article_attempts VALUES(?,?,?,?,?,?)',(lead['id'],status,doc_id,target,error,app.now()))
 return out
