"""Evaluate manually labelled retrieval cases, with publication-date cutoffs. No paid API."""
import argparse,json
from pathlib import Path
from equity_research import app,retrieval
p=argparse.ArgumentParser();p.add_argument('--root',required=True);p.add_argument('--cases',required=True);p.add_argument('--k',type=int,default=10);p.add_argument('--output',required=True);args=p.parse_args()
cases=json.loads(Path(args.cases).read_text());db=app.connect(args.root);retrieval.initialize(db);results=[]
for case in cases:
 expected=set(case['relevant_chunk_ids'])
 if not expected:raise ValueError('Every evaluation case needs manually labelled relevant_chunk_ids')
 hits=retrieval.search(db,args.root,case['ticker'],case['question'],limit=args.k,as_of=case['as_of'])
 found={h['chunk_id'] for h in hits}
 results.append(dict(ticker=case['ticker'],question=case['question'],as_of=case['as_of'],recall=len(found&expected)/len(expected),found_chunk_ids=sorted(found),missing_chunk_ids=sorted(expected-found)))
Path(args.output).write_text(json.dumps(dict(cases=results,mean_recall=sum(r['recall'] for r in results)/len(results) if results else None),indent=2))
print('Saved',args.output)
