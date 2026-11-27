"""Find original biomedical studies for live research before thesis synthesis.

PubMed abstracts are dated, publisher-attributed excerpts. Search results alone
never enter the note packet. Historical replays deliberately skip this collector
and use their frozen manifest instead.
"""
from datetime import date
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import app, disclosures, improvement
from . import llm

EUTILS = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'


def _text(node):
    return ' '.join(''.join(node.itertext()).split()) if node is not None else ''


def _published(article):
    for path in ('.//Article/ArticleDate', './/Journal/JournalIssue/PubDate',
                 './/PubMedPubDate[@PubStatus="pubmed"]'):
        node = article.find(path)
        if node is None:
            continue
        year = _text(node.find('Year'))
        month = _text(node.find('Month'))
        day = _text(node.find('Day'))
        if not year.isdigit():
            continue
        if not month.isdigit():
            month = {'Jan':'01','Feb':'02','Mar':'03','Apr':'04','May':'05','Jun':'06',
                     'Jul':'07','Aug':'08','Sep':'09','Oct':'10','Nov':'11','Dec':'12'}.get(month[:3], '01')
        try:
            return date(int(year), int(month), int(day) if day.isdigit() else 1).isoformat()
        except ValueError:
            continue
    return None


def collect(db, root, ticker, queries, *, fetcher=app.fetch, cutoff=None, limit=6):
    """Fetch and save dated PubMed abstracts for an LLM-generated study query."""
    end = date.fromisoformat(cutoff) if cutoff else date.today()
    if cutoff:
        raise ValueError('Historical clinical sources must come from the frozen manifest')
    output = []
    seen = set()
    agent = 'EquityResearch biomedical source discovery'
    for query in queries[:2]:
        if not isinstance(query, str) or not 8 <= len(query) <= 220:
            continue
        term = f'({query}) AND ("2018/01/01"[Date - Publication] : "{end.isoformat()}"[Date - Publication])'
        url = EUTILS + 'esearch.fcgi?' + urlencode({'db':'pubmed','retmode':'json','retmax':limit,
                                                    'sort':'relevance','term':term})
        hits = json.loads(fetcher(url, agent)).get('esearchresult', {}).get('idlist', [])
        ids = [pid for pid in hits if isinstance(pid,str) and pid.isdigit() and pid not in seen]
        if not ids:
            continue
        seen.update(ids)
        xml = fetcher(EUTILS + 'efetch.fcgi?' + urlencode({'db':'pubmed','retmode':'xml',
                                                           'id':','.join(ids)}), agent)
        # PubMed's ordinary XML includes an NLM DTD declaration. ElementTree
        # does not fetch that DTD; reject only inline entity definitions.
        if b'<!ENTITY' in xml.upper():
            raise ValueError('PubMed XML with declared entities is not accepted')
        for article in ET.fromstring(xml).findall('.//PubmedArticle'):
            pmid = _text(article.find('.//MedlineCitation/PMID'))
            published = _published(article)
            title = _text(article.find('.//Article/ArticleTitle'))
            abstract = '\n'.join(_text(part) for part in article.findall('.//Article/Abstract/AbstractText'))
            if not pmid.isdigit() or not title or not abstract or not published or published > end.isoformat():
                continue
            types = [_text(p).casefold() for p in article.findall('.//PublicationType')]
            if any('review' in kind or 'editorial' in kind or 'comment' == kind for kind in types):
                continue
            journal = _text(article.find('.//Journal/Title'))
            doi = next((_text(x) for x in article.findall('.//ArticleId')
                        if x.attrib.get('IdType') == 'doi'), '')
            source_url = f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/'
            excerpt = (f'PubMed PMID: {pmid}\nPublication date: {published}\nTitle: {title}\n'
                       f'Journal: {journal}\nDOI: {doi}\nOriginal abstract excerpt; not the full article.\n\n{abstract}\n')
            saved = disclosures.ingest(db, root, issuer_id=improvement.issuer(ticker),
                                       title=title+' [PubMed abstract]', url=source_url,
                                       published_at=published, raw=excerpt.encode(),
                                       doc_type='other', relation='industry', allow_ai=True,
                                       scope='excerpt')
            output.append(dict(url=source_url, published_at=published, title=title,
                               doi=doi, status=saved['status']))
    return output


