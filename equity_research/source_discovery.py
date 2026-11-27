"""Bounded discovery from researched publisher indexes; never treats an index as a report."""
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit
from . import app

RELEVANT = re.compile(r'news|press|release|result|report|presentation|transcript|financial|earning|investor|quarter|annual|traffic|deliveries|revenue|library|決算|資料|開示|ニュース|財務|公告|營收|communiqu|rapport|resultat|informe|publicacion|hechos',re.I)
EXCLUDE = re.compile(r'privacy|cookie|terms|accessibility|modern.slavery|test.file|tear.sheet|remuneration|code.of.conduct|calendar|contacts?|subscribe|unsubscribe|login|signin|\.zip(?:$|\?)',re.I)

class Links(HTMLParser):
    def __init__(self):super().__init__();self.links=[];self.current=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='a' and a.get('href'):self.current={'href':a['href'],'text':a.get('title',''),'type':a.get('type','')}
        if tag=='link' and a.get('href') and re.search(r'rss|atom',a.get('type',''),re.I):self.links.append(dict(href=a['href'],text='',type=a.get('type','')))
    def handle_data(self,data):
        if self.current:self.current['text']+=' '+data
    def handle_endtag(self,tag):
        if tag=='a' and self.current:self.links.append(self.current);self.current=None

def discover(raw,url):
    if raw.lstrip().startswith(b'%PDF'):return []
    parser=Links();parser.feed(raw.decode('utf-8',errors='replace'));found={}
    for link in parser.links:
        target=urljoin(url,link['href']);parts=urlsplit(target)
        if parts.scheme!='https' or parts.username or parts.password:continue
        target=urlunsplit((parts.scheme,parts.netloc,parts.path,parts.query,''))
        label=' '.join(link['text'].split());context=parts.path+'?'+parts.query+' '+label
        if target==url or EXCLUDE.search(context) or re.search(r'\.(css|js|png|jpg|jpeg|svg|ico|woff2?)(?:$|\?)|GlobalBranding',context,re.I):continue
        if parts.hostname=='live.euronext.com' and parts.path=='/rss/company-pr-release' and not parts.query:continue
        feed=bool(re.search(r'rss|atom',link['type'],re.I) or re.search(r'(?:/rss|/feed)(?:/|$|\?)|pagetemplate=rss',target,re.I))
        document=bool(re.search(r'\.pdf(?:$|\?)|/static-files/|/node/\d+/pdf|/fichier/\d+/telecharger|[?&]ssbinary=true',target,re.I))
        sgx_gateway=parts.hostname=='links.sgx.com' and parts.path.startswith('/1.0.0/corporate-announcements/')
        if not feed and not document and not sgx_gateway and not RELEVANT.search(context):continue
        # Follow same-publisher HTML only; linked PDFs may live on a document CDN.
        if not feed and not document and parts.hostname!=urlsplit(url).hostname and not sgx_gateway:continue
        kind='rss' if feed else 'transcript' if 'transcript' in context.lower() else 'document'
        found[target]=dict(url=target,kind=kind,title=label or target,terminal=document,
                           discovered_from=url)
    return list(found.values())

def inspect_index(url,fetcher=app.fetch,agent='EquityResearch source discovery',limit=20):
    raw=fetcher(url,agent)
    links=discover(raw,url)
    # Give reports/transcripts priority; preserve publisher order within category.
    ranked=sorted(links,key=lambda x:(x['kind']!='rss',not x['terminal']))
    return raw,ranked[:limit],len(links)
