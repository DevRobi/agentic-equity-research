"""Resolve web-discovered PubMed records through original NLM publication data."""
import calendar
from datetime import date
import re
from urllib.parse import urlsplit,urlencode,unquote
import json
import time
from urllib.error import HTTPError
import xml.etree.ElementTree as ET
from .clinical_discovery import EUTILS,_text


def pubmed_id(url):
    parts=urlsplit(url)
    return re.fullmatch(r'/(\d+)/?',parts.path).group(1) if parts.hostname=='pubmed.ncbi.nlm.nih.gov' and re.fullmatch(r'/(\d+)/?',parts.path) else None


def identifiers(url):
    value=unquote(url)
    doi=re.search(r'10\.\d{4,9}/[^\s"<>?#]+',value,re.I)
    if doi:return 'doi',re.sub(r'/(?:full|fulltext|abstract)/?$','',doi[0]).rstrip('/')
    pii=re.search(r'S\d{4}-?\d{4}\(\d{2}\)\d{5}-\d',value,re.I)
    if pii:return 'pii',pii[0]
    return None


def identifier_key(value):return re.sub(r'[^a-z0-9]','',value.lower())


def nlm_fetch(fetcher,url,agent):
    # NLM rate limits and transient failures are source availability, not evidence
    # that a publication does not exist. Keep retries bounded and spaced.
    for attempt in range(3):
        try:return fetcher(url,agent)
        except HTTPError as exc:
            if exc.code not in (429,500,502,503,504) or attempt==2:raise
            time.sleep(2*(attempt+1))


def resolve_abstract(url,fetcher):
    """Resolve an exact discovered DOI/PII to NLM; never title-match a paper."""
    identity=identifiers(url)
    if not identity:return None
    kind,value=identity
    raw=nlm_fetch(fetcher,EUTILS+'esearch.fcgi?'+urlencode(dict(db='pubmed',retmode='json',retmax=2,term=value+'[aid]')),'EquityResearch exact publication identifier resolution')
    ids=json.loads(raw).get('esearchresult',{}).get('idlist',[])
    if len(ids)!=1 or not isinstance(ids[0],str) or not ids[0].isdigit():raise ValueError('No unique original PubMed record for publication identifier')
    resolved='https://pubmed.ncbi.nlm.nih.gov/'+ids[0]+'/'
    source=original_abstract(resolved,fetcher,expected_identifier=identity)
    source.update(resolved_url=resolved,discovered_url=url,publication_identifier={kind:value})
    return source


def original_abstract(url,fetcher,expected_identifier=None):
    pmid=pubmed_id(url)
    if not pmid:return None
    raw=nlm_fetch(fetcher,EUTILS+'efetch.fcgi?'+urlencode(dict(db='pubmed',retmode='xml',id=pmid)),'EquityResearch original PubMed record')
    if b'<!ENTITY' in raw.upper():raise ValueError('Unsafe inline XML entities')
    article=ET.fromstring(raw).find('.//PubmedArticle')
    if article is None or _text(article.find('.//MedlineCitation/PMID'))!=pmid:raise ValueError('PubMed record identity mismatch')
    if expected_identifier:
        kind,value=expected_identifier
        candidates=[_text(node) for node in article.findall('.//ArticleId') if node.get('IdType')==kind]
        candidates += [_text(node) for node in article.findall('.//ELocationID') if node.get('EIdType')==kind]
        if not any(identifier_key(candidate)==identifier_key(value) for candidate in candidates):
            raise ValueError('PubMed publication identifier mismatch')
    day=None;basis=''
    for path in ('.//Article/ArticleDate','.//Journal/JournalIssue/PubDate'):
        node=article.find(path)
        if node is None:continue
        year=_text(node.find('Year'));month=_text(node.find('Month'));number=_text(node.find('Day'))
        if not year.isdigit():continue
        if month and not month.isdigit():month={name:str(i) for i,name in enumerate(calendar.month_abbr) if name}.get(month[:3],'')
        try:
            m=int(month) if month else 12
            d=int(number) if number else calendar.monthrange(int(year),m)[1]
            day=date(int(year),m,d).isoformat()
            basis='Original NLM publication metadata'+('; incomplete dates conservatively resolved to period end' if not month or not number else '')
            break
        except ValueError:continue
    title=_text(article.find('.//Article/ArticleTitle'))
    abstract='\n'.join(_text(node) for node in article.findall('.//Article/Abstract/AbstractText'))
    if not abstract or not day:raise ValueError('No dated original PubMed abstract available')
    text=f'Original PubMed abstract excerpt, not the full paper.\nTitle: {title}\nPublication date: {day}\nSource: {url}\n\n{abstract}'
    return dict(raw=text.encode(),published_at=day,date_basis=basis,scope='excerpt',retrieval_method='pubmed_original_xml',original_xml=raw)
