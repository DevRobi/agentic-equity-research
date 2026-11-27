"""Register/collect free context only for explicitly selected tickers; no model calls."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,improvement,free_news,retrieval
p=argparse.ArgumentParser();p.add_argument('--tickers',nargs='+',required=True);p.add_argument('--register-only',action='store_true');p.add_argument('--root',type=Path,default=Path.home()/'Library/Application Support/EquityResearch');args=p.parse_args()
db=app.connect(args.root);improvement.initialize(db)
cache={}
def fetch(url,agent):
 if url not in cache:
  try:cache[url]=app.fetch(url,agent)
  except Exception as exc:cache[url]=exc
 if isinstance(cache[url],Exception):raise cache[url]
 return cache[url]
for ticker in args.tickers:
 ids=free_news.register(db,ticker)
 print(ticker,'registered',len(ids),flush=True)
 if args.register_only:continue
 results=free_news.collect_free(db,args.root,ticker,fetcher=fetch,progress=lambda message:print(message,flush=True))
 print(json.dumps(dict(ticker=ticker,documents=sum(bool(x.get('document_id')) for x in results),failures=[x for x in results if x.get('status')=='failed'])),flush=True)
db.close()
