"""Isolated local Docling worker. No document content is sent to an LLM."""
import argparse,json
from pathlib import Path
from importlib.metadata import version

def convert(source,destination):
 from docling.document_converter import DocumentConverter,PdfFormatOption
 from docling.datamodel.base_models import InputFormat
 from docling.datamodel.pipeline_options import PdfPipelineOptions
 destination.mkdir(parents=True,exist_ok=True)
 options=PdfPipelineOptions()
 expected_pages=None
 options.do_ocr=True;options.do_table_structure=True
 if source.suffix.lower()=='.pdf':
  import pypdfium2 as pdfium
  pdf=pdfium.PdfDocument(str(source));expected_pages=len(pdf)
  if expected_pages>1000:raise ValueError('PDF exceeds 1,000-page limit')
  # Digital PDFs already have text; OCR logos and backgrounds adds no evidence.
  options.do_ocr=any(len(pdf[i].get_textpage().get_text_range().strip())<40 for i in range(len(pdf)))
  pdf.close()
 options.generate_page_images=True;options.images_scale=1.5
 options.document_timeout=240
 converter=DocumentConverter(format_options={InputFormat.PDF:PdfFormatOption(pipeline_options=options)})
 result=converter.convert(source)
 if str(result.status.value)!='success':raise RuntimeError('Docling conversion incomplete: '+str(result.status))
 doc=result.document
 if expected_pages is not None and len(doc.pages)!=expected_pages:raise ValueError('Page count mismatch; partial conversion rejected')
 doc.save_as_json(destination/'document.json')
 (destination/'document.md').write_text(doc.export_to_markdown())
 blocks=[];warnings=[];visual_pages=set();page_chars={};section=''
 for item,level in doc.iterate_items():
  label=str(item.label.value);prov=[p.model_dump(mode='json') for p in getattr(item,'prov',[])]
  pages=sorted(set(p['page_no'] for p in prov));page=pages[0] if pages else None
  if label=='table':
   text=item.export_to_markdown(doc=doc)
   if not text.strip():warnings.append('Empty table '+item.self_ref)
  elif label=='picture':
   text=item.caption_text(doc=doc) or ''
   visual_pages.update(pages)
  else:text=getattr(item,'text','') or ''
  if label in ('section_header','title'):section=text
  if text.strip():
   blocks.append(dict(id=item.self_ref,label=label,text=text,pages=pages,section=section,provenance=prov))
   if page:page_chars[page]=page_chars.get(page,0)+len(text.strip())
 images=[]
 for page_no,page in doc.pages.items():
  if page_chars.get(page_no,0)<40:
   warnings.append(f'Page {page_no} has little extracted text; visual review required');visual_pages.add(page_no)
  if page_no in visual_pages and page.image:
   filename=f'page-{page_no}.png';page.image.pil_image.save(destination/filename)
   images.append(dict(page=page_no,file=filename,status='needs_review',reason='Picture/chart or low extracted text; chart values are not verified'))
 for missing in visual_pages-{p['page'] for p in images}:
  images.append(dict(page=missing,file=None,status='needs_review',reason='Visual content detected but no rendered page image; inspect original'))
 if not blocks:raise ValueError('No usable document blocks')
 if sum(len(b['text']) for b in blocks)>5_000_000:raise ValueError('Extracted text exceeds limit')
 packet=dict(parser='docling',version=version('docling'),blocks=blocks,warnings=warnings,visual_pages=images,page_count=len(doc.pages))
 (destination/'extraction.json').write_text(json.dumps(packet,ensure_ascii=False))
 print(json.dumps(dict(status='success',blocks=len(blocks),pages=len(doc.pages),visual_pages=len(images))))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('destination',type=Path);args=p.parse_args();convert(args.source,args.destination)
