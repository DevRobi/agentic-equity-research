"""Install the user-approved toy universe and researched starter sources. No LLM calls."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,improvement,research_sources

def seed(root):
 db=app.connect(root);improvement.initialize(db)
 rows=json.loads((Path(__file__).resolve().parents[1]/'config/improvement_toy_universe.json').read_text())
 improvement.save_universe(db,rows)
 for row in rows:
  ticker=row['ticker']
  from equity_research.international_filings import register
  register(db,ticker)
  for source in row['sources']:
   note=source.get('notes','')+' Validation: '+source.get('check','not fetched')
   if source.get('error'):note+='; '+source['error']
   research_sources.save(db,ticker,source['kind'],source['url'],notes=note,
       relation=source.get('relation','company'),perspective=source.get('perspective','primary / official'),
       validation={k:source[k] for k in ('check','checked_at','error','items','extracted_characters') if k in source})
   # Upgrade only the exact index URL; retain already-collected evidence and all unrelated sources.
   if source['kind']=='index':
    for old in research_sources.sources(db,ticker):
     if old['kind']=='document' and old['url']==source['url']:
      with db:db.execute('DELETE FROM improvement_sources WHERE id=?',(old['id'],))
  if row.get('sec_cik'):
   research_sources.save(db,ticker,'sec',str(row['sec_cik']),notes='Issuer-specific CIK verified from SEC ticker directory or filing. Covers this issuer even when the ticker directory omits the OTC symbol.',perspective='primary / official')
  research_sources.save(db,ticker,'valuation','',notes='Optional current Yahoo context. Vendor data and coverage unverified; not a filing-derived valuation.',perspective='vendor data')
 context_path=Path(__file__).resolve().parents[1]/'config/improvement_context_sources.json'
 if context_path.exists():
  for source in json.loads(context_path.read_text()):
   research_sources.save(db,source['ticker'],source['kind'],source['url'],relation=source.get('relation','industry'),
      perspective=source.get('perspective','primary / official'),notes=source.get('notes',''),validation=source.get('validation'))
 # Remove only known accidental starter links, never disclosures or user research.
 obsolete=['TEST+File+-+PDF.pdf','Tear+Sheet.pdf','modern-slavery-statement.pdf','calendario_anual_2025.pdf','COMUNICADO-BYMA-INICIO-DE-COTIZACION']
 for row in rows:
  for source in research_sources.sources(db,row['ticker']):
   if any(x in source['url'] for x in obsolete):
    with db:db.execute('DELETE FROM improvement_sources WHERE id=?',(source['id'],))
 print('Candidates saved:',len(rows))
 print('Saved sources for these candidates:',sum(len(research_sources.sources(db,r['ticker'])) for r in rows))
 print('SEC mappings:',sum(bool(r.get('sec_cik')) for r in rows))
 print('RSS feeds:',sum(s['kind']=='rss' for r in rows for s in r['sources']))
 for r in rows:
  if not research_sources.sources(db,r['ticker']):raise AssertionError('No sources: '+r['ticker'])
 db.close()
if __name__=='__main__':
 seed(Path(sys.argv[1]) if len(sys.argv)>1 else Path.home()/'Library/Application Support/EquityResearch')
