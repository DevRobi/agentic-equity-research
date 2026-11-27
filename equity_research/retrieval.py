"""Incremental company-scoped FTS + local multilingual dense retrieval."""
import json,re,sqlite3,subprocess,tempfile,os
from pathlib import Path
from datetime import date
import numpy as np
from . import app,investment_memo as memo
MODEL='intfloat/multilingual-e5-small'

def initialize(db):
 memo.initialize(db)
 db.executescript('''
 CREATE TABLE IF NOT EXISTS rag_passages(id TEXT PRIMARY KEY,ticker TEXT,chunk_id TEXT,document_id TEXT,published_at TEXT,metadata TEXT,text TEXT,vector BLOB,embedding_model TEXT);
 CREATE INDEX IF NOT EXISTS rag_company ON rag_passages(ticker);
 CREATE VIRTUAL TABLE IF NOT EXISTS rag_fts USING fts5(id UNINDEXED,ticker UNINDEXED,text,tokenize='unicode61');
 CREATE TABLE IF NOT EXISTS rag_index_runs(ticker TEXT PRIMARY KEY,status TEXT,message TEXT,updated_at TEXT);
 CREATE TABLE IF NOT EXISTS rag_query_vectors(key TEXT PRIMARY KEY,vector BLOB);
 ''')

def embed(texts,root):
 if not texts:return np.empty((0,384),dtype='float32')
 project=Path(__file__).resolve().parents[1]
 with tempfile.TemporaryDirectory(prefix='sid-embed-') as tmp:
  source=Path(tmp)/'texts.json';output=Path(tmp)/'vectors.npy'
  source.write_text(json.dumps(texts))
  caches=[Path(os.environ['EQUITY_RESEARCH_EMBEDDING_CACHE'])] if os.environ.get('EQUITY_RESEARCH_EMBEDDING_CACHE') else []
  caches += [Path(root)/'embedding-models',Path.home()/'Library/Application Support/EquityResearch/embedding-models']
  cache=next((p for p in caches if list(p.glob('models--intfloat--multilingual-e5-small/snapshots/*/model.safetensors'))),caches[0])
  completed=subprocess.run([str(project/'.venv-docling/bin/python'),str(project/'scripts/embed_local.py'),str(source),str(output),'--cache',str(cache)],capture_output=True,text=True,timeout=600)
  if completed.returncode:raise RuntimeError('Local embedding failed: '+completed.stderr[-1200:])
  return np.load(output,allow_pickle=False)

def split(row):
 text=row['content'];start=0
 while start<len(text):
  end=min(len(text),start+1200)
  if end<len(text):
   boundary=text.rfind('\n',start+650,end)
   if boundary>start:end=boundary+1
  part=text[start:end]
  if len(part.strip())>=8:yield start,end,part
  if end==len(text):break
  start=max(start+1,end-120)

def index(db,root,ticker,embedder=embed,as_of=None):
 initialize(db);ticker=memo.improvement.ticker(ticker)
 rows=memo.source_sections(db,ticker)
 if as_of:rows=[row for row in rows if row['published_at'] and row['published_at']<=as_of]
 wanted=set();added=0
 with db:
  for row in rows:
   meta={k:row[k] for k in ('title','published_at','doc_type','relation','scope','url','locator')}
   for start,end,text in split(row):
    pid=app.digest(f'{ticker}:{row["id"]}:{start}:{end}:{text}'.encode());wanted.add(pid)
    if db.execute('SELECT 1 FROM rag_passages WHERE id=?',(pid,)).fetchone():continue
    db.execute('INSERT INTO rag_passages VALUES(?,?,?,?,?,?,?,?,?)',(pid,ticker,row['id'],row['document_id'],row['published_at'],json.dumps(dict(meta,start=start,end=end)),text,None,None))
    db.execute('INSERT INTO rag_fts VALUES(?,?,?)',(pid,ticker,row['title']+'\n'+text));added+=1
  for row in db.execute('SELECT id FROM rag_passages WHERE ticker=?',(ticker,)).fetchall():
   if row['id'] not in wanted:
    db.execute('DELETE FROM rag_fts WHERE id=?',(row['id'],));db.execute('DELETE FROM rag_passages WHERE id=?',(row['id'],))
 pending=db.execute('SELECT id,text,metadata FROM rag_passages WHERE ticker=? AND (vector IS NULL OR embedding_model!=?)',(ticker,MODEL)).fetchall()
 try:
  for start in range(0,len(pending),256):
   batch=pending[start:start+256]
   with db:db.execute('INSERT OR REPLACE INTO rag_index_runs VALUES(?,?,?,?)',(ticker,'embedding',f'Embedding {start}/{len(pending)} new passages locally',app.now()))
   vectors=embedder(['passage: '+json.loads(r['metadata'])['title']+'\n'+r['text'] for r in batch],root)
   if len(vectors)!=len(batch):raise ValueError('Embedding count mismatch')
   with db:
    for row,vector in zip(batch,vectors):db.execute('UPDATE rag_passages SET vector=?,embedding_model=? WHERE id=?',(np.asarray(vector,dtype='float32').tobytes(),MODEL,row['id']))
  status='ready';message=f'{len(wanted)} indexed passages; {added} added. Hybrid retrieval ready.'
 except Exception as exc:
  status='lexical_only';message=f'Keyword index usable; semantic indexing incomplete: {exc}'
 with db:db.execute('INSERT OR REPLACE INTO rag_index_runs VALUES(?,?,?,?)',(ticker,status,message,app.now()))
 return dict(status=status,passages=len(wanted),added=added,message=message)