def collect_market_sources(db, root, ticker, context, drug_name='', *, api_fetcher=None,
                           document_fetcher=app.fetch):
    """Search for price, dosing and procedure originals; read downloaded bodies.

    A search response is only a lead. No model-written number enters the notes.
    Retrieved originals are archived, date-uncertain, and quote-checked later.
    """
    if api_fetcher is None:
        if not llm.available():
            raise ValueError('A research model (Claude Code CLI or Anthropic API key) is required for biomedical market-source search')
        api_fetcher = llm.web_search
    prompt = (f'For {ticker} and its drug {drug_name or "named in the context"}, find at most four original sources for a bottom-up drug valuation. '
              'Prioritize current drug list/WAC price and dose/course length, annual U.S. and international '
              'procedure or disease counts, and regulatory or reimbursement status. Search issuer calls or '
              'filings, drug distributors, medical registries, regulators, and original studies. '
              'Include at least one original source that actually states a numerical drug list price, '
              'wholesale acquisition cost or price per vial if one is public. '
              'Do not use a news summary when its original source is available. '
              'Return ONLY a JSON object {"sources":[{"url":"https://...","title":"...","reason":"..."}]}. '
              'The URLs are discovery leads; no numerical claim from your answer will be used until the '
              'original is downloaded and read. Company context: ' + context[:5000])
    results=[];seen=set()
    for focus in ('broad','price_only'):
        query = prompt if focus=='broad' else (
            f'Find an original public source giving the numerical current WAC/list price per vial or dose '
            f'for {drug_name or "the main marketed drug of " + ticker}. Search distributor price sheets, issuer launch calls '
            f'and official price lists. Return ONLY JSON {{"sources":[{{"url":"https://...",'
            f'"title":"...","reason":"numerical price"}}]}}. Context: {context[:3000]}')
        text, consulted = api_fetcher(query, max_uses=4)
        if not text.strip():
            raise ValueError('Market-source search returned no source selection')
        payload = json.loads(text.strip().removeprefix('```json').removesuffix('```').strip())
        if not isinstance(payload,dict) or not isinstance(payload.get('sources'),list):
            raise ValueError('Market-source search returned invalid source selection')
        for item in payload['sources'][:4]:
            if not isinstance(item,dict):
                continue
            url=item.get('url','')
            if not isinstance(url,str) or not url.startswith('https://') or url in seen:
                continue
            if consulted and url not in consulted:
                results.append(dict(url=url,status='rejected',error='URL not returned by the search tool',price_language_found=False))
                continue
            seen.add(url)
            title=item.get('title') if isinstance(item.get('title'),str) else url
            try:
                raw=document_fetcher(url,'EquityResearch original market-source discovery')
                saved=disclosures.ingest(db,root,issuer_id=improvement.issuer(ticker),
                                         title=title[:180]+' [web-discovered; date unverified]',
                                         url=url,published_at=None,raw=raw,doc_type='other',
                                         relation='industry',allow_ai=True,scope='full_text')
                chunks=db.execute('SELECT content FROM disclosure_chunks WHERE document_id=?',
                                  (saved['document_id'],)).fetchall()
                text=' '.join(row[0] for row in chunks)
                regions=[text[max(0,m.start()-100):m.start()+1200]
                         for m in re.finditer(re.escape(drug_name),text,re.I)] if drug_name else [text]
                has_price=any(re.search(r'\$\s?[\d,]+',region) and
                              re.search(r'\b(?:WAC|wholesale acquisition cost|list price|price per vial|dose|course|vial)\b',region,re.I)
                              for region in regions)
                results.append(dict(url=url,status=saved['status'],title=title[:180],
                                    price_language_found=has_price))
            except Exception as exc:
                results.append(dict(url=url,status='failed',error=str(exc)[:240],
                                    price_language_found=False))
        if any(item.get('price_language_found') for item in results):
            break
    return results
