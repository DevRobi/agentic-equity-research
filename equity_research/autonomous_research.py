"""Ticker/date-only research: discover, read, assume, calculate and publish."""
import argparse
from datetime import date,datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import time
from urllib.parse import urlencode,urlparse
import xml.etree.ElementTree as ET

from . import app,agentic_profile as profile,autonomous_valuation,clinical_discovery
from . import autonomous_profile
from . import disclosures,document_research as research,historical_test,improvement
from .credentials import anthropic_key  # noqa: F401  (kept for callers that pass an API key)

REPO=Path(__file__).resolve().parents[1]
HISTORY=REPO/'outputs'/'historical-tests'
JOBS=REPO/'outputs'/'autonomous-research'
DENIED=('substack.com','seekingalpha.com','reddit.com','valueinvestorsclub.com')


def contact():
    import os
    value=os.environ.get('SEC_USER_AGENT','')
    path=Path(os.environ.get('EQUITY_RESEARCH_DATA_DIR',str(Path.home()/'Library/Application Support/EquityResearch')))/'research.sqlite3'
    if '@' not in value and path.exists():
        try:
            with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
                row=db.execute("SELECT value FROM improvement_settings WHERE key='sec_contact'").fetchone()
                value=row[0] if row else value
        except sqlite3.Error:pass
    return 'EquityResearch autonomous research '+value


def eligible_url(url):
    parsed=urlparse(url)
    host=parsed.hostname or ''
    return parsed.scheme=='https' and host and not any(host==domain or host.endswith('.'+domain) for domain in DENIED)


def publication_key(manifest):
    """Retrieval timestamps do not invalidate an otherwise identical publication."""
    from copy import deepcopy
    value=deepcopy(manifest);value.pop('generated_at',None)
    value.get('market',{}).pop('retrieved_at',None)
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


