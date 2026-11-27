"""Research boundary: recoverable states, per-company exclusion, persisted outcomes."""
import fcntl,json
from pathlib import Path
from . import app

def run(db,s,max_sections,api_key,progress,fetcher,execute):
 from . import improvement as imp
 imp.initialize(db)
 s=imp.ticker(s)
 if not isinstance(max_sections,int) or not 1<=max_sections<=100:raise ValueError('Section budget must be 1–100')
 def record(result):
  with db:db.execute('INSERT INTO improvement_attempts(ticker,created_at,result) VALUES(?,?,?)',(s,app.now(),json.dumps(result)))
  return result
 path=db.execute('PRAGMA database_list').fetchone()[2]
 lock_path=Path(path).parent/('.research-'+app.digest(s.encode())+'.lock')
 with lock_path.open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return record(dict(status='busy',message='Research is already running for this company. Completed sections will be saved.'))
  try:
   cov=imp.coverage(db,s)
   if not cov['documents']:return record(dict(status='missing_data',message='No saved documents. Collect source documents first.',coverage=cov))
   if not cov['sections']:return record(dict(status='missing_data',message='Saved documents have no readable sections. Reprocess them or add a readable report.',coverage=cov))
   result=execute(db,s,max_sections,api_key,progress,fetcher)
   result['status']='complete' if result['coverage']['complete'] else 'partial'
   record(dict(status=result['status'],message='Report saved; see coverage and research gaps.',coverage=result['coverage']))
   return result
  except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
   text=str(exc)
   if getattr(exc,'code',None) in (401,402,403) or 'API key' in text or 'API_KEY' in text:status='configuration_needed'
   elif 'No validated evidence' in text:status='needs_more_evidence'
   else:status='retry_needed'
   return record(dict(status=status,message=text or type(exc).__name__,next_step='Completed sections and validated thesis drafts are saved. Continue research to retry unresolved work.',coverage=imp.coverage(db,s)))
  finally:fcntl.flock(lock,fcntl.LOCK_UN)
