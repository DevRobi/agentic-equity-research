"""Stage 5: annual financial history in one schema, from the best source per market. AI only for PDFs.

Preference: regulator XBRL (SEC, ESEF, EDINET, OpenDART) > checked PDF extraction > Yahoo.
Every value keeps its source and URL. Yahoo is always fetched too, as the cross-check.
Checks: the balance sheet balances, primary vs Yahoo agree within 2%, and every PDF number appears in
the PDF text. A company failing checks is 'needs_review' and is not valued on those numbers.
"""
import csv
import io
import json
import os
import re
import zipfile
from datetime import date, timedelta

from .. import app, llm
from . import store

# One standardized schema for every market and source (income statement, cash flow, balance sheet).
INCOME = ('revenue', 'cost_of_revenue', 'gross_profit', 'rnd', 'sga', 'operating_income', 'interest_expense',
          'pretax_income', 'income_tax', 'net_income', 'eps_diluted', 'shares')
CASHFLOW = ('ocf', 'd_and_a', 'sbc', 'capex', 'acquisitions', 'dividends', 'buybacks')
BALANCE = ('cash', 'short_term_investments', 'receivables', 'inventory', 'current_assets', 'ppe', 'goodwill',
           'intangibles', 'total_assets', 'payables', 'current_liabilities', 'short_term_debt', 'debt',
           'total_liabilities', 'temporary_equity', 'equity', 'shares_outstanding')
FIELDS = INCOME + CASHFLOW + BALANCE
CHECK_PERIODS = 3  # balance checks cover the recent years that feed the valuation
FLOWS = set(INCOME + CASHFLOW)
OUTFLOWS = ('capex', 'dividends', 'buybacks', 'acquisitions')
PRIORITY = ('sec', 'esef', 'edinet', 'dart', 'pdf', 'yahoo')
TOLERANCE = 0.02

