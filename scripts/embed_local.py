"""Local multilingual retrieval embeddings; no paid model API."""
import argparse,json,os
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('input');p.add_argument('output');p.add_argument('--cache',required=True);args=p.parse_args()
os.environ['HF_HOME']=args.cache
import torch,numpy as np
from transformers import AutoTokenizer,AutoModel
torch.set_num_threads(2)
name='intfloat/multilingual-e5-small'
local=any(Path(args.cache).glob('models--intfloat--multilingual-e5-small/snapshots/*/model.safetensors'))
tokenizer=AutoTokenizer.from_pretrained(name,cache_dir=args.cache,local_files_only=local)
model=AutoModel.from_pretrained(name,cache_dir=args.cache,local_files_only=local);model.eval()
texts=json.loads(Path(args.input).read_text());output=[]
with torch.inference_mode():
 for start in range(0,len(texts),24):
  batch=tokenizer(texts[start:start+24],padding=True,truncation=True,max_length=512,return_tensors='pt')
  hidden=model(**batch).last_hidden_state
  mask=batch['attention_mask'].unsqueeze(-1).bool()
  pooled=hidden.masked_fill(~mask,0).sum(1)/mask.sum(1).clamp(min=1)
  output.append(torch.nn.functional.normalize(pooled,p=2,dim=1).cpu().numpy())
np.save(args.output,np.concatenate(output).astype('float32') if output else np.empty((0,384),dtype='float32'))