class Run:
    def __init__(self,ticker,as_of,root):
        self.ticker=improvement.ticker(ticker);self.as_of=date.fromisoformat(as_of).isoformat()
        if self.as_of>=date.today().isoformat():raise ValueError('Historical cutoff must precede today')
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.run_id=self.root.name
        self.sources=HISTORY/'packets'/self.run_id;self.sources.mkdir(parents=True,exist_ok=True)
        self.db=app.connect(self.root);research.initialize(self.db)
        self.journal=self.root/'events.jsonl'
        saved=self.root/'discovered_sources.json'
        self.docs=json.loads(saved.read_text()) if saved.exists() else []
        for doc in self.docs:
            raw=(HISTORY/'packets'/doc['file']).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=doc['sha256'] or doc['published_at']>self.as_of:
                raise ValueError('Resumed source cache failed date/hash verification')
        self.failures=[];self.agent=contact()
        self.jid=research.enqueue_historical(self.db,self.ticker,self.as_of,
            {'research_profile':profile.NAME},self.run_id)

    def event(self,stage,message,**fields):
        state=dict(ticker=self.ticker,as_of=self.as_of,research_profile=profile.NAME,
                   stage=stage,message=message,updated_at=app.now(),run_root=str(self.root),**fields)
        temporary=self.root/'status.tmp';temporary.write_text(json.dumps(state,indent=2));temporary.replace(self.root/'status.json')
        with self.journal.open('a') as stream:stream.write(json.dumps(state)+'\n')
        print(stage+': '+message,flush=True)

    def get(self,url):
        if not eligible_url(url):raise ValueError('Excluded non-primary source URL')
        time.sleep(.12)
        return app.fetch(url,self.agent)

    def freeze(self,raw,title,url,published,kind='other',relation='industry',scope='full_text',date_basis=''):
        if not published or published>self.as_of:raise ValueError('Source date missing or after cutoff')
        date.fromisoformat(published)
        if any(doc['url']==url for doc in self.docs):return
        if len(raw)<100:raise ValueError('Empty/insubstantial source')
        digest=hashlib.sha256(raw).hexdigest();suffix='.pdf' if raw.startswith(b'%PDF') else '.txt'
        path=self.sources/(digest+suffix);path.write_bytes(raw)
        saved=disclosures.ingest(self.db,self.root,issuer_id=improvement.issuer(self.ticker),
            title=title,url=url,published_at=published,raw=raw,doc_type=kind,relation=relation,
            allow_ai=True,scope=scope)
        if saved['status']=='extraction_failed':raise ValueError('Source text extraction failed')
        self.docs.append(dict(file=self.sources.name+'/'+path.name,title=title,url=url,
            published_at=published,doc_type=kind,relation=relation,scope=scope,sha256=digest,
            date_basis=date_basis or 'Verified dated source metadata'))
        (self.root/'discovered_sources.json').write_text(json.dumps(self.docs,indent=2))

    def sec(self):
        directory=json.loads(self.get('https://www.sec.gov/files/company_tickers.json'))
        match=next((item for item in directory.values() if item['ticker'].upper()==self.ticker.replace('.','-')),None)
        if not match:return
        cik=int(match['cik_str'])
        metadata=json.loads(self.get(f'https://data.sec.gov/submissions/CIK{cik:010d}.json'))
        recent=metadata['filings']['recent']
        # Older cutoffs may require a bounded SEC metadata archive lookup.
        for archive in metadata['filings'].get('files',[])[:3]:
            if min(recent.get('filingDate') or ['9999'])<=self.as_of:break
            if archive.get('filingFrom','9999')<=self.as_of:
                extra=json.loads(self.get('https://data.sec.gov/submissions/'+archive['name']))
                for key,value in extra.items():recent.setdefault(key,[]).extend(value)
        counts={'annual':0,'interim':0,'announcement':0};limits={'annual':1,'interim':1,'announcement':3}
        selected=[]
        for i,form in enumerate(recent.get('form',[])):
            day=recent['filingDate'][i]
            kind='annual' if form in ('10-K','20-F','40-F') else 'interim' if form=='10-Q' else 'announcement' if form in ('8-K','6-K') else None
            if kind and day<=self.as_of:selected.append((day,kind,i))
        for day,kind,i in sorted(selected,reverse=True):
            if counts[kind]>=limits[kind]:continue
            counts[kind]+=1
            acc=recent['accessionNumber'][i];filename=recent['primaryDocument'][i]
            if not re.fullmatch(r'[\w.-]+',filename):continue
            base=f'https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace("-","")}/'
            try:
                self.freeze(self.get(base+filename),f"{self.ticker} {recent['form'][i]} filed {day}",base+filename,day,kind,'company')
                if kind=='announcement':
                    index=json.loads(self.get(base+'index.json'))
                    attachments=[item['name'] for item in index['directory']['item']
                        if re.match(r'(?:ex[_\d-]|exhibit)',item['name'],re.I) and re.search(r'\.html?$',item['name'],re.I)]
                    for name in attachments[:2]:
                        self.freeze(self.get(base+name),f'{self.ticker} filing exhibit {name} ({day})',base+name,day,'results','company')
            except Exception as exc:self.failures.append(dict(stage='sec',url=base,error=str(exc)[:300]))

    def read(self):
        docs=research.documents(self.db,self.ticker,self.as_of)
        prompt=profile.prompts()['read']
        path=research.database_path(self.db)
        if not path or len(docs)<2:
            for index,doc in enumerate(docs,1):
                self.event('reading',f'Reading public source {index}/{len(docs)}: '+doc['title'])
                research.read_document(self.db,self.root,self.ticker,doc,self.jid,as_of=self.as_of,read_prompt=prompt)
                research.save_note_file(self.db,self.root,self.ticker,self.as_of)
            return
        # Documents are independent: read several at once. llm.complete caps the
        # number of model calls in flight, and each worker uses its own connection.
        import sqlite3
        from concurrent.futures import ThreadPoolExecutor, as_completed
        def worker(doc):
            conn=sqlite3.connect(path,timeout=60);conn.row_factory=sqlite3.Row
            try:return research.read_document(conn,self.root,self.ticker,doc,self.jid,as_of=self.as_of,read_prompt=prompt)
            finally:conn.close()
        self.event('reading',f'Reading {len(docs)} public sources in parallel')
        done=0;errors=[]
        with ThreadPoolExecutor(max_workers=min(len(docs),3)) as pool:
            futures={pool.submit(worker,doc):doc for doc in docs}
            for future in as_completed(futures):
                doc=futures[future];done+=1
                try:future.result()
                except Exception as exc:errors.append((doc,exc))
                self.event('reading',f'Read {done}/{len(docs)} public sources (latest: {doc["title"][:80]})')
                research.save_note_file(self.db,self.root,self.ticker,self.as_of)
        if errors:
            raise errors[0][1]

    def pubmed(self,queries):
        for query in queries[:2]:
            term=f'({query}) AND ("2018/01/01"[Date - Publication] : "{self.as_of}"[Date - Publication])'
            search=clinical_discovery.EUTILS+'esearch.fcgi?'+urlencode(dict(db='pubmed',retmode='json',retmax=3,sort='relevance',term=term))
            try:
                ids=json.loads(self.get(search)).get('esearchresult',{}).get('idlist',[])
                if not ids:
                    prompt='''Return JSON {query:string}. This automatically generated PubMed query returned zero results. Rewrite it as a SHORT, broad, valid PubMed Boolean query for the main disease/procedure. Remove company/drug names for epidemiology; use quoted disease phrases and OR synonyms rather than requiring every concept simultaneously. Do not select individual articles, figures or investment conclusions.'''
                    repaired=research.call_json(self.db,self.ticker,prompt,json.dumps(dict(query=query,as_of=self.as_of)),2000,as_of=self.as_of)
                    relaxed=repaired['query']
                    term=f'({relaxed}) AND ("2018/01/01"[Date - Publication] : "{self.as_of}"[Date - Publication])'
                    search=clinical_discovery.EUTILS+'esearch.fcgi?'+urlencode(dict(db='pubmed',retmode='json',retmax=3,sort='relevance',term=term))
                    ids=json.loads(self.get(search)).get('esearchresult',{}).get('idlist',[])
                    with (self.root/'query_repairs.jsonl').open('a') as stream:stream.write(json.dumps(dict(original=query,repaired=relaxed,ids=ids))+'\n')
                if not ids:continue
                raw=self.get(clinical_discovery.EUTILS+'efetch.fcgi?'+urlencode(dict(db='pubmed',retmode='xml',id=','.join(ids))))
                (self.sources/('pubmed-'+hashlib.sha256(raw).hexdigest()+'.xml')).write_bytes(raw)
                for article in ET.fromstring(raw).findall('.//PubmedArticle'):
                    pmid=clinical_discovery._text(article.find('.//MedlineCitation/PMID'))
                    day=clinical_discovery._published(article)
                    title=clinical_discovery._text(article.find('.//Article/ArticleTitle'))
                    abstract='\n'.join(clinical_discovery._text(node) for node in article.findall('.//Article/Abstract/AbstractText'))
                    if not pmid or not day or day>self.as_of or not abstract:continue
                    url='https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/'
                    text=f'Original PubMed abstract excerpt.\nTitle: {title}\nPublished: {day}\nSource: {url}\n\n{abstract}'
                    self.freeze(text.encode(),title+' [original abstract]',url,day,scope='excerpt',date_basis='PubMed publication metadata; original XML archived')
            except Exception as exc:self.failures.append(dict(stage='pubmed',query=query,error=str(exc)[:300]))

    def web_search(self):
        from .web_research import Search
        if not hasattr(self,'_web'):
            def ingest(raw,source):
                self.freeze(raw,source['title'],source['url'],source['published_at'],
                    date_basis=source['date_basis'],relation=source.get('relation','industry'),scope=source.get('scope','full_text'))
            self._web=Search(self.root,self.ticker,self.as_of,ingest,historical=True,
                fetcher=lambda url,agent:self.get(url),known_urls=[doc['url'] for doc in self.docs],
                progress=lambda message:self.event('discovery',message))
        return self._web

    def search(self,queries,context):
        return self.web_search().run(queries,context)

    def execute(self):
        notes=research.notes_packet(self.db,self.ticker,self.as_of)
        ready=bool(self.docs and (self.root/'source_plan.json').exists() and len(notes)==len(self.docs))
        if ready:
            self.event('reading','Resuming the program’s own verified source checkpoint',job_status='running')
        else:
            self.event('discovery','Resolving issuer and discovering dated public filings',job_status='running')
            try:self.sec()
            except Exception as exc:self.failures.append(dict(stage='sec_identity',error=str(exc)[:300]))
            if not self.docs:self.search([f'{self.ticker} annual interim filings investor relations before {self.as_of}'],'Issuer identity and primary financial disclosures')
            if not self.docs:raise ValueError('No dated readable company evidence discovered; automatic retrieval must be retried')
            self.read()
            notes=research.notes_packet(self.db,self.ticker,self.as_of)
            packet=dict(ticker=self.ticker,as_of=self.as_of,historical_test=True,notes=notes)
            self.event('discovery','Generating and executing follow-up source searches')
            plan=research.cached_output(self.db,self.ticker,'autonomous_source_plan',packet,
                autonomous_profile.PLAN,lambda result:result if isinstance(result,dict) and isinstance(result.get('web_queries'),list) else (_ for _ in ()).throw(ValueError('Source plan needs query arrays')),4500)
            (self.root/'source_plan.json').write_text(json.dumps(plan,indent=2))
            if plan.get('biomedical'):self.pubmed(plan.get('pubmed_queries',[]))
            self.read()
            notes=research.notes_packet(self.db,self.ticker,self.as_of)
        from .web_research import enrich,coverage
        enrich(self.db,self.root,self.ticker,self.as_of,self.web_search(),self.read)
        notes=research.notes_packet(self.db,self.ticker,self.as_of)
        from . import research_memory
        diligence,evidence_notes=research_memory.prepare(self.db,self.root,self.ticker,self.as_of,notes,
            historical=True,progress=lambda message:self.event('diligence',message))
        market=autonomous_valuation.build(self.db,self.root,self.ticker,self.as_of,research_memory.prompt_notes(notes)+evidence_notes,
            progress=lambda message:self.event('valuation',message),source_warnings=self.failures+[coverage(self.root)],
            research_profile=profile.NAME,diligence=diligence,finalize=False)
        additions=enrich(self.db,self.root,self.ticker,self.as_of,self.web_search(),self.read,
            phase='valuation',market=market,rounds=1)
        if additions:
            notes=research.notes_packet(self.db,self.ticker,self.as_of)
            diligence,evidence_notes=research_memory.prepare(self.db,self.root,self.ticker,self.as_of,notes,
                historical=True,progress=lambda message:self.event('diligence',message))
        market=autonomous_valuation.build(self.db,self.root,self.ticker,self.as_of,research_memory.prompt_notes(notes)+evidence_notes,
            progress=lambda message:self.event('valuation',message),source_warnings=self.failures+[coverage(self.root)],
            research_profile=profile.NAME,diligence=diligence,finalize=True)
        manifest=dict(ticker=self.ticker,as_of=self.as_of,research_profile=profile.NAME,
            run_id=self.run_id,generated_at=app.now(),independence_basis='Ticker/date-only automated source discovery, reading, hybrid retrieval, assumption generation and analyst challenges. Historical teaching summaries supply method only; no user-authored company pitches, target outcomes, curated issuer-source lists or analyst-supplied forecasts enter requests. The program may resume its own verified checkpoint.',
            documents=self.docs,market=market)
        version=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()[:10]
        path=HISTORY/'packets'/(self.run_id+'_'+version+'.json');path.write_text(json.dumps(manifest,indent=2))
        _,_,_,audit=historical_test.prepare(path)
        # Reuse this program's identical packet/publication after a memo failure.
        # Keep separate publications when sources, forecasts or prompts change.
        for previous in sorted((HISTORY/'packets').glob(self.run_id+'_*.json'),key=lambda p:p.stat().st_mtime,reverse=True):
            if previous==path:continue
            prior=json.loads(previous.read_text())
            if publication_key(prior)!=publication_key(manifest):continue
            _,_,_,old_audit=historical_test.prepare(previous)
            old_root=historical_test.saved_run_root(HISTORY,old_audit)
            saved_audit=old_root/'audit.json'
            if saved_audit.exists() and json.loads(saved_audit.read_text()).get('prompt_sha256')==audit['prompt_sha256']:
                path.unlink();path=previous;audit=old_audit;break
        destination=HISTORY/'runs'/(self.ticker.replace('.','_')+'_'+self.as_of+'_'+audit['manifest_sha256'][:10])
        destination.mkdir(parents=True,exist_ok=True)
        self.db.commit()
        if not (destination/'research.sqlite3').exists():
            with sqlite3.connect(destination/'research.sqlite3') as target:self.db.backup(target)
        shutil.copytree(self.root/'originals',destination/'originals',dirs_exist_ok=True)
        shutil.copytree(self.root/'research_notes',destination/'research_notes',dirs_exist_ok=True)
        for filename in ('source_plan.json','autonomous_assumptions.json','autonomous_assumption_request.json','events.jsonl'):
            shutil.copy2(self.root/filename,destination/filename)
        shutil.copytree(self.web_search().root,destination/'web_research',dirs_exist_ok=True)
        (destination/'source_failures.json').write_text(json.dumps(self.failures,indent=2))
        self.event('memo','Writing and reviewing the autonomously modeled memo')
        result=historical_test.run(path,HISTORY/'runs')
        if result.get('job_status')!='complete':raise ValueError(result.get('job_message','Memo not complete'))
        self.event('complete','Autonomous research and numerical scenarios complete',job_status='complete',
            manifest=str(path),thesis_file=result['thesis_file'],run_dir=result['run_dir'],
            cases=[dict(case=case['case'],value_per_share=case['value_per_share']) for case in market['dcf']],
            source_count=len(self.docs),source_failures=self.failures)
        return result


def main():
    parser=argparse.ArgumentParser(description='Autonomous ticker/date-only research')
    parser.add_argument('ticker');parser.add_argument('--as-of',required=True)
    parser.add_argument('--run-root')
    args=parser.parse_args()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    root=Path(args.run_root) if args.run_root else JOBS/(improvement.ticker(args.ticker).replace('.','_')+'_'+args.as_of+'_autonomous_'+stamp)
    run=Run(args.ticker,args.as_of,root)
    try:run.execute()
    except Exception as exc:
        run.event('retry_needed',str(exc)[:700],job_status='retry_needed',source_failures=run.failures,provider_error=getattr(exc,'details',None))
        raise
    finally:run.db.close()


if __name__=='__main__':main()