US_GAAP = {
    'revenue': ['RevenueFromContractWithCustomerExcludingAssessedTax', 'Revenues', 'SalesRevenueNet',
                'RevenueFromContractWithCustomerIncludingAssessedTax'],
    'gross_profit': ['GrossProfit'], 'operating_income': ['OperatingIncomeLoss'],
    'net_income': ['NetIncomeLoss', 'ProfitLoss'], 'ocf': ['NetCashProvidedByUsedInOperatingActivities'],
    'capex': ['PaymentsToAcquirePropertyPlantAndEquipment', 'PaymentsToAcquireProductiveAssets'],
    'sbc': ['ShareBasedCompensation', 'AllocatedShareBasedCompensationExpense'],
    'cash': ['CashAndCashEquivalentsAtCarryingValue', 'Cash', 'CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents'],
    'debt': ['LongTermDebt', 'LongTermDebtNoncurrent', 'DebtInstrumentCarryingAmount'],
    'equity': ['StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest', 'StockholdersEquity'],
    'total_assets': ['Assets'], 'total_liabilities': ['Liabilities'],
    'shares': ['WeightedAverageNumberOfDilutedSharesOutstanding'],
    'shares_outstanding': ['CommonStockSharesOutstanding'],
    'dividends': ['PaymentsOfDividendsCommonStock', 'PaymentsOfDividends'],
    'buybacks': ['PaymentsForRepurchaseOfCommonStock'],
    'cost_of_revenue': ['CostOfRevenue', 'CostOfGoodsAndServicesSold', 'CostOfGoodsSold'],
    'rnd': ['ResearchAndDevelopmentExpense', 'ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost'],
    'sga': ['SellingGeneralAndAdministrativeExpense', 'GeneralAndAdministrativeExpense'],
    'interest_expense': ['InterestExpense', 'InterestExpenseNonoperating', 'InterestExpenseDebt'],
    'pretax_income': ['IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest',
                      'IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments'],
    'income_tax': ['IncomeTaxExpenseBenefit'],
    'eps_diluted': ['EarningsPerShareDiluted'],
    'd_and_a': ['DepreciationDepletionAndAmortization', 'DepreciationAndAmortization', 'DepreciationAmortizationAndAccretionNet', 'Depreciation'],
    'acquisitions': ['PaymentsToAcquireBusinessesNetOfCashAcquired'],
    'short_term_investments': ['ShortTermInvestments', 'MarketableSecuritiesCurrent', 'AvailableForSaleSecuritiesDebtSecuritiesCurrent'],
    'receivables': ['AccountsReceivableNetCurrent', 'ReceivablesNetCurrent'],
    'inventory': ['InventoryNet'],
    'current_assets': ['AssetsCurrent'],
    'ppe': ['PropertyPlantAndEquipmentNet'],
    'goodwill': ['Goodwill'],
    'intangibles': ['IntangibleAssetsNetExcludingGoodwill', 'FiniteLivedIntangibleAssetsNet'],
    'payables': ['AccountsPayableCurrent'],
    'current_liabilities': ['LiabilitiesCurrent'],
    'short_term_debt': ['LongTermDebtCurrent', 'DebtCurrent', 'ShortTermBorrowings'],
    # Convertible preferred / redeemable interests reported between liabilities and equity.
    'temporary_equity': ['TemporaryEquityCarryingAmountIncludingPortionAttributableToNoncontrollingInterests',
                         'TemporaryEquityCarryingAmountAttributableToParent',
                         'RedeemableNoncontrollingInterestEquityCarryingAmount'],
}
IFRS = {  # ESEF, and OpenDART account ids (ifrs-full_X)
    'revenue': ['Revenue', 'RevenueFromContractsWithCustomers'], 'gross_profit': ['GrossProfit'],
    'operating_income': ['ProfitLossFromOperatingActivities', 'OperatingIncomeLoss'],
    'net_income': ['ProfitLoss', 'ProfitLossAttributableToOwnersOfParent'],
    'ocf': ['CashFlowsFromUsedInOperatingActivities'],
    'capex': ['PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities',
              'PurchaseOfPropertyPlantAndEquipment'],
    'sbc': ['AdjustmentsForSharebasedPayments'], 'cash': ['CashAndCashEquivalents'],
    'debt': ['Borrowings', 'NoncurrentPortionOfNoncurrentBorrowings', 'LongtermBorrowings'],
    'equity': ['Equity'], 'total_assets': ['Assets'], 'total_liabilities': ['Liabilities'],
    'shares': ['AdjustedWeightedAverageShares', 'WeightedAverageShares'],
    'shares_outstanding': ['NumberOfSharesOutstanding'],
    'dividends': ['DividendsPaidClassifiedAsFinancingActivities', 'DividendsPaid'],
    'buybacks': ['PaymentsToAcquireOrRedeemEntitysShares'],
    'cost_of_revenue': ['CostOfSales'], 'rnd': ['ResearchAndDevelopmentExpense'],
    'sga': ['SellingGeneralAndAdministrativeExpense', 'AdministrativeExpense'],
    'interest_expense': ['FinanceCosts', 'InterestExpense'], 'pretax_income': ['ProfitLossBeforeTax'],
    'income_tax': ['IncomeTaxExpenseContinuingOperations'], 'eps_diluted': ['DilutedEarningsLossPerShare'],
    'd_and_a': ['DepreciationAndAmortisationExpense', 'AdjustmentsForDepreciationAndAmortisationExpense'],
    'acquisitions': ['CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities'],
    'short_term_investments': ['CurrentInvestments', 'OtherCurrentFinancialAssets'],
    'receivables': ['TradeAndOtherCurrentReceivables'], 'inventory': ['Inventories'],
    'current_assets': ['CurrentAssets'], 'ppe': ['PropertyPlantAndEquipment'], 'goodwill': ['Goodwill'],
    'intangibles': ['IntangibleAssetsOtherThanGoodwill'], 'payables': ['TradeAndOtherCurrentPayables'],
    'current_liabilities': ['CurrentLiabilities'], 'short_term_debt': ['CurrentBorrowings', 'ShorttermBorrowings'],
}
JPPFS = {  # EDINET element ids (J-GAAP jppfs_cor, IFRS jpigp_cor)
    'revenue': ['jppfs_cor:NetSales', 'jppfs_cor:OperatingRevenue1', 'jpigp_cor:RevenueIFRS', 'jpigp_cor:NetSalesIFRS'],
    'gross_profit': ['jppfs_cor:GrossProfit', 'jpigp_cor:GrossProfitIFRS'],
    'operating_income': ['jppfs_cor:OperatingIncome', 'jpigp_cor:OperatingProfitLossIFRS'],
    'net_income': ['jppfs_cor:ProfitLossAttributableToOwnersOfParent', 'jppfs_cor:ProfitLoss',
                   'jpigp_cor:ProfitLossAttributableToOwnersOfParentIFRS', 'jpigp_cor:ProfitLossIFRS'],
    'ocf': ['jppfs_cor:NetCashProvidedByUsedInOperatingActivities', 'jpigp_cor:NetCashProvidedByUsedInOperatingActivitiesIFRS'],
    'capex': ['jppfs_cor:PurchaseOfPropertyPlantAndEquipmentInvCF', 'jpigp_cor:PurchaseOfPropertyPlantAndEquipmentInvCFIFRS'],
    'cash': ['jppfs_cor:CashAndCashEquivalents', 'jppfs_cor:CashAndDeposits', 'jpigp_cor:CashAndCashEquivalentsIFRS'],
    'equity': ['jppfs_cor:NetAssets', 'jpigp_cor:EquityIFRS'], 'total_assets': ['jppfs_cor:Assets', 'jpigp_cor:AssetsIFRS'],
    'total_liabilities': ['jppfs_cor:Liabilities', 'jpigp_cor:LiabilitiesIFRS'],
    'dividends': ['jppfs_cor:CashDividendsPaidFinCF', 'jpigp_cor:DividendsPaidFinCFIFRS'],
}
YAHOO = {
    'revenue': ['Total Revenue', 'Operating Revenue'], 'gross_profit': ['Gross Profit'],
    'operating_income': ['Operating Income', 'EBIT'], 'net_income': ['Net Income', 'Net Income Common Stockholders'],
    'ocf': ['Operating Cash Flow'], 'capex': ['Capital Expenditure'], 'sbc': ['Stock Based Compensation'],
    'cash': ['Cash And Cash Equivalents', 'Cash Cash Equivalents And Short Term Investments'],
    'debt': ['Total Debt'], 'equity': ['Total Equity Gross Minority Interest', 'Stockholders Equity'],
    'total_assets': ['Total Assets'], 'total_liabilities': ['Total Liabilities Net Minority Interest'],
    'shares': ['Diluted Average Shares'], 'shares_outstanding': ['Ordinary Shares Number', 'Share Issued'],
    'dividends': ['Cash Dividends Paid', 'Common Stock Dividend Paid'], 'buybacks': ['Repurchase Of Capital Stock'],
    'cost_of_revenue': ['Cost Of Revenue'], 'rnd': ['Research And Development'],
    'sga': ['Selling General And Administration'], 'interest_expense': ['Interest Expense'],
    'pretax_income': ['Pretax Income'], 'income_tax': ['Tax Provision'], 'eps_diluted': ['Diluted EPS'],
    'd_and_a': ['Depreciation And Amortization', 'Reconciled Depreciation'], 'acquisitions': ['Purchase Of Business'],
    'short_term_investments': ['Other Short Term Investments'], 'receivables': ['Accounts Receivable', 'Receivables'],
    'inventory': ['Inventory'], 'current_assets': ['Current Assets'], 'ppe': ['Net PPE'], 'goodwill': ['Goodwill'],
    'intangibles': ['Other Intangible Assets'], 'payables': ['Accounts Payable'],
    'current_liabilities': ['Current Liabilities'], 'short_term_debt': ['Current Debt', 'Current Debt And Capital Lease Obligation'],
}