def query_vector(db,root,query,embedder):
 key=app.digest((MODEL+query).encode());row=db.execute('SELECT vector FROM rag_query_vectors WHERE key=?',(key,)).fetchone()
 if row:return np.frombuffer(row['vector'],dtype='float32')
 vector=np.asarray(embedder(['query: '+query],root)[0],dtype='float32')
 with db:db.execute('INSERT OR REPLACE INTO rag_query_vectors VALUES(?,?)',(key,vector.tobytes()))
 return vector

def prewarm_queries(db,root,queries,embedder=embed):
 pending=[q for q in dict.fromkeys(queries) if not db.execute('SELECT 1 FROM rag_query_vectors WHERE key=?',(app.digest((MODEL+q).encode()),)).fetchone()]
 if not pending:return
 vectors=embedder(['query: '+q for q in pending],root)
 if len(vectors)!=len(pending):raise ValueError('Query embedding count mismatch')
 with db:
  for q,vector in zip(pending,vectors):db.execute('INSERT OR REPLACE INTO rag_query_vectors VALUES(?,?)',(app.digest((MODEL+q).encode()),np.asarray(vector,dtype='float32').tobytes()))

def search(db,root,ticker,query,limit=8,as_of=None,embedder=embed,include_related=False,require_dated=False,primary_only=False,document_ids=None):
 initialize(db);as_of=as_of or date.today().isoformat()
 # Recheck retirement and permissions at retrieval time, even if index is stale.
 rows=[dict(r) for r in db.execute('''SELECT p.* FROM rag_passages p JOIN disclosures d ON d.id=p.document_id
 WHERE p.ticker=? AND d.llm_allowed=1 AND (d.published_at IS NULL OR d.published_at<=?)
 AND p.chunk_id NOT IN (SELECT chunk_id FROM retired_disclosure_chunks) AND (? OR d.relation='company')''',(ticker,as_of,int(include_related)))
 if (not require_dated or r['published_at']) and memo.disclosures.permitted(db,memo.disclosures.get_chunk(db,r['chunk_id']))]
 if primary_only:
  from .research_evidence import eligible
  rows=[r for r in rows if eligible(json.loads(r['metadata'])['title'],json.loads(r['metadata'])['url'])]
 if document_ids is not None:rows=[r for r in rows if r['document_id'] in document_ids]
 lookup={r['id']:r for r in rows};ranks={};terms=re.findall(r'[^\W_]+',query,re.UNICODE)[:40]
 if terms:
  expression=' OR '.join('"'+x.replace('"','""')+'"' for x in terms)
  hits=db.execute('SELECT id FROM rag_fts WHERE rag_fts MATCH ? AND ticker=? ORDER BY bm25(rag_fts) LIMIT 120',(expression,ticker)).fetchall()
  for rank,row in enumerate(hits):
   if row['id'] in lookup:ranks[row['id']]=1/(60+rank)
 semantic=False
 dense=[r for r in rows if r['vector'] is not None and r['embedding_model']==MODEL]
 if dense:
  vector=query_vector(db,root,query,embedder)
  matrix=np.stack([np.frombuffer(r['vector'],dtype='float32') for r in dense]);scores=matrix@vector
  for rank,i in enumerate(np.argsort(-scores)[:120]):ranks[dense[i]['id']]=ranks.get(dense[i]['id'],0)+1/(60+rank)
  semantic=True
 # Deterministic reranking: reciprocal rank fusion plus document diversity.
 selected=[];seen=set();per_doc={}
 for pid in sorted(ranks,key=ranks.get,reverse=True):
  row=lookup[pid];fingerprint=app.digest(row['text'].encode())
  if fingerprint in seen or per_doc.get(row['document_id'],0)>=3:continue
  seen.add(fingerprint);per_doc[row['document_id']]=per_doc.get(row['document_id'],0)+1
  metadata=json.loads(row['metadata'])
  # Expand around the hit inside the original section, retaining exact source text.
  original=memo.disclosures.get_chunk(db,row['chunk_id'])['content']
  start=max(0,metadata['start']-250);end=min(len(original),metadata['end']+250)
  excerpt=original[start:end]
  selected.append(dict(id=pid,chunk_id=row['chunk_id'],document_id=row['document_id'],text=excerpt,metadata=dict(metadata,context_start=start,context_end=end),score=ranks[pid],retrieval=('hybrid' if len(dense)==len(rows) else 'hybrid_partial') if semantic else 'keyword'))
  if len(selected)>=limit:break
 return selected

def evidence(hits):
 # Fetch exact original chunk passages, not model summaries, into the research prompt.
 return [dict(claims=[dict(statement='Source excerpt; interpretation requires research. '+json.dumps(hit['metadata']),citations=[dict(chunk_id=hit['chunk_id'],quote=hit['text'])])],gaps=[]) for hit in hits]
