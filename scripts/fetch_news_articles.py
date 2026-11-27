"""Fetch readable publisher articles from saved news leads, without paid AI."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,improvement,news_articles
p=argparse.ArgumentParser();p.add_argument('--tickers',nargs='+',required=True);p.add_argument('--limit',type=int,default=8);p.add_argument('--contains',help='Optional headline substring');p.add_argument('--root',type=Path,default=Path.home()/'Library/Application Support/EquityResearch');a=p.parse_args()
db=app.connect(a.root);improvement.initialize(db)
for ticker in a.tickers:
 ids=None
 if a.contains:ids={r[0] for r in db.execute('SELECT id FROM disclosures WHERE issuer_id=? AND title LIKE ?',('IMPROVE:'+ticker,'%'+a.contains+'%'))}
 print(json.dumps(dict(ticker=ticker,results=news_articles.collect(db,a.root,ticker,a.limit,lead_ids=ids,progress=lambda m:print(m,flush=True)))),flush=True)
db.close()
