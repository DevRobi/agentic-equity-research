import json
import tempfile
import unittest
from unittest.mock import patch
from equity_research import app, disclosures, improvement, investment_memo as memo

class MemoTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=app.connect(self.tmp.name);memo.initialize(self.db)
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def ingest(self,n=0,day='2025-01-01'):
        return disclosures.ingest(self.db,self.tmp.name,issuer_id=improvement.issuer('TEST'),title='Results',url=f'https://example.com/{n}',published_at=day,raw=b'Customer qualification completed. Production starts next year.'+(b' Plant %d.'%n if n else b''),allow_ai=True)
    def fake(self,db,issuer,payload,ids,validator,fetcher,api_key=None):
        data=json.loads(payload['messages'][1]['content'])
        if 'sections' in data:
            row=data['sections'][0]
            return validator(dict(claims=[dict(statement='Qualification completed',evidence_ids=[row['passages'][0]['passage_id']])],gaps=[]))
        if 'memo' in data:return validator(dict(feedback=[]))
        claim=data['evidence'][0]['claims'][0]
        return validator(dict(title='A qualified production ramp',sections=[dict(heading=str(i),body='Qualification may support a ramp; scale remains unknown.',claims=[claim]) for i in range(9)]))
    def test_batches_preserve_every_section_and_document_boundary(self):
        rows=[dict(id=str(i),document_id=str(i//3),content='x'*100) for i in range(20)]
        groups=list(memo.batches(rows,400))
        self.assertEqual([r['id'] for g in groups for r in g],[r['id'] for r in rows])
        self.assertTrue(all(len({r['document_id'] for r in g})==1 for g in groups))
    def test_full_memo_and_cached_resume(self):
        self.ingest();self.ingest(1)
        with patch('equity_research.app.call_model',side_effect=self.fake) as model:
            result=memo.run(self.db,self.tmp.name,'TEST',api_key='test')
            self.assertEqual(result['reading']['processed_sections'],2)
            self.assertEqual(len(result['sections']),9)
            self.assertEqual(model.call_count,4)
            memo.run(self.db,self.tmp.name,'TEST',api_key='test')
            self.assertEqual(model.call_count,4)
        self.assertNotIn('chunk_id',memo.markdown(result))
        self.assertEqual(self.db.execute('SELECT status FROM memo_runs').fetchone()[0],'ready')
    def test_failed_batch_prevents_memo_but_next_batch_is_saved(self):
        self.ingest();self.ingest(1);calls=0
        def flaky(*args,**kwargs):
            nonlocal calls
            calls+=1
            if calls==1:raise TimeoutError('offline')
            return self.fake(*args,**kwargs)
        with patch('equity_research.app.call_model',side_effect=flaky):
            self.assertEqual(memo.run(self.db,self.tmp.name,'TEST',api_key='test')['status'],'retry_needed')
        self.assertEqual(self.db.execute('SELECT count(*) FROM investment_memos').fetchone()[0],0)
        with patch('equity_research.app.call_model',side_effect=self.fake) as model:
            self.assertIn('sections',memo.run(self.db,self.tmp.name,'TEST',api_key='test'))
            self.assertEqual(model.call_count,3)
    def test_future_and_revoked_sources_excluded(self):
        self.ingest();self.ingest(1,'2099-01-01');self.ingest(2)
        with self.db:self.db.execute("UPDATE disclosures SET llm_allowed=0 WHERE url='https://example.com/2'")
        self.assertEqual(len(memo.source_sections(self.db,'TEST')),1)
    def test_refresh_snapshot_on_different_thread(self):
        from concurrent.futures import ThreadPoolExecutor
        memo.update(self.db,'TEST','reading','Reading saved evidence',5,20)
        with ThreadPoolExecutor(max_workers=1) as executor:
            snapshot=executor.submit(memo.read_ui_snapshot,self.tmp.name,['TEST','MISSING']).result()
        self.assertEqual(snapshot['TEST'][0]['done'],5)
        self.assertEqual(snapshot['MISSING'],(None,None))
        # Returned values stay usable after the refresh-owned connection closes.
        self.assertIsInstance(snapshot['TEST'][0],dict)

    def test_quote_whitespace_restored_but_numeric_changes_rejected(self):
        original='Revenue was $12 million.\nCapacity increased.'
        def digest(quote):return dict(claims=[dict(statement='Observation',citations=[dict(chunk_id='x',quote=quote)])],gaps=[])
        valid=memo.validate_digest(digest('Revenue was $12 million. Capacity increased.'),{'x':original})
        self.assertEqual(valid['claims'][0]['citations'][0]['quote'],original)
        for quote in ('Revenue was $13 million. Capacity increased.','Revenue was $12 million...Capacity increased.'):
            with self.assertRaises(memo.EvidenceValidationError):memo.validate_digest(digest(quote),{'x':original})
        with self.assertRaises(memo.EvidenceValidationError):memo.validate_digest(digest(original),{'wrong':original})

    def test_difficult_batch_splits_without_losing_sections_and_caches_parent(self):
        group=[dict(id=str(i),document_id='doc',content=f'Original source passage number {i}') for i in range(4)]
        visited=[]
        def request(db,ticker,stage,prompt,packet,validator,*args):
            rows=packet['sections']
            if len(rows)>1:raise memo.EvidenceValidationError('bad quote')
            row=rows[0];visited.append(row['id'])
            return validator(dict(claims=[dict(statement='Observation',citations=[dict(chunk_id=row['id'],quote=row['content'])])],gaps=[]))
        with patch.object(memo,'request',side_effect=request) as model:
            result=memo.read_batch(self.db,'TEST',group)
            calls=model.call_count
            again=memo.read_batch(self.db,'TEST',group)
            self.assertEqual(model.call_count,calls)
        self.assertEqual(visited,['0','1','2','3']);self.assertEqual(len(result['claims']),4);self.assertEqual(result,again)

    def test_validation_failures_store_actionable_diagnostics(self):
        self.ingest()
        def invalid(db,issuer,payload,ids,validator,*args,**kwargs):
            return validator(dict(claims=[dict(statement='Bad',evidence_ids=['P999'])],gaps=[]))
        with patch('equity_research.app.call_model',side_effect=invalid):
            with self.assertRaises(memo.EvidenceValidationError):
                memo.request(self.db,'TEST','read',memo.READ,{'sections':[{'id':'actual','content':'Actual quotation'}]},lambda v:memo.validate_digest(v,{'actual':'Actual quotation'}))
        row=self.db.execute('SELECT error,response FROM memo_validation_failures LIMIT 1').fetchone()
        self.assertIn('supplied passage IDs',row['error']);self.assertIn('P999',row['response'])

    def test_malformed_json_regenerated_then_validated_without_losing_values(self):
        packets=[]
        malformed='{"claims":[{"statement" "Revenue was $12 million", "evidence_ids":["P1"]}],"gaps":[]}'
        valid=json.dumps(dict(claims=[dict(statement='Revenue was $12 million',evidence_ids=['P1'])],gaps=[]))
        def fetch(request):
            packets.append(request)
            content=malformed if len(packets)<=2 else valid
            return json.dumps(dict(content=[dict(type='text',text=content)],stop_reason='end_turn')).encode()
        packet=dict(sections=[dict(id='original',content='Revenue was $12 million.')])
        with patch('equity_research.app.time.sleep'):
            result=memo.request(self.db,'TEST','read',memo.READ,packet,lambda v:memo.validate_digest(v,{'original':'Revenue was $12 million.'}),fetcher=fetch,api_key='test')
        self.assertEqual(len(packets),3)
        self.assertIn('invalid JSON',packets[-1]['messages'][-1]['content'])
        self.assertEqual(packets[-1]['messages'][-2]['content'],malformed)
        self.assertEqual(result['claims'][0]['citations'][0]['quote'],'Revenue was $12 million.')
        self.assertEqual(self.db.execute('SELECT count(*) FROM memo_validation_failures').fetchone()[0],1)
        with patch('equity_research.app.call_model') as model:
            memo.request(self.db,'TEST','read',memo.READ,packet,lambda v:memo.validate_digest(v,{'original':'Revenue was $12 million.'}),api_key='test')
            model.assert_not_called()

    def test_fabricated_quotes_rejected(self):
        with self.assertRaises(ValueError):memo.validate_digest(dict(claims=[dict(statement='x',citations=[dict(chunk_id='x',quote='fabricated quotation')])],gaps=[]),{'x':'actual statement'})
    def test_reduction_feeds_all_groups(self):
        digests=[dict(claims=[dict(statement=str(i)+'x'*250,citations=[dict(chunk_id=str(i),quote='Real source quote')])],gaps=[]) for i in range(10)]
        seen=[]
        def compress(db,ticker,stage,prompt,packet,validator,*args):
            claims=[c for d in packet['digests'] for c in d['claims']]
            seen.extend(c['citations'][0]['chunk_id'] for c in claims)
            return validator(dict(claims=[dict(statement='combined',citations=[r for c in claims for r in c['citations']])],gaps=[]))
        with patch.object(memo,'REDUCE_CHARS',900),patch.object(memo,'request',side_effect=compress):
            reduced,levels=memo.reduce_digests(self.db,'TEST',digests,None,None)
        self.assertTrue(set(map(str,range(10))).issubset(seen));self.assertGreater(levels,0)

if __name__=='__main__':unittest.main()