def _row(period, field, value, currency, source, url):
    if value is None or field not in FIELDS:
        return None
    value = float(value)
    if field in OUTFLOWS:
        value = abs(value)  # stored as positive outflows
    return (period, field, value, currency, source, url)


def _dedupe(rows):
    out = {}
    for r in rows:
        if r and (r[0], r[1]) not in out:
            out[(r[0], r[1])] = r
    return list(out.values())


# ---------- SEC companyfacts ----------

def sec(cik, fetch_json=None):
    from ..filing_financials import fetch_json as cached
    fetch_json = fetch_json or cached
    data = fetch_json(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json', str(cik))
    facts = {**data.get('facts', {}).get('us-gaap', {}), **{k: v for k, v in data.get('facts', {}).get('ifrs-full', {}).items()}}
    url = f'https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(cik)}'
    forms = {'10-K', '10-K/A', '20-F', '20-F/A', '40-F', '40-F/A'}
    annual_ends = set()
    rows = []
    taxonomy = dict(US_GAAP)
    for field, names in IFRS.items():
        taxonomy[field] = taxonomy.get(field, []) + names
    for field in FIELDS:
        taken = set()  # per period, the first tag in priority order wins (issuers switch tags over time)
        for tag in taxonomy.get(field, []):
            units = facts.get(tag, {}).get('units', {})
            picked = {}
            for unit, values in units.items():
                if field in ('shares', 'shares_outstanding'):
                    if unit != 'shares':
                        continue
                elif field == 'eps_diluted':
                    if not unit.endswith('/shares'):
                        continue
                elif len(unit) != 3:
                    continue
                for v in values:
                    if v.get('form') not in forms:
                        continue
                    if field in FLOWS or (field == 'shares' and v.get('start')):
                        if not v.get('start'):
                            continue
                        days = (date.fromisoformat(v['end']) - date.fromisoformat(v['start'])).days
                        if not 330 <= days <= 380:
                            continue
                        annual_ends.add(v['end'])
                    prior = picked.get(v['end'])
                    if prior is None or v.get('filed', '') > prior[0].get('filed', ''):
                        picked[v['end']] = (v, unit)
            for end, (v, unit) in picked.items():
                if end not in taken:
                    taken.add(end)
                    rows.append(_row(end, field, v['val'], None if field.startswith('shares') else unit.split('/')[0], 'sec', url))
    rows = [r for r in rows if r]
    # Balance-sheet instants exist for quarter ends too; keep only fiscal-year ends.
    return _dedupe([r for r in rows if r[1] in FLOWS or r[0] in annual_ends or not annual_ends])


def sec_quarterly(cik, fetch_json=None, quarters=20):
    """Three-month figures from 10-Q/10-K XBRL; Q4 = fiscal year minus the three reported quarters.
    Balance-sheet items at each quarter end."""
    from ..filing_financials import fetch_json as cached
    fetch_json = fetch_json or cached
    data = fetch_json(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json', str(cik))
    facts = {**data.get('facts', {}).get('us-gaap', {}), **data.get('facts', {}).get('ifrs-full', {})}
    url = f'https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(cik)}&type=10-Q'
    forms = {'10-Q', '10-Q/A', '10-K', '10-K/A', '20-F', '40-F', '6-K'}
    taxonomy = dict(US_GAAP)
    for field, names in IFRS.items():
        taxonomy[field] = taxonomy.get(field, []) + names
    out = {}
    for field in FIELDS:
        quarter, annual, instant, cumulative = {}, {}, {}, {}
        for tag in taxonomy.get(field, []):
            for unit, values in facts.get(tag, {}).get('units', {}).items():
                if field.startswith('shares'):
                    if unit != 'shares':
                        continue
                elif field == 'eps_diluted':
                    if not unit.endswith('/shares'):
                        continue
                elif len(unit) != 3:
                    continue
                currency = None if field.startswith('shares') else unit.split('/')[0]
                for v in values:
                    if v.get('form') not in forms:
                        continue
                    if v.get('start'):
                        days = (date.fromisoformat(v['end']) - date.fromisoformat(v['start'])).days
                        if 330 <= days <= 380:
                            bucket, key = annual, v['end']
                        elif 80 <= days <= 290:
                            bucket, key = cumulative, (v['start'], v['end'])  # quarter or year-to-date
                        else:
                            continue
                        prior = bucket.get(key)
                        if prior and (prior[4] != tag or prior[3] >= v.get('filed', '')):
                            continue  # an earlier tag, or a later filing, already supplied this period
                        bucket[key] = (v['val'], currency, v['start'], v.get('filed', ''), tag)
                    elif field not in FLOWS:
                        if v['end'] in instant and instant[v['end']][4] != tag:
                            continue
                        if v['end'] not in instant or v.get('filed', '') > instant[v['end']][3]:
                            instant[v['end']] = (v['val'], currency, None, v.get('filed', ''), tag)
        # Three-month values: reported directly, or the difference between consecutive year-to-date figures
        # (10-Q cash flow statements are year-to-date).
        by_start = {}
        for (start, end), item in cumulative.items():
            by_start.setdefault(start, []).append((end, item))
        for start, items in by_start.items():
            items.sort()
            previous = None
            for end, item in items:
                days = (date.fromisoformat(end) - date.fromisoformat(start)).days
                if 80 <= days <= 100:
                    quarter.setdefault(end, (item[0], item[1], start, item[3], item[4]))
                elif previous and field not in ('eps_diluted', 'shares') and previous[1][1] == item[1]:
                    quarter.setdefault(end, (item[0] - previous[1][0], item[1], previous[0], item[3], 'derived from year-to-date'))
                previous = (end, item)
        # Q4 is not filed separately: fiscal year minus the three quarters inside it.
        if field in FLOWS and field not in ('eps_diluted', 'shares'):
            for end, (val, currency, start, _, tag) in annual.items():
                if end in quarter:
                    continue
                inside = [q for q, item in quarter.items() if start < q < end and item[1] == currency]
                if len(inside) == 3:
                    quarter[end] = (val - sum(quarter[q][0] for q in inside), currency, None, '', 'derived Q4')
        for end, (val, currency, *_rest) in {**quarter, **instant}.items():
            row = _row(end, field, val, currency, 'sec', url)
            if row:
                out[(end, field)] = row
    ends = sorted({k[0] for k in out})[-quarters:]
    return [r for k, r in out.items() if k[0] in ends]


def yahoo_quarterly(symbol, factory=None):
    if factory is None:
        import yfinance
        factory = yfinance.Ticker
    stock = factory(symbol)
    currency = (stock.get_info() or {}).get('financialCurrency')
    rows = []
    for frame in (stock.quarterly_income_stmt, stock.quarterly_balance_sheet, stock.quarterly_cashflow):
        if frame is None or getattr(frame, 'empty', True):
            continue
        for field, labels in YAHOO.items():
            label = next((l for l in labels if l in frame.index), None)
            if not label:
                continue
            for column in frame.columns:
                value = frame.loc[label, column]
                if value == value:
                    rows.append(_row(str(column)[:10], field, value, currency, 'yahoo', f'https://finance.yahoo.com/quote/{symbol}/financials'))
    return _dedupe([r for r in rows if r])


def prices(symbol, years=5, factory=None):
    """Daily closes (raw and dividend/split adjusted) and volume, five years back."""
    if factory is None:
        import yfinance
        factory = yfinance.Ticker
    stock = factory(symbol)
    frame = stock.history(period=f'{years}y', auto_adjust=False)
    currency = (stock.get_info() or {}).get('currency')
    out = []
    for day, row in frame.iterrows():
        close = row.get('Close')
        if close == close and close:
            adj = row.get('Adj Close', close)
            out.append((str(day)[:10], float(close), float(adj if adj == adj else close), float(row.get('Volume') or 0), currency))
    return out


# ---------- ESEF (filings.xbrl.org, free) ----------

def esef(lei, fetch=None, filings=3):
    fetch = fetch or (lambda u: app.fetch(u, 'EquityResearch financials'))
    query = ('https://filings.xbrl.org/api/filings?filter=%5B%7B%22name%22%3A%22entity.identifier%22%2C%22op%22%3A'
             f'%22eq%22%2C%22val%22%3A%22{lei}%22%7D%5D&sort=-period_end&page%5Bsize%5D={filings}')
    rows = []
    for f in json.loads(fetch(query)).get('data') or []:
        a = f['attributes']
        if not a.get('json_url'):
            continue
        url = 'https://filings.xbrl.org' + a['json_url']
        facts = json.loads(fetch(url)).get('facts', {})
        rows += esef_rows(facts, a.get('period_end'), 'https://filings.xbrl.org' + (a.get('viewer_url') or a['json_url']))
    return _dedupe(rows)


def esef_rows(facts, fy_end, url):
    by_concept = {}
    for fact in facts.values():
        dims = fact.get('dimensions', {})
        if set(dims) - {'concept', 'period', 'unit', 'entity'}:
            continue  # only undimensioned (consolidated total) facts
        by_concept.setdefault(dims.get('concept', '').split(':')[-1], []).append(fact)
    rows = []
    for field, names in IFRS.items():
        for name in names:
            found = by_concept.get(name)
            if not found:
                continue
            for fact in found:
                dims = fact['dimensions']
                period = dims.get('period', '')
                unit = (dims.get('unit') or '').split(':')[-1]
                if '/' in period:
                    start, end = period.split('/')
                    days = (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days
                    if not 330 <= days <= 380:
                        continue
                    end_day = date.fromisoformat(end[:10]) - timedelta(days=1)  # xBRL-JSON end is exclusive
                elif field not in FLOWS:
                    end_day = date.fromisoformat(period[:10]) - timedelta(days=1)
                else:
                    continue
                try:
                    value = float(fact['value'])
                except (TypeError, ValueError):
                    continue
                rows.append(_row(end_day.isoformat(), field, value, None if field == 'shares' else unit, 'esef', url))
            break
    return [r for r in rows if r]


# ---------- EDINET (needs free EDINET_API_KEY) ----------

def edinet_index(days=430, fetch=None):
    """Annual securities reports (docTypeCode 120) by EDINET code, from cached daily document lists."""
    key = os.environ.get('EDINET_API_KEY')
    if not key:
        return None
    from .identity import CACHE
    folder = CACHE / 'edinet_days'
    folder.mkdir(parents=True, exist_ok=True)
    fetch = fetch or (lambda u: app.fetch(u, 'EquityResearch financials'))
    latest = {}
    today = date.today()
    for n in range(days):
        day = (today - timedelta(days=n)).isoformat()
        path = folder / f'{day}.json'
        if path.exists() and n > 2:
            data = json.loads(path.read_text())
        else:
            try:
                data = json.loads(fetch(f'https://api.edinet-fsa.go.jp/api/v2/documents.json?date={day}&type=2&Subscription-Key={key}'))
            except Exception:
                continue
            path.write_text(json.dumps(data))
        for doc in data.get('results') or []:
            if doc.get('docTypeCode') == '120' and doc.get('edinetCode') and doc.get('csvFlag') == '1':
                if doc['edinetCode'] not in latest:
                    latest[doc['edinetCode']] = doc
    return latest


def edinet(edinet_code, index, fetch=None):
    key = os.environ.get('EDINET_API_KEY')
    doc = (index or {}).get(edinet_code)
    if not key or not doc:
        return []
    fetch = fetch or (lambda u: app.fetch(u, 'EquityResearch financials'))
    url = f"https://api.edinet-fsa.go.jp/api/v2/documents/{doc['docID']}?type=5&Subscription-Key={key}"
    raw = fetch(url)
    rows = []
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for name in z.namelist():
            if name.endswith('.csv') and 'jpcrp' in name:
                rows += edinet_rows(z.read(name).decode('utf-16', errors='replace'), doc.get('periodEnd'),
                                    f"https://disclosure2.edinet-fsa.go.jp/WZEK0040.aspx?{doc['docID']}")
    return _dedupe(rows)


def edinet_rows(text, fy_end, url):
    """EDINET XBRL-to-CSV rows (tab separated: element, name, context, relative year, ..., unit, value)."""
    if not fy_end:
        return []
    rank = {tag: (field, i) for field, tags in JPPFS.items() for i, tag in enumerate(tags)}
    end = date.fromisoformat(fy_end)
    prior = date(end.year - 1, end.month, min(end.day, 28 if end.month == 2 else end.day))
    best = {}
    reader = csv.reader(io.StringIO(text), delimiter='\t')
    next(reader, None)
    for r in reader:
        if len(r) < 9 or r[0] not in rank:
            continue
        element, context, relative, value = r[0], r[2], r[3], r[8]
        if 'NonConsolidated' in context or relative not in ('当期', '当期末', '前期', '前期末'):
            continue
        try:
            number = float(value)
        except ValueError:
            continue
        field, order = rank[element]
        period = (end if relative.startswith('当期') else prior).isoformat()
        if (period, field) not in best or order < best[(period, field)][0]:
            best[(period, field)] = (order, _row(period, field, number, 'JPY', 'edinet', url))
    return [v[1] for v in best.values() if v[1]]


# ---------- OpenDART (needs free OPENDART_API_KEY) ----------

def dart(corp_code, years=3, fetch=None):
    key = os.environ.get('OPENDART_API_KEY')
    if not key or not corp_code:
        return []
    fetch = fetch or (lambda u: app.fetch(u, 'EquityResearch financials'))
    rows = []
    for year in range(date.today().year - 1, date.today().year - 1 - years, -1):
        url = (f'https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json?crtfc_key={key}&corp_code={corp_code}'
               f'&bsns_year={year}&reprt_code=11011&fs_div=CFS')
        data = json.loads(fetch(url))
        if data.get('status') != '000':
            continue
        rows += dart_rows(data.get('list') or [], year, url.replace(key, 'KEY'))
    return _dedupe(rows)


def dart_rows(items, year, url):
    wanted = {}
    for field, names in IFRS.items():
        for rank, name in enumerate(names):
            wanted.setdefault('ifrs-full_' + name, (field, rank))
    wanted.setdefault('dart_OperatingIncomeLoss', ('operating_income', 5))
    best = {}
    for item in items:
        hit = wanted.get(item.get('account_id'))
        if not hit:
            continue
        field, rank = hit
        for column, offset in (('thstrm_amount', 0), ('frmtrm_amount', 1)):
            try:
                value = float(str(item.get(column) or '').replace(',', ''))
            except ValueError:
                continue
            period = f'{year - offset}-12-31'
            if (period, field) not in best or rank < best[(period, field)][0]:
                best[(period, field)] = (rank, _row(period, field, value, item.get('currency') or 'KRW', 'dart', url))
    return [v[1] for v in best.values() if v[1]]


# ---------- Yahoo (fallback and cross-check) ----------

def yahoo(symbol, factory=None):
    if factory is None:
        import yfinance
        factory = yfinance.Ticker
    stock = factory(symbol)
    currency = (stock.get_info() or {}).get('financialCurrency')
    rows = []
    for frame in (stock.income_stmt, stock.balance_sheet, stock.cashflow):
        if frame is None or getattr(frame, 'empty', True):
            continue
        for field, labels in YAHOO.items():
            label = next((l for l in labels if l in frame.index), None)
            if not label:
                continue
            for column in frame.columns:
                value = frame.loc[label, column]
                if value != value:  # NaN
                    continue
                rows.append(_row(str(column)[:10], field, value, currency, 'yahoo', f'https://finance.yahoo.com/quote/{symbol}/financials'))
    return _dedupe([r for r in rows if r])


# ---------- PDF annual report extraction (AI maps lines; code checks every number) ----------

PDF_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['currency', 'multiplier', 'periods'],
              'properties': {
                  'currency': {'type': 'string'}, 'multiplier': {'type': 'number'},
                  'periods': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                              'required': ['period_end', 'values'], 'properties': {
                                  'period_end': {'type': 'string'},
                                  'values': {'type': 'object', 'additionalProperties': False,
                                             'properties': {f: {'type': 'string'} for f in FIELDS}}}}}}}
