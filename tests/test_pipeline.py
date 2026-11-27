import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from equity_research import app, improvement, llm
from equity_research.pipeline import factpack, filings, financials, identity, report, score, store, triage, universe


class Info:
    def __init__(self, info):
        self.info = info

    def get_info(self):
        return self.info


def db_with(tmp):
    db = app.connect(tmp)
    improvement.initialize(db)
    store.initialize(db)
    return db


def completion(payload):
    return lambda request: llm.Completion(json.dumps(payload), model=request.get('model', 'test'))


class UniverseTests(unittest.TestCase):
    def test_yahoo_symbols(self):
        self.assertEqual(universe.yahoo_symbol('ASX:CXZ'), 'CXZ.AX')
        self.assertEqual(universe.yahoo_symbol('KOSE:A005930'), '005930.KS')
        self.assertEqual(universe.yahoo_symbol('SEHK:700'), '0700.HK')
        self.assertEqual(universe.yahoo_symbol('TSX:TVA.B'), 'TVA-B.TO')
        self.assertEqual(universe.yahoo_symbol('NasdaqGS:PESI'), 'PESI')
        self.assertEqual(universe.yahoo_symbol('ENXTPA:AIR'), 'AIR.PA')
        self.assertEqual(universe.yahoo_symbol('XYZ', 'UNKNOWNX'), 'XYZ')
        self.assertEqual(universe.market('CXZ.AX'), 'AU')
        self.assertEqual(universe.market('AIR.PA'), 'EU')
        self.assertEqual(universe.market('TVA-B.TO'), 'CA')
        self.assertEqual(universe.market('BRK-B'), 'US')

    def test_capital_iq_csv_with_title_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'screen.csv'
            path.write_text('Screening results\nAs of 2026-11-25\n\n'
                            'Company Name,Exchange:Ticker,Geography,Market Capitalization [Latest] ($USDmm),Total Revenue [LTM] ($USDmm),Business Description\n'
                            'Connexion Mobility Ltd,ASX:CXZ,Australia,12.2,12.3,Fleet software\n'
                            'Blank Acquisition Corp,NasdaqGM:BLNK,United States,200,0,Blank check company\n')
            db = db_with(tmp)
            self.assertEqual(universe.import_file(db, path), 2)
            row = store.company(db, 'CXZ.AX')
            self.assertEqual((row['market_cap_usd_m'], row['revenue_ltm'], row['country']), (12.2, 12.3, 'Australia'))
            counts = universe.apply_rules(db)
            self.assertEqual(counts, {'pass': 1, 'SPAC or blank check': 1})
            db.close()

    def test_plain_list_resolution(self):
        hits = {'Connexion Mobility': [{'symbol': 'CN9.F', 'exchange': 'FRA', 'longname': 'Connexion Mobility Ltd'},
                                       {'symbol': 'CXZ.AX', 'exchange': 'ASX', 'longname': 'Connexion Mobility Ltd'}],
                'Nothing Here': []}
        rows = universe.resolve_lines(['Company', 'Connexion Mobility', 'ASX:CXZ', 'PESI', 'Nothing Here'], lambda q: hits[q])
        self.assertEqual([r['ticker'] for r in rows], ['CXZ.AX', 'PESI', None])  # home listing; ASX:CXZ deduplicated
        self.assertEqual(rows[0]['market'], 'AU')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'list.csv'
            path.write_text('Connexion Mobility\nPESI,ignored\n\n')
            self.assertEqual(universe.plain_lines(path), ['Connexion Mobility', 'PESI'])
            with self.assertRaises(ValueError):
                universe.read_rows(path)

    def test_rules(self):
        base = {'ticker': 'X', 'name': 'Real Co', 'revenue_ltm': 10, 'market_cap_usd_m': 50}
        self.assertEqual(universe.rule(base)[0], 'pass')
        self.assertEqual(universe.rule({**base, 'name': 'Global Income Fund'})[1], 'fund, trust or shell industry')
        self.assertEqual(universe.rule({**base, 'description': 'The company is a shell company seeking a reverse merger.'})[0], 'drop')
        self.assertEqual(universe.rule({**base, 'revenue_ltm': 0})[1], 'no revenue')
        self.assertEqual(universe.rule({**base, 'market_cap_usd_m': 1})[0], 'drop')
        self.assertEqual(universe.rule({**base, 'sic': '6770'})[1], 'SPAC or blank check')
        self.assertEqual(universe.rule({'ticker': 'Y', 'name': 'Unknown'})[0], 'pass')  # unclear cases go to triage


class IdentityTriageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = db_with(self.tmp.name)
        universe.add(self.db, [{'ticker': 'PESI', 'market': 'US', 'name': 'Perma-Fix'},
                               {'ticker': 'CXZ.AX', 'market': 'AU', 'name': 'Connexion'}])
        universe.apply_rules(self.db)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_identity(self):
        factory = lambda s: Info({'longName': s + ' Ltd', 'website': 'https://x.com', 'financialCurrency': 'USD'})
        out = identity.resolve({'ticker': 'PESI', 'market': 'US'}, {'sec': {'PESI': 891532}}, factory)
        self.assertEqual((out['cik'], out['profile']['longName']), (891532, 'PESI Ltd'))
        au = identity.resolve({'ticker': 'CXZ.AX', 'market': 'AU'}, {'sec': {}}, factory)
        self.assertEqual(au['asx'], 'CXZ')
        self.assertNotIn('cik', au)

    def test_listed_stocks_skip_rules_and_triage(self):
        universe.add(self.db, [{'ticker': 'PURR', 'market': 'US', 'name': 'Blank Acquisition Corp'}], universe.LISTED)
        universe.apply_rules(self.db)
        def complete(request):
            self.assertNotIn('PURR', request['messages'][0]['content'])
            return llm.Completion(json.dumps({'companies': []}))
        triage.run(self.db, complete=complete, progress=lambda s: None)
        self.assertIn('PURR', store.survivors(self.db))

    def test_triage_stores_only_known_tickers_and_stops_on_limits(self):
        fake = completion({'companies': [{'ticker': 'PESI', 'verdict': 'yes', 'lane': 'improvement', 'reason': 'r'},
                                         {'ticker': 'MADEUP', 'verdict': 'yes', 'lane': 'cheap', 'reason': 'r'}]})
        self.assertEqual(triage.run(self.db, complete=fake, progress=lambda s: None), 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM pl_triage').fetchone()[0], 1)

        def limited(request):
            raise llm.LLMError('limit', 'rate_limit', 429)
        with self.assertRaises(store.Stop):
            triage.run(self.db, complete=limited, progress=lambda s: None)


def fact(val, end, start=None, form='10-K', filed='2026-03-01'):
    out = {'val': val, 'end': end, 'form': form, 'filed': filed, 'accn': '1'}
    if start:
        out['start'] = start
    return out


class FinancialsTests(unittest.TestCase):
    def test_sec_merges_tags_per_period_and_drops_quarter_instants(self):
        data = {'facts': {'us-gaap': {
            'Revenues': {'units': {'USD': [fact(100, '2024-12-31', '2024-01-01')]}},
            'RevenueFromContractWithCustomerExcludingAssessedTax': {'units': {'USD': [fact(110, '2025-12-31', '2025-01-01')]}},
            'NetCashProvidedByUsedInOperatingActivities': {'units': {'USD': [fact(30, '2025-12-31', '2025-01-01'),
                                                                           fact(5, '2025-06-30', '2025-04-01', '10-Q')]}},
            'Assets': {'units': {'USD': [fact(500, '2025-12-31'), fact(480, '2025-09-30', form='10-K')]}},
        }}}
        rows = financials.sec(1, fetch_json=lambda url, key: data)
        got = {(r[0], r[1]): r[2] for r in rows}
        self.assertEqual(got[('2024-12-31', 'revenue')], 100)
        self.assertEqual(got[('2025-12-31', 'revenue')], 110)
        self.assertEqual(got[('2025-12-31', 'total_assets')], 500)
        self.assertNotIn(('2025-09-30', 'total_assets'), got)

    def test_balance_check_counts_temporary_equity(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = db_with(tmp)
            with db:
                for f, v in (('total_assets', 6512.65), ('total_liabilities', 2786.0), ('equity', 3000.47), ('temporary_equity', 726.18)):
                    db.execute("INSERT INTO pl_financials VALUES('C','2025-06-30',?,?,'USD','sec','u','now')", (f, v))
            self.assertEqual(financials.checks(db, 'C'), ('sec', []))
            db.close()

    def test_esef_dart_edinet_rows(self):
        facts = {'a': {'value': '73420000000', 'dimensions': {'concept': 'ifrs-full:Revenue', 'unit': 'iso4217:EUR',
                                                               'period': '2025-01-01T00:00:00/2026-01-01T00:00:00'}},
                 'b': {'value': '134939000000', 'dimensions': {'concept': 'ifrs-full:Assets', 'unit': 'iso4217:EUR',
                                                                'period': '2026-01-01T00:00:00'}},
                 'c': {'value': '1', 'dimensions': {'concept': 'ifrs-full:Revenue', 'unit': 'iso4217:EUR', 'ifrs-full:SegmentsAxis': 'x',
                                                     'period': '2025-01-01T00:00:00/2026-01-01T00:00:00'}}}
        rows = {(r[0], r[1]): r[2] for r in financials.esef_rows(facts, '2025-12-31', 'u')}
        self.assertEqual(rows, {('2025-12-31', 'revenue'): 73420000000.0, ('2025-12-31', 'total_assets'): 134939000000.0})
        dart = financials.dart_rows([{'account_id': 'ifrs-full_Revenue', 'thstrm_amount': '1,000', 'frmtrm_amount': '900',
                                      'currency': 'KRW'}], 2025, 'u')
        self.assertEqual(sorted((r[0], r[2]) for r in dart), [('2024-12-31', 900.0), ('2025-12-31', 1000.0)])
        csv_text = ('要素ID\t項目名\tコンテキストID\t相対年度\t連結・個別\t期間・時点\tユニットID\t単位\t値\n'
                    'jppfs_cor:NetSales\t売上高\tCurrentYearDuration\t当期\t連結\t期間\tJPY\t円\t5000\n'
                    'jppfs_cor:NetSales\t売上高\tPrior1YearDuration\t前期\t連結\t期間\tJPY\t円\t4000\n'
                    'jppfs_cor:NetSales\t売上高\tCurrentYearDuration_NonConsolidatedMember\t当期\t個別\t期間\tJPY\t円\t1\n')
        rows = financials.edinet_rows(csv_text, '2026-03-31', 'u')
        self.assertEqual(sorted((r[0], r[2]) for r in rows), [('2025-03-31', 4000.0), ('2026-03-31', 5000.0)])

    def test_pdf_keeps_only_numbers_found_in_the_text_and_checks_balance(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = db_with(tmp)
            text = ('Consolidated statement of financial position US$ Total assets 12,730,000 Total liabilities 4,310,000 '
                    'Total equity 8,420,000. Consolidated statement of profit or loss Revenue from contracts with customers 12,295,456')
            db.execute("INSERT INTO disclosures(id,issuer_id,title,url,published_at,doc_type,status) VALUES('d','IMPROVE:CXZ.AX','Appendix 4E and Annual Report','https://x/ar.pdf','2026-08-20','annual','ready')")
            db.execute("INSERT INTO disclosure_chunks(id,document_id,ordinal,content) VALUES('c','d',0,?)", (text,))
            fake = completion({'currency': 'USD', 'multiplier': 1, 'periods': [{'period_end': '2026-06-30', 'values': {
                'revenue': '12,295,456', 'total_assets': '12,730,000', 'total_liabilities': '4,310,000',
                'equity': '8,420,000', 'net_income': '9,999,999'}}]})
            rows, note = financials.pdf(db, 'CXZ.AX', fake)
            self.assertEqual({r[1] for r in rows}, {'revenue', 'total_assets', 'total_liabilities', 'equity'})
            self.assertIn('net_income=9,999,999', note)
            with db:
                for r in rows:
                    db.execute('INSERT INTO pl_financials VALUES(?,?,?,?,?,?,?,?)', ('CXZ.AX', *r, 'now'))
                db.execute("INSERT INTO pl_financials VALUES('CXZ.AX','2026-06-30','revenue',15000000,'USD','yahoo','u','now')")
            primary, problems = financials.checks(db, 'CXZ.AX')
            self.assertEqual(primary, 'pdf')
            self.assertEqual(len(problems), 1)
            self.assertIn('Yahoo', problems[0])
            db.close()


class ScoreReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = db_with(self.tmp.name)
        universe.add(self.db, [{'ticker': 'ACME', 'market': 'US', 'name': 'Acme'}])
        universe.apply_rules(self.db)
        with self.db:
            self.db.execute("INSERT INTO pl_triage VALUES('ACME','yes','cheap','cheap','m','now')")
            self.db.execute("INSERT INTO pl_identity VALUES('ACME',?,'now')",
                            (json.dumps({'market': 'US', 'profile': {'longName': 'Acme Corp'}}),))
            for f, v in (('revenue', 100e6), ('ocf', 15e6), ('capex', 5e6), ('cash', 20e6), ('debt', 10e6),
                         ('operating_income', 12e6), ('total_assets', 200e6), ('total_liabilities', 80e6), ('equity', 120e6)):
                self.db.execute("INSERT INTO pl_financials VALUES('ACME','2025-12-31',?,?,'USD','sec','u','now')", (f, v))
            self.db.execute("INSERT INTO pl_fin_status VALUES('ACME','ok','sec','{}','2000-01-01')")
        self.factory = lambda s: Info({'regularMarketPrice': 10.0, 'currency': 'USD', 'sharesOutstanding': 10e6})

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def answer(self, quote='| revenue | 100.00m |'):
        case = lambda g, m, x, p: {'revenue_cagr': g, 'fcf_margin': m, 'exit_ev_to_fcf': x, 'probability': p, 'story': 's'}
        return {'lane': 'cheap', 'scores': {k: 3 for k in score.SCORE_KEYS}, 'thesis': 't', 'what_must_go_right': 'w',
                'red_flags': [], 'key_risks': [], 'discount_rate': 0.1, 'confidence': 0.8,
                'evidence': [{'claim': 'size', 'quote': quote}, {'claim': 'cheap', 'quote': 'EV / latest FY FCF 9.0x'},
                             {'claim': 'invented', 'quote': 'record backlog of 900m'}],
                'cases': {'bear': case(0.0, 0.05, 8, 0.25), 'base': case(0.05, 0.1, 12, 0.5), 'bull': case(0.1, 0.15, 15, 0.25)}}

    def test_value_math(self):
        meta = {'periods': ['2025'], 'rows': {'2025': {'revenue': 100.0}},
                'market': {'shares_outstanding': 10.0, 'net_cash': 0.0, 'price_reporting': 10.0, 'reporting_currency': 'USD'}}
        v = score.value_cases({'base': {'revenue_cagr': 0.0, 'fcf_margin': 0.1, 'exit_ev_to_fcf': 10, 'probability': 1}},
                              meta, 0.0 + 0.06)
        # FCF 10/yr: exit 100 + cumulative 50 = 150 / 10 shares / 1.06^5
        self.assertAlmostEqual(v['cases']['base']['value_per_share'], 15 / 1.06 ** 5, places=6)

    def test_score_rank_short_and_excel(self):
        data, state = score.score_company(self.db, 'ACME', completion(self.answer()), factory=self.factory)
        self.assertEqual(state, 'scored')
        self.assertEqual(len(data['evidence']), 2)  # the invented quote is dropped
        self.assertEqual(data['rejected_evidence'][0]['quote'], 'record backlog of 900m')
        self.assertGreater(data['valuation']['expected_value'], 0)
        again, state = score.score_company(self.db, 'ACME', completion(self.answer()), factory=self.factory)
        self.assertEqual(state, 'unchanged')
        # A veto with no verified issue becomes a downgrade.
        score.short_company(self.db, 'ACME', completion({'verdict': 'veto', 'bear_thesis': 'b', 'permanent_loss_probability': 0.4,
                                                         'issues': [{'claim': 'x', 'quote': 'not in the pack at all'}]}))
        row = score.rank_rows(self.db)[0]
        self.assertEqual(row['short_verdict'], 'downgrade')
        self.assertAlmostEqual(row['priority'], score.priority(data) - 0.5 * 0.4, places=3)
        rows = report.rank(self.db)
        self.assertEqual(self.db.execute('SELECT price, price_currency FROM pl_snapshots').fetchone()[:], (10.0, 'USD'))
        path = report.export_excel(self.db, Path(self.tmp.name) / 'out.xlsx')
        import openpyxl
        wb = openpyxl.load_workbook(path)
        self.assertIn('ACME', wb.sheetnames)
        self.assertTrue(str(wb['ACME']['C22'].value).startswith('=SUMPRODUCT'))
        self.assertEqual(wb['Ranking']['H2'].value, "='ACME'!C22")

    def test_low_evidence_caps_confidence(self):
        data, _ = score.score_company(self.db, 'ACME', completion({**self.answer('nothing'), 'evidence': []}), factory=self.factory)
        self.assertLessEqual(data['confidence'], 0.3)

    def test_refresh_and_outcomes(self):
        score.score_company(self.db, 'ACME', completion(self.answer()), factory=self.factory)
        self.assertEqual(report.changed(self.db), {})
        self.assertIn('price moved', report.changed(self.db, quote=lambda t: 13.0)['ACME'])
        with self.db:
            self.db.execute("INSERT INTO disclosures(id,issuer_id,title,url,doc_type,status,created_at) VALUES('n','IMPROVE:ACME','8-K','u','announcement','ready','9999')")
        self.assertIn('new documents', report.changed(self.db)['ACME'])
        old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
        with self.db:
            for i, t in enumerate(('A', 'B', 'C', 'D', 'E')):
                self.db.execute('INSERT INTO pl_snapshots(ticker,created_at,rank,price,priority) VALUES(?,?,?,?,?)', (t, old, i + 1, 10, 5 - i))
        series = {'SPY': [100, 110], 'A': [10, 15], 'B': [10, 13], 'C': [10, 11], 'D': [10, 10], 'E': [10, 8]}
        out = report.outcomes(self.db, horizons=(90,), history=lambda s, start: series[s])
        summary = out[90]['summary']
        self.assertAlmostEqual(out[90]['benchmark_return'], 0.1)
        self.assertEqual(summary['rank_correlation'], 1.0)
        self.assertIn('rank correlation +1.00', report.outcomes_markdown(out))


class HarvestTests(unittest.TestCase):
    def test_crawl_follows_pagination_and_stores_every_document_once(self):
        from equity_research import ir_mapper, research_sources
        from equity_research.pipeline import harvest
        with tempfile.TemporaryDirectory() as tmp:
            db = db_with(tmp)
            ir_mapper.initialize(db)
            research_sources.save(db, 'ACME', 'index', 'https://ir.acme.com/reports',
                                  validation={'mapper': ir_mapper.VERSION, 'role': 'results_library'})
            site = {
                'https://ir.acme.com/reports': b'<a href="/files/acme-annual-report-2025.pdf">Annual report 2025</a>'
                                               b'<a href="/reports?page=2">Older</a><a href="/files/acme-2012-report.pdf">2012</a>'
                                               b'<a href="https://other.com/x.pdf">Other</a>',
                'https://ir.acme.com/reports?page=2': b'<a href="/files/acme-q2-2024-results.pdf">Q2 2024 results</a>'
                                                      b'<a href="/files/acme-annual-report-2025.pdf">again</a>',
                'https://ir.acme.com/files/acme-annual-report-2025.pdf': b'Annual report text of Acme for 2025.',
                'https://ir.acme.com/files/acme-q2-2024-results.pdf': b'Second quarter 2024 results of Acme.',
            }
            fetched = []
            def fetch(url, agent=None):
                fetched.append(url)
                if url in site:
                    return site[url]
                raise ValueError('404')
            stats = harvest.crawl(db, tmp, 'ACME', fetch, progress=lambda s: None)
            self.assertEqual(stats['documents'], 2)
            self.assertNotIn('https://ir.acme.com/files/acme-2012-report.pdf', fetched)  # outside five years
            self.assertNotIn('https://other.com/x.pdf', fetched)                          # another site
            kinds = dict(db.execute("SELECT url, doc_type FROM disclosures").fetchall())
            self.assertEqual(kinds['https://ir.acme.com/files/acme-annual-report-2025.pdf'], 'annual')
            self.assertEqual(kinds['https://ir.acme.com/files/acme-q2-2024-results.pdf'], 'results')
            self.assertEqual(harvest.crawl(db, tmp, 'ACME', fetch, progress=lambda s: None)['documents'], 0)
            db.close()

    def test_gap_fill_keeps_only_tool_returned_trusted_urls(self):
        from equity_research.pipeline import harvest
        with tempfile.TemporaryDirectory() as tmp:
            db = db_with(tmp)
            with db:
                db.execute("INSERT INTO pl_identity VALUES('ACME',?,'now')",
                           (json.dumps({'profile': {'longName': 'Acme Corp', 'website': 'https://www.acme.com'}}),))
            def search(prompt, **o):
                return 'see https://made-up.example/r.pdf', {'https://www.sec.gov/Archives/acme-10k.htm',
                                                              'https://randomblog.example/acme.pdf',
                                                              'https://www.acme.com/ir/q3-2025.pdf'}
            got = []
            def fetch(url, agent=None):
                got.append(url)
                return b'Original filing text for Acme Corp.'
            n = harvest.fill(db, tmp, 'ACME', [{'item': '10-K', 'period': 'FY2024', 'query': 'Acme 10-K 2024'}],
                             fetch, search, progress=lambda s: None)
            self.assertEqual(n, 2)
            self.assertEqual(sorted(got), ['https://www.acme.com/ir/q3-2025.pdf', 'https://www.sec.gov/Archives/acme-10k.htm'])
            db.close()


class FilingsTests(unittest.TestCase):
    def test_sec_uses_the_shared_collector_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = db_with(tmp)
            calls = []

            def fetch(url):
                calls.append(url)
                if url.endswith('.json') and 'submissions' in url:
                    return json.dumps({'name': 'Acme', 'filings': {'recent': {'form': ['10-K'], 'filingDate': ['2026-02-01'],
                                       'accessionNumber': ['0001-26-000001'], 'primaryDocument': ['acme-10k.htm']}}}).encode()
                return b'<html><body>Annual report text about the business and its customers.</body></html>'
            out = filings.sec(db, tmp, 'ACME', 123, 'research@example.com', fetch)
            self.assertTrue(any(r.get('document_id') for r in out), out)
            db.close()

    def test_asx_list_and_types(self):
        html = (b'<table><tr><td>20/08/2026 11:19 am</td><td></td><td><a href="/x?display=pdf&idsId=03127662">'
                b'Appendix 4E, Financial Statements and Annual Report <span>80 pages</span></a></td></tr>'
                b'<tr><td>16/10/2026</td><td></td><td><a href="?idsId=1">Notification of buy-back - CXZ</a></td></tr></table>')
        rows = filings.asx_list('CXZ', 2026, lambda u: html)
        self.assertEqual(rows[0], {'id': '03127662', 'date': '2026-08-20', 'title': 'Appendix 4E, Financial Statements and Annual Report'})
        self.assertEqual(filings.asx_doc_type(rows[0]['title']), 'annual')
        self.assertIsNone(filings.asx_doc_type(rows[1]['title']))
        self.assertEqual(filings.asx_doc_type('Quarterly Activities/Appendix 4C Cash Flow Report'), 'results')


if __name__ == '__main__':
    unittest.main()
