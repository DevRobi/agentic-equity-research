"""Explicit global issuer routes; bounded collection, never an exhaustive filing archive."""
import json,re
from datetime import date,timedelta
from urllib.parse import urljoin,urlsplit
from .source_discovery import Links,discover

PROFILES = {
 '6479.T': ('TDnet / MinebeaMitsumi IR','https://www.minebeamitsumi.com/english/corp/investors/',
 'TDnet recent window plus official IR reports, presentations and transcripts; EDINET requires a separate API key.',
 [('index','https://www.minebeamitsumi.com/english/corp/investors/'),
 ('index','https://www.minebeamitsumi.com/english/corp/investors/disclosure/financial/p2026/'),('tdnet','64790')]),
 'TVA-B.TO': ('SEDAR+', 'https://www.sedarplus.ca/', 'Interactive SEDAR search; refresh via official TVA reports.', [('index','https://www.groupetva.ca/rechercher?p=0&recherche=2026'),('document','https://www.sedarplus.ca/csa-party/records/document.html?id=746df487fef828fd0e664ea57a60a60247f731d2e5759dec7159c66f7411a722')]),
 'DG.PA': ('Euronext', 'https://live.euronext.com/en/listview/company-press-release/002963', '', [('euronext','https://live.euronext.com/en/listview/company-press-release/002963'),('index','https://www.vinci.com/en/finance/investors/history-results')]),
 'DOV.MI': ('eMarket STORAGE', 'https://www.emarketstorage.it/it/comunicati-finanziari?azienda=1589', '', [('emarket','https://www.emarketstorage.it/it/comunicati-finanziari?azienda=1589')]),
 'AENA.MC': ('CNMV', 'https://www.cnmv.es/portal/consultas/ifa/listadoifa?id=0&lang=es&nif=A86212420', 'ESEF ZIP packages require separate extraction; PDF reports supported.', [('cnmv','https://www.cnmv.es/portal/consultas/ifa/listadoifa?id=0&lang=es&nif=A86212420')]),
 '7409.T': ('TDnet / JPX','https://www.release.tdnet.info/inbs/I_main_00.html','TDnet: last seven days, at most five pages/day. EDINET API requires a separate key.', [('tdnet','74090'),('document','https://www2.jpx.co.jp/disc/74090/140120260513529809.pdf')]),
 '6268.T': ('TDnet / JPX','https://www.release.tdnet.info/inbs/I_main_00.html','TDnet: last seven days, at most five pages/day. EDINET API requires a separate key.', [('tdnet','62680'),('index','https://www.nabtesco.com/en/about/ir/library/settlement/')]),
 'BYMA.BA': ('CNV','https://www.cnv.gov.ar/SitioWeb/Empresas/Empresa/30715471953','CNV interactive issuer portal; automated reports use the issuer financial-report mirror.', [('index','https://www.byma.com.ar/relacion-con-inversores/informacion-financiera')]),
 'XTB.WA': ('ESPI / EBI','https://ir.xtb.com/en/reports/current-reports/','Official issuer mirror of regulatory disclosures, not a direct GPW API.', [('index','https://ir.xtb.com/en/reports/current-reports/'),('index','https://ir.xtb.com/en/reports/financial-reports/')]),
 'AIR.PA': ('Euronext / AFM','https://live.euronext.com/en/product/equities/NL0000235190-XPAR/company-information','Exchange page is dynamic; collection uses Airbus official financial reports.', [('index','https://www.airbus.com/en/investors/financial-results')]),
 'KUO.SI': ('SGX','https://links.sgx.com/1.0.0/corporate-information/2871','Issuer announcement index discovers SGX attachments; not a complete SGX archive.', [('index','https://internationalcementgroup.com/categories-investors/announcements/'),('sgx','https://links.sgx.com/1.0.0/corporate-announcements/G8KJK4XLK765MBB7/')]),
 '3006.TW': ('TWSE / MOPS','https://openapi.twse.com.tw/v1/opendata/t187ap05_L','TWSE monthly revenue is structured evidence, not a full filing. Financial PDFs come from official issuer IR.', [('twse','https://openapi.twse.com.tw/v1/opendata/t187ap05_L'),('index','https://www.esmt.com.tw/en/investor/financial')]),
 'ENH.OL': ('Euronext Oslo','https://live.euronext.com/en/listview/company-press-release/124848','', [('euronext','https://live.euronext.com/en/listview/company-press-release/124848'),('index','https://www.energyholdings.cy/investors/financial-reports/')]),
}

def register(db,s):
    from . import research_sources as src
    if s not in PROFILES:return False
    provider,url,gap,_=PROFILES[s]
    src.save(db,s,'exchange',url,notes=provider+'. '+gap+' Bounded discovery; see collection results for failures.',perspective='primary / official')
    return True

