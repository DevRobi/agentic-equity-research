"""Exa retrieval for the app's autonomous analyst; no thesis generation here."""
import calendar
from datetime import date,datetime,timezone
import json
from pathlib import Path
from .credentials import exa_key


def snapshot_available(cutoff,today=None):
    today=today or datetime.now(timezone.utc).date()
    month=today.year*12+today.month-1-5
    year,zero_month=divmod(month,12);month=zero_month+1
    earliest=date(year,month,min(today.day,calendar.monthrange(year,month)[1]))
    return earliest<=date.fromisoformat(cutoff)<today


def serial(value):
    if value is None or isinstance(value,(str,int,float,bool)):return value
    if isinstance(value,dict):return {k:serial(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [serial(v) for v in value]
    if hasattr(value,'model_dump'):return serial(value.model_dump())
    if hasattr(value,'__dict__'):return serial(vars(value))
    return str(value)


def public_response(value):
    def field(obj,key):return obj.get(key) if isinstance(obj,dict) else getattr(obj,key,None)
    output={}
    for key in ('request_id','requestId','cost_dollars','costDollars','search_time','searchTime'):
        item=field(value,key)
        if item is not None:output[key]=serial(item)
    output['results']=[]
    for result in field(value,'results') or []:
        output['results'].append({k:serial(field(result,k)) for k in ('id','url','title','published_date','publishedDate','text','highlights','author','source') if field(result,k) is not None})
    output['statuses']=[{k:serial(field(status,k)) for k in ('id','url','status','tag') if field(status,k) is not None} for status in field(value,'statuses') or []]
    return output


class ExaFailure(RuntimeError):pass


class Client:
    def __init__(self,root,key=None,sdk=None):
        self.key=key or exa_key()
        if not self.key:raise ExaFailure('Exa key is not configured')
        if sdk is None:
            from exa_py import Exa
            sdk=Exa(api_key=self.key,timeout=60)
        self.sdk=sdk;self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)

    def request(self,endpoint,options,label):
        # Only bodies and public results are archived. Never persist auth headers.
        prefix=self.root/label
        prefix.with_suffix('.request.json').write_text(json.dumps(dict(provider='exa',endpoint=endpoint,options=options),indent=2))
        try:
            if endpoint=='search':
                args=dict(options);query=args.pop('query');result=self.sdk.search(query,**args)
            else:
                args=dict(options);urls=args.pop('urls');result=self.sdk.get_contents(urls,**args)
            result=public_response(result)
            prefix.with_suffix('.response.json').write_text(json.dumps(result,indent=2))
            return result
        except Exception as exc:
            code=getattr(exc,'status_code',None) or getattr(getattr(exc,'response',None),'status_code',None)
            # SDK error strings can contain request details; do not log them.
            raise ExaFailure('Exa '+endpoint+' request failed'+(' (HTTP '+str(code)+')' if code else '')+'. Check the key, credits or provider availability.') from None

    def search(self,task,cutoff,historical,label):
        options=dict(query=task['query'],type='auto',contents={'highlights':True})
        if historical:
            options['end_published_date']=cutoff+'T23:59:59Z'
            if snapshot_available(cutoff):options['contents']['snapshot_as_of']=cutoff+'T23:59:59Z'
        result=self.request('search',options,label)
        leads=[]
        for item in result.get('results',[]):
            if not item.get('url'):continue
            published=item.get('published_date') or item.get('publishedDate')
            leads.append(dict(url=item['url'],title=item.get('title') or item['url'],published_at=published[:10] if isinstance(published,str) else None,
                reason='Exa discovery lead; original content must be verified.',relation='industry',highlights=item.get('highlights') or []))
        return dict(sources=leads,unresolved=[]),{item['url'] for item in leads}

    def contents(self,url,cutoff,historical,label):
        # The downstream reader needs original page context, not Exa-side summaries.
        options=dict(urls=[url],text=True)
        if historical and snapshot_available(cutoff):options['snapshot_as_of']=cutoff+'T23:59:59Z'
        response=self.request('contents',options,label)
        for status in response.get('statuses') or []:
            if status.get('status')=='error':raise ExaFailure('Exa could not retrieve the original ('+str(status.get('tag') or 'source unavailable')+').')
        results=response.get('results') or []
        if not results or not results[0].get('text'):raise ExaFailure('Exa returned no original page text')
        item=results[0]
        if options.get('snapshot_as_of') and item.get('source')!='cached':raise ExaFailure('Exa did not confirm a cached historical version')
        return item,dict(method='exa_snapshot' if options.get('snapshot_as_of') else 'exa_extracted_text',
            scope='excerpt',basis='Provider-extracted original page text; tables, figures or inaccessible full text may be omitted.',
            historical_snapshot=bool(options.get('snapshot_as_of')))