PDF_SYSTEM = (
    'You read the primary financial statements in an annual report and copy numbers into a fixed schema. '
    'Copy each number exactly as printed (keep commas, brackets for negatives), for the consolidated statements, '
    'for the current and prior year. currency: ISO code of the presentation currency (watch for reports in USD '
    'by non-US companies). multiplier: 1, 1000 or 1000000 as stated in the statement headings ("$000" = 1000). '
    'period_end: YYYY-MM-DD. Fields: revenue, gross_profit, operating_income (EBIT / operating profit), '
    'net_income (profit for the year), ocf (net cash from operating activities), capex (payments for property, '
    'plant and equipment), sbc (share-based payments expense), cash (cash and cash equivalents), debt (total '
    'borrowings), equity (total equity), total_assets, total_liabilities, shares (weighted average diluted shares, '
    'as printed), dividends (dividends paid), buybacks (payments for share buy-backs). Leave a field out when the '
    'statements do not show it. Never compute or estimate.')
STATEMENT_WORDS = re.compile(r'statement of (financial position|profit or loss|comprehensive income|cash flows)|'
                             r'balance sheet|income statement|cash flow statement|consolidated statement', re.I)


def annual_report_text(db, ticker, limit=60000):
    """Text of the latest stored annual report, statement pages first."""
    from ..improvement import issuer
    docs = db.execute("""SELECT d.id, d.title, d.url, d.published_at FROM disclosures d WHERE d.issuer_id=?
        AND (d.doc_type='annual' OR d.title LIKE '%annual report%' OR d.title LIKE '%Appendix 4E%'
             OR d.title LIKE '%annual financial%' OR d.title LIKE '%financial statements%')
        ORDER BY coalesce(d.published_at, d.created_at) DESC LIMIT 1""", (issuer(ticker),)).fetchall()
    if not docs:
        return None, None
    doc = docs[0]
    chunks = [r['content'] for r in db.execute('SELECT content FROM disclosure_chunks WHERE document_id=? ORDER BY ordinal', (doc['id'],))]
    scored = sorted(range(len(chunks)), key=lambda i: -len(STATEMENT_WORDS.findall(chunks[i])))
    picked, size = [], 0
    for i in scored:
        if not STATEMENT_WORDS.search(chunks[i]) or size > limit:
            continue
        picked.append(i)
        size += len(chunks[i])
    text = '\n\n'.join(chunks[i] for i in sorted(picked))
    return (text or None), dict(doc)


