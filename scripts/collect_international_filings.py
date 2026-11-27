"""Refresh researched international filing routes, without LLM calls."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,improvement,research_sources as src,international_filings as intl
root=Path.home()/'Library/Application Support/EquityResearch'
db=app.connect(root);improvement.initialize(db)
r=db.execute("SELECT value FROM improvement_settings WHERE key='sec_contact'").fetchone();contact=r[0] if r else ''
report=[]
for s in (sys.argv[1:] or intl.PROFILES):
 intl.register(db,s)
 source=next(x for x in src.sources(db,s) if x['kind']=='exchange')
 out=src.collect_source(db,root,source,contact,limit=3)
 summary=dict(ticker=s,documents=sum(bool(x.get('document_id')) for x in out),results=out)
 report.append(summary)
 print(s,'documents',summary['documents'],'failures',sum(x.get('status')=='failed' for x in out),flush=True)
report=[]
for s in intl.PROFILES:
 row=db.execute("SELECT r.result,r.created_at FROM improvement_source_runs r JOIN improvement_sources s ON s.id=r.source_id WHERE s.ticker=? AND json_extract(s.payload,'$.kind')='exchange' ORDER BY r.id DESC LIMIT 1",(s,)).fetchone()
 if row:
  results=json.loads(row[0]);report.append(dict(ticker=s,collected_at=row[1],documents=sum(bool(x.get('document_id')) for x in results),results=results))
(Path(__file__).resolve().parents[1]/'config/international_collection_status.json').write_text(json.dumps(report,indent=2))
db.close()
