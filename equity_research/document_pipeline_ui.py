"""Local parsing and explicit review of visual evidence."""
import json
from pathlib import Path
import streamlit as st
from . import document_pipeline as pipeline,app

def render(db,root,tickers):
 with st.expander('Document processing — saved files, tables and visual review'):
  st.write('Saved PDFs and PowerPoints are parsed locally with Docling before research. Original files, structured JSON, Markdown and page locations are retained. SEC HTML and other text keep their native extraction.')
  st.caption('Reprocessing does not download reports again or call Claude. Changed extractions create new reading jobs; previous evidence and reports remain archived.')
  if not pipeline.available():st.warning('Docling worker is not installed. Install requirements-parsing.txt in .venv-docling.')
  if st.button('Reprocess saved documents',disabled=not tickers or not pipeline.available()):
   status=st.empty();results=[]
   for ticker in tickers:results.extend(pipeline.prepare_company(db,root,ticker,status.info))
   status.empty();st.dataframe(results,hide_index=True)
  rows=pipeline.health(db,tickers)
  if rows:st.dataframe(rows,hide_index=True)
  candidates=[r for r in rows if r['status']=='ready']
  if not candidates:return
  selected=st.selectbox('Parsed document',candidates,format_func=lambda r:r['ticker']+' · '+r['title'])
  payload=json.loads(db.execute('SELECT payload FROM document_extractions WHERE document_id=?',(selected['document_id'],)).fetchone()[0])
  cache=Path(payload['cache'])
  for filename,label in [('document.md','Download extracted Markdown'),('document.json','Download structured JSON')]:
   if (cache/filename).exists():st.download_button(label,(cache/filename).read_bytes(),file_name=filename,key='parsed_'+filename)
  pages=payload.get('visual_pages',[])
  if pages:
   page=st.selectbox('Page needing visual review',pages,format_func=lambda p:'Page '+str(p['page']))
   st.caption(page['reason'])
   if page.get('file') and (cache/page['file']).exists():st.image(str(cache/page['file']))
   else:st.warning('Page image unavailable; inspect the original document.')
   previous=db.execute('SELECT status,notes FROM visual_reviews WHERE document_id=? AND page=?',(selected['document_id'],page['page'])).fetchone()
   if previous and previous['status']=='model_reviewed':st.json(json.loads(previous['notes']))
   notes=st.text_area('Verified observations / unresolved issues',value=previous['notes'] if previous and previous['status']=='reviewed' else '',key='visual_notes_'+selected['document_id']+'_'+str(page['page']))
   if st.button('Mark page reviewed',disabled=not notes.strip()):
    with db:db.execute('INSERT OR REPLACE INTO visual_reviews VALUES(?,?,?,?,?)',(selected['document_id'],page['page'],'reviewed',notes,app.now()))
    from . import disclosures
    doc=db.execute('SELECT * FROM disclosures WHERE id=?',(selected['document_id'],)).fetchone()
    evidence=disclosures.ingest(db,root,issuer_id=doc['issuer_id'],title=doc['title']+' · human visual review page '+str(page['page']),url=doc['url']+'#visual-review-page-'+str(page['page']),published_at=doc['published_at'],raw=('Human-reviewed visual observations; analyst interpretation, verify material numbers against original.\n'+notes).encode(),allow_ai=bool(doc['llm_allowed']),scope='excerpt',relation=doc['relation'])
    from .research_sources import initialize
    initialize(db)
    provenance=dict(kind='visual_review',perspective='human interpretation',original_document_id=doc['id'],page=page['page'],scope='excerpt')
    with db:db.execute('INSERT OR REPLACE INTO disclosure_provenance VALUES(?,?)',(evidence['document_id'],json.dumps(provenance)))
    st.success('Review recorded and added as attributed human observations for research. These are not primary-source quotations.')
   if st.button('Analyze this page with vision',disabled=not pipeline.vision_configured() or not page.get('file')):
    with st.spinner('Analyzing page image…'):
     try:
      result=pipeline.analyze_visual(db,root,selected['document_id'],page['page']);st.json(result)
     except Exception as exc:st.error(str(exc))
   st.caption('Optional vision fallback uses EQUITY_RESEARCH_VISION_ENABLED=1 and the configured Claude provider. It makes a model request only when clicked. Model interpretations remain unverified until reviewed; Claude text research is configured separately.')