def _parse_printed(text):
    t = text.strip().replace('−', '-')
    negative = t.startswith('(') and t.endswith(')') or t.startswith('-')
    digits = re.sub(r'[^0-9.]', '', t)
    if not digits or digits == '.':
        return None
    value = float(digits)
    return -value if negative else value


def pdf(db, ticker, complete=None):
    text, doc = annual_report_text(db, ticker)
    if not text:
        return [], 'no stored annual report'
    complete = complete or llm.complete
    result = complete({'model': store.model('extract'), 'system': PDF_SYSTEM, 'max_tokens': 4000,
                       'messages': [{'role': 'user', 'content': f"Annual report: {doc['title']}\n\n{text}"}],
                       'json_schema': PDF_SCHEMA})
    from ..model_json import parse
    data, _ = parse(result.text)
    multiplier = data.get('multiplier') if data.get('multiplier') in (1, 1000, 1000000) else None
    if not multiplier:
        return [], 'unclear multiplier'
    haystack = re.sub(r'\s+', ' ', text)
    rows, missing = [], []
    for period in data.get('periods') or []:
        try:
            date.fromisoformat(period.get('period_end', ''))
        except ValueError:
            continue
        for field, printed in (period.get('values') or {}).items():
            number = _parse_printed(str(printed))
            core = str(printed).strip('()- −')
            if number is None or core not in haystack:
                missing.append(f'{field}={printed}')
                continue  # a number not in the source text is never stored
            scale = 1 if field == 'shares' and multiplier != 1 and number > 1e5 else multiplier
            rows.append(_row(period['period_end'], field, number * scale, data.get('currency'), 'pdf', doc['url']))
    note = f"{len(missing)} numbers not found in text: {', '.join(missing[:6])}" if missing else ''
    return [r for r in rows if r], note