def links(raw,url,kind):
    parser=Links();parser.feed(raw.decode('utf-8',errors='replace'))
    matches=[]
    for item in parser.links:
        target=urljoin(url,item['href']);p=urlsplit(target)
        if p.scheme!='https':continue
        valid=(kind=='cnmv' and p.hostname in ('www.cnmv.es','internet.cnmv.es') and p.path=='/webservices/verdocumento/ver') or (kind=='emarket' and p.hostname=='www.emarketstorage.it' and (re.fullmatch('/it/node/[0-9]+',p.path) or (p.path.startswith('/sites/default/files/comunicati/') and p.path.endswith('.pdf')))) or (kind=='euronext' and p.hostname=='live.euronext.com' and '/products/equities/company-news/' in p.path) or (kind=='sgx' and p.hostname=='links.sgx.com' and (p.path.lower().endswith('.pdf') or p.path.lower().endswith('fileopen.aspx') or p.path.lower().endswith('fileopen.ashx')))
        if valid and target not in [x['url'] for x in matches]:matches.append(dict(url=target,title=' '.join(item['text'].split()) or target))
    if kind=='euronext':
        for node,title in re.findall(r'<a[^>]*data-node-nid="([0-9]+)"[^>]*>(.*?)</a>',raw.decode('utf-8',errors='replace'),re.S):
            matches.append(dict(url='https://live.euronext.com/en/node/'+node,title=re.sub('<[^>]+>','',title).strip()))
    return matches

def tdnet_links(raw,url,code):
    result=[]
    for row in re.findall(rb'<tr\b[^>]*>.*?</tr>',raw,re.S|re.I):
        m=re.search(rb'<td[^>]*\bkjCode\b[^>]*>\s*([^<]+)',row)
        if not m or m[1].decode().strip()!=code:continue
        result.extend(x for x in discover(row,url) if x['terminal'])
    return result

def collect(s,get,add,limit=8,today=None):
    provider,portal,gap,routes=PROFILES[s];out=[];seen=set();today=today or date.today()
    def download(link,day=None):
        target=link['url']
        if target in seen:return
        seen.add(target)
        try:
            raw=get(target)
            if raw.startswith(b'PK'):raise ValueError('ESEF ZIP package unsupported; use issuer PDF fallback')
            add(raw,provider+' '+link.get('title',s),target,day)
            # Filing gateway pages may link the actual PDF; archive both with provenance.
            if not raw.lstrip().startswith(b'%PDF'):
                attachments=links(raw,target,'sgx') if 'links.sgx.com' in target else [x for x in discover(raw,target) if x['terminal']]
                for child in attachments[:2]:
                    if child['url'] not in seen:
                        seen.add(child['url']);add(get(child['url']),child['title'],child['url'],day)
        except Exception as exc:out.append(dict(url=target,status='failed',error=str(exc)[:300]))
    for kind,url in routes:
        try:
            if kind=='tdnet':
                count=0
                for offset in range(7):
                    day=today-timedelta(days=offset)
                    base=f'https://www.release.tdnet.info/inbs/I_list_001_{day:%Y%m%d}.html'
                    try:raw=get(base)
                    except Exception as exc:
                        out.append(dict(url=base,status='failed',error=str(exc)[:200]));continue
                    parser=Links();parser.feed(raw.decode('utf-8',errors='replace'))
                    pages=list(dict.fromkeys(urljoin(base,x['href']) for x in parser.links if re.fullmatch(r'I_list_\d{3}_'+day.strftime('%Y%m%d')+r'\.html',x['href'])))
                    for page in [base]+[x for x in pages if x!=base][:4]:
                        content=raw if page==base else get(page)
                        for link in tdnet_links(content,page,url):
                            if count<limit:download(link,day.isoformat());count+=1
                    if count>=limit:break
                out.append(dict(status='exchange_window',days=7,selected=count,max_pages_per_day=5,note='Zero matches means none found in this bounded window; not proof of no disclosures.'))
            elif kind=='twse':
                rows=json.loads(get(url));rows=[r for r in rows if str(r.get('公司代號','')).strip()=='3006']
                if not rows:raise ValueError('No exact TWSE company-code match for 3006')
                body=('TWSE monthly revenue, company 3006 only. Original Chinese fields and ROC dates preserved. Amount units must be verified before cross-source comparisons. Retrieved snapshot; not a complete filing.\n'+json.dumps(rows,ensure_ascii=False,indent=2)).encode()
                add(body,'TWSE 3006 monthly revenue',url,None,'excerpt')
            elif kind=='document':download(dict(url=url,title=s+' filing'))
            else:
                raw=get(url)
                found=discover(raw,url) if kind=='index' else links(raw,url,kind)
                if kind=='index':found=sorted([x for x in found if x['kind']!='rss'],key=lambda x:not x.get('terminal',False))
                if not found:raise ValueError('No supported filing links found; source may require JavaScript')
                for link in found[:limit]:download(link)
                out.append(dict(url=url,status='exchange_coverage',available=len(found),selected=min(limit,len(found))))
        except Exception as exc:out.append(dict(url=url,status='failed',error=str(exc)[:300]))
    if gap:out.append(dict(status='coverage_gap',url=portal,note=gap))
    return out
