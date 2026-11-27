"""Collect registered evidence without model calls; repeat safely (content hashes deduplicate)."""
import argparse,json,sys,logging
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,improvement,research_sources as src
logging.getLogger('pypdf').setLevel(logging.ERROR)
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path.home()/'Library/Application Support/EquityResearch');p.add_argument('--all-sources',action='store_true');p.add_argument('--tickers',nargs='*');p.add_argument('--skip-collected',action='store_true',help='Bootstrap only: skip any source with a prior run; omit for refreshes.');args=p.parse_args()
db=app.connect(args.root);improvement.initialize(db)
row=db.execute("SELECT value FROM improvement_settings WHERE key='sec_contact'").fetchone();contact=row[0] if row else ''
for company in improvement.universe(db):
 ticker=company['ticker']
 if args.tickers and ticker not in args.tickers:continue
 registered=src.sources(db,ticker)
 if args.all_sources:selected=registered
 else:
  selected=[s for s in registered if s['kind'] in ('news_search','exchange') or (s['kind']=='sec' and s['relation']=='company')]
  selected += [s for s in registered if s['kind']=='rss' and s.get('validation',{}).get('check')=='feed parsed'][:2]
  selected += [s for s in registered if s['kind'] in ('document','transcript') and s.get('validation',{}).get('check')=='retrieved'][:2]
 out=[]
 for source in selected:
  if args.skip_collected and db.execute('SELECT 1 FROM improvement_source_runs WHERE source_id=?',(source['id'],)).fetchone():continue
  out+=src.collect_source(db,args.root,source,contact,limit=3)
 print(ticker,'documents',sum(bool(r.get('document_id')) for r in out),'failed',sum(r.get('status') in ('failed','article_failed') for r in out),flush=True)
db.close()