# ---------- orchestration and checks ----------

def best(db, ticker):
    """{period_end: {field: (value, currency, source)}} using the source priority."""
    out = {}
    rows = db.execute('SELECT period_end, field, value, currency, source FROM pl_financials WHERE ticker=?', (ticker,)).fetchall()
    rank = {s: i for i, s in enumerate(PRIORITY)}
    for r in sorted(rows, key=lambda r: rank.get(r['source'], 99)):
        out.setdefault(r['period_end'], {}).setdefault(r['field'], (r['value'], r['currency'], r['source']))
    return dict(sorted(out.items()))


def checks(db, ticker):
    problems = []
    rows = db.execute('SELECT period_end, field, value, currency, source FROM pl_financials WHERE ticker=?', (ticker,)).fetchall()
    by = {}
    for r in rows:
        by.setdefault(r['source'], {}).setdefault(r['period_end'], {})[r['field']] = (r['value'], r['currency'])
    primary = next((s for s in PRIORITY if s in by), None)
    if not primary:
        return None, ['no financial data']
    for period in sorted(by[primary])[-CHECK_PERIODS:]:
        values = by[primary][period]
        a, l, e = (values.get(k, (None,))[0] for k in ('total_assets', 'total_liabilities', 'equity'))
        temp = values.get('temporary_equity', (0,))[0] or 0
        if a and l is not None and e is not None and abs(a - (l + e + temp)) / abs(a) > TOLERANCE:
            problems.append(f'{period}: assets {a:,.0f} != liabilities + equity{" + temporary equity" if temp else ""} {l + e + temp:,.0f}')
    if primary != 'yahoo' and 'yahoo' in by:
        for period, values in by[primary].items():
            # Yahoo labels periods by end date; allow a few days of difference.
            other = next((v for p, v in by['yahoo'].items() if abs((date.fromisoformat(p) - date.fromisoformat(period)).days) <= 7), None)
            if not other:
                continue
            for field in ('revenue', 'net_income', 'total_assets'):
                if field in values and field in other and values[field][1] == other[field][1]:
                    x, y = values[field][0], other[field][0]
                    if abs(x) > 0 and abs(x - y) / abs(x) > TOLERANCE:
                        problems.append(f'{period} {field}: {primary} {x:,.0f} vs Yahoo {y:,.0f}')
    return primary, problems


