"""Reprocess saved originals; no document downloads or LLM calls."""
import sys,time,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,document_pipeline as pipeline
root=Path.home()/'Library/Application Support/EquityResearch';db=app.connect(root)
last=0
def progress(message):
 global last
 if time.monotonic()-last>20:print(message,flush=True);last=time.monotonic()
for ticker in sys.argv[1:] or ['CCLD','ACNT','PESI','VPG','6479.T']:
 results=pipeline.prepare_company(db,root,ticker,progress)
 print(ticker,json.dumps({status:sum(r['status']==status for r in results) for status in set(r['status'] for r in results)}),flush=True)
 for result in results:
  if result.get('error'):print(result['error'],flush=True)
db.close()
