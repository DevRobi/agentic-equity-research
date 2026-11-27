"""Export the current saved source registry and retrieval health (no network or AI calls)."""
import json,sys
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from equity_research import app,improvement,research_sources as src
root=Path.home()/'Library/Application Support/EquityResearch';db=app.connect(root);improvement.initialize(db)
companies=improvement.universe(db);all_sources=[s for c in companies for s in src.sources(db,c['ticker'])]
report=['# Improvement source coverage','',f'Exported {app.now()}. {len(companies)} companies; {len(all_sources)} saved source configurations. A source can be registered and still blocked or incomplete.','',
'Counts include separate company contexts for shared publishers. SEC company sources, industry comparator sources, official indexes, linked reports, news-search snippets and valuation snapshots are distinct.','',
'| Company | Sources | Retrieval problems | Evidence documents |','|---|---:|---:|---:|']
for company in companies:
 t=company['ticker'];health=src.health(db,t);n=db.execute('SELECT count(*) FROM disclosures WHERE issuer_id=?',(improvement.issuer(t),)).fetchone()[0]
 bad=sum(r['status'] in ('fetch failed','partial / failed','thin page / coverage gap') for r in health)
 report.append(f'| {t} — {company["name"]} | {len(health)} | {bad} | {n} |')
report+=['','## Limits','', 'Collection is bounded and runs on demand, not a background monitor. Static HTML discovery cannot execute JavaScript. A successful page fetch does not establish that its linked reports were read. Google News entries remain snippets and require original-source/issuer verification. FRED returned a maintenance page during setup. No paid research library, paywall access or audio transcription is connected. Industry comparisons are research leads, not verified commercial relationships.','']
for c in companies:
 report+=['## '+c['ticker'],'']
 for r in src.health(db,c['ticker']):
  report.append(f'- {r["kind"]} / {r["relation"]}: {r["url"] or "Yahoo valuation snapshot"} — **{r["status"]}**'+(f' — {r["error"]}' if r['error'] else ''))
Path(__file__).resolve().parents[1].joinpath('docs','SOURCE_COVERAGE.md').write_text('\n'.join(report))
print('Source kinds:',dict(Counter(s['kind'] for s in all_sources)))
print('Company SEC:',sum(s['kind']=='sec' and s['relation']=='company' for s in all_sources))
print('Industry SEC:',sum(s['kind']=='sec' and s['relation']=='industry' for s in all_sources))
print('Documents:',sum(db.execute('SELECT count(*) FROM disclosures WHERE issuer_id=?',(improvement.issuer(c['ticker']),)).fetchone()[0] for c in companies))
print('Companies with evidence:',sum(bool(db.execute('SELECT 1 FROM disclosures WHERE issuer_id=?',(improvement.issuer(c['ticker']),)).fetchone()) for c in companies))
print('Coverage report written.')
db.close()