def fetch_company(db, ticker, ident, complete=None, edinet_idx=None, factory=None):
    collected, notes = {}, []
    market = ident.get('market')
    try:
        if ident.get('cik'):
            collected['sec'] = sec(ident['cik'])
        elif market == 'EU' and ident.get('lei'):
            collected['esef'] = esef(ident['lei'])
        elif market == 'JP' and ident.get('edinet') and edinet_idx:
            collected['edinet'] = edinet(ident['edinet'], edinet_idx)
        elif market == 'KR' and ident.get('dart'):
            collected['dart'] = dart(ident['dart'])
    except Exception as exc:
        notes.append(f'regulator data failed: {str(exc)[:160]}')
    try:
        collected['yahoo'] = yahoo(ticker, factory)
    except Exception as exc:
        notes.append(f'Yahoo failed: {str(exc)[:160]}')
    regulator = any(collected.get(s) for s in ('sec', 'esef', 'edinet', 'dart'))
    if not regulator and market in ('CA', 'HK', 'AU', 'US', 'EU', 'OTHER', 'NZ', 'JP', 'KR'):
        try:
            collected['pdf'], note = pdf(db, ticker, complete)
            if note:
                notes.append('PDF: ' + note)
        except llm.LLMError as exc:
            if store.limit_error(exc):
                raise store.Stop(str(exc)) from exc
            notes.append(f'PDF extraction failed: {exc}')
    quarterly = []
    try:
        quarterly = sec_quarterly(ident['cik']) if ident.get('cik') else []
    except Exception as exc:
        notes.append(f'SEC quarterly failed: {str(exc)[:120]}')
    if not quarterly:
        try:
            quarterly = yahoo_quarterly(ticker, factory)
        except Exception as exc:
            notes.append(f'Yahoo quarterly failed: {str(exc)[:120]}')
    try:
        daily = prices(ticker, factory=factory)
    except Exception as exc:
        daily = []
        notes.append(f'prices failed: {str(exc)[:120]}')
    stamp = store.now()
    with db:
        db.execute('DELETE FROM pl_quarterly WHERE ticker=?', (ticker,))
        for r in quarterly:
            db.execute('INSERT OR REPLACE INTO pl_quarterly VALUES(?,?,?,?,?,?,?,?)', (ticker, *r[:5], r[5], stamp))
        if daily:
            db.execute('DELETE FROM pl_prices WHERE ticker=?', (ticker,))
            db.executemany('INSERT OR REPLACE INTO pl_prices VALUES(?,?,?,?,?,?)', [(ticker, *d) for d in daily])
    with db:
        db.execute('DELETE FROM pl_financials WHERE ticker=?', (ticker,))
        for source, rows in collected.items():
            for r in rows or []:
                db.execute('INSERT OR REPLACE INTO pl_financials VALUES(?,?,?,?,?,?,?,?)', (ticker, *r[:5], r[5], stamp))
    primary, problems = checks(db, ticker)
    status = 'no_data' if primary is None else 'needs_review' if problems else 'ok'
    with db:
        db.execute('INSERT OR REPLACE INTO pl_fin_status VALUES(?,?,?,?,?)',
                   (ticker, status, primary, json.dumps({'problems': problems, 'notes': notes}), stamp))
    return status, primary, problems + notes


def run(db, tickers=None, complete=None, progress=print, refresh=False, max_age_days=30):
    tickers = tickers or store.survivors(db)
    if not refresh:
        fresh = {r[0] for r in db.execute('SELECT ticker FROM pl_fin_status WHERE updated_at>?',
                                           ((date.today() - timedelta(days=max_age_days)).isoformat(),))}
        tickers = [t for t in tickers if t not in fresh]
    markets = {store.identity(db, t).get('market') for t in tickers}
    edinet_idx = None
    if 'JP' in markets:
        try:
            edinet_idx = edinet_index()
        except Exception as exc:
            progress(f'EDINET index unavailable: {exc}')
    for t in tickers:
        status, primary, notes = fetch_company(db, t, store.identity(db, t), complete, edinet_idx)
        store.log(db, 'financials', t, status, '; '.join(notes))
        progress(f'{t}: financials {status} ({primary or "none"})' + (f' · {notes[0]}' if notes else ''))
    return len(tickers)
