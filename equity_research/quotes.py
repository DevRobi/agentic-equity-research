"""Global quote and annual-cash-flow snapshots with explicit currency provenance."""
import re
from datetime import datetime, timezone, date
from . import panic

MINOR_CURRENCIES={'GBp':'GBP','GBX':'GBP','ZAc':'ZAR','ILA':'ILS'}

def exchange_rate(source,target,factory):
    if source==target:return 1.0,None,None
    for pair,invert in ((source+target+'=X',False),(target+source+'=X',True)):
        try:
            history=factory(pair).history(period='5d',auto_adjust=False,timeout=15)
            values=history['Close'].dropna()
            if values.empty:continue
            value=float(values.iloc[-1]);day=str(values.index[-1])[:10]
            if value<=0 or (date.today()-date.fromisoformat(day)).days>7:continue
            return (1/value if invert else value),day,pair
        except Exception:continue
    raise ValueError(f'No recent FX quote for {source}/{target}; no cross-currency multiple calculated')

def enterprise_value(info,target_currency,factory):
    """Align currencies before combining equity value with balance-sheet cash/debt."""
    quote=MINOR_CURRENCIES.get(info.get('currency'),info.get('currency'))
    balance_currency=info.get('financialCurrency')
    if not quote or not balance_currency:raise ValueError('EV currency unavailable')
    if quote==balance_currency:
        value=panic.number(info.get('enterpriseValue'))
        rate,_,_=exchange_rate(quote,target_currency,factory)
        return dict(enterprise_value=value*rate if value is not None else None,
                    enterprise_value_source='Yahoo Finance enterpriseValue (same-currency inputs)')
    cash=panic.number(info.get('totalCash'));debt=panic.number(info.get('totalDebt'))
    if cash is None or debt is None:raise ValueError('EV requires reported cash and debt for cross-currency listing')
    equity_rate,_,_=exchange_rate(quote,target_currency,factory)
    balance_rate,_,_=exchange_rate(balance_currency,target_currency,factory)
    equity=info['marketCap']*equity_rate;cash*=balance_rate;debt*=balance_rate
    return dict(enterprise_value=equity+debt-cash,
                enterprise_value_source='Calculated market cap + total debt − cash/short-term investments; currency-aligned simplified EV (excludes preferred equity and noncontrolling interests)',
                ev_components=dict(market_cap=equity,debt=debt,cash=cash,currency=target_currency,balance_currency=balance_currency))


def lookup(symbol, factory=None, financial_loader=None):
    live=factory is None
    symbol=symbol.strip().upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,24}',symbol):
        raise ValueError('Enter a ticker such as BAC, 6479.T or 0700.HK, including the exchange suffix.')
    if factory is None:
        import yfinance as yf
        factory=yf.Ticker
    stock=factory(symbol);info=stock.get_info()
    if info.get('quoteType')!='EQUITY' or not info.get('marketCap'):
        raise ValueError('No supported equity found. Check the ticker and exchange suffix.')
    quote_currency=MINOR_CURRENCIES.get(info.get('currency'),info.get('currency'))
    financial_currency=info.get('financialCurrency')
    stamp=info.get('regularMarketTime')
    industry=info.get('industry','')
    specialist=any(x in industry.lower() for x in ('banks','insurance','mortgage reit'))
    # Brokerage is an issuer classification, not a keyword in a customer description.
    # Exchanges such as MIAX mention broker-dealers as customers.
    if symbol in ('IBKR','SCHW','HOOD'):specialist=True
    row=dict(issuer_id='YF:'+symbol,name=info.get('longName') or info.get('shortName') or symbol,
        ticker=symbol,market_cap=info['marketCap'],fcf=None,currency=quote_currency or '',fy_end='',
        price_date=datetime.fromtimestamp(stamp,timezone.utc).date().isoformat() if stamp else '',
        native_market_cap=info['marketCap'],native_enterprise_value=panic.number(info.get('enterpriseValue')),
        enterprise_value=None,enterprise_value_source='Yahoo Finance enterpriseValue',enterprise_value_date=date.today().isoformat(),quote_currency=quote_currency,financial_currency=financial_currency,
        data_source='Yahoo Finance',source_url='https://finance.yahoo.com/quote/'+symbol+'/cash-flow/',
        retrieved_at=datetime.now(timezone.utc).isoformat(),industry=industry,
        valuation_method='Specialist financial company' if specialist else 'Reported annual OCF minus cash capex',
        data_warning='',specialist=specialist,ocf=None,capex=None,fx_rate=None,fx_date=None,fx_pair=None)
    if specialist:
        row['data_warning']='Standard P/FCF is not comparable for this financial business. Use earnings, tangible book and regulatory capital analysis.'
        return panic.normalize(row)
    try:
        financials=None;filing_error=''
        if financial_loader is None and live:
            from .filing_financials import lookup as financial_loader
        if financial_loader:
            try:financials=financial_loader(symbol)
            except Exception as exc:filing_error=str(exc)
        if financials:
            row.update(financials)
            financial_currency=financials['financial_currency']
            row['fcf']=None  # Set only after currency reconciliation succeeds.
            row['data_source']=financials['financial_source']+'; Yahoo market cap / FX'
        else:
            annual=stock.get_cashflow(freq='yearly')
            if annual.empty:raise ValueError('Annual cash-flow statement unavailable from provider')
            period=max(annual.columns);column=annual[period];row['fy_end']=str(period)[:10]
            row['ocf']=panic.number(column.get('OperatingCashFlow'))
            capex=panic.number(column.get('CapitalExpenditure'));row['capex']=abs(capex) if capex is not None else None
            row['financial_source']='Yahoo Finance fallback (not filing-verified)'
            row['financial_note']='Filing data unavailable'+(': '+filing_error if filing_error else ' for this listing')
        if row['ocf'] is None or row['capex'] is None:
            raise ValueError('Latest annual OCF or capex missing; missing capex is not assumed to be zero')
        if not quote_currency or not financial_currency:raise ValueError('Quote or statement currency unavailable')
        rate,fx_day,pair=exchange_rate(quote_currency,financial_currency,factory)
        row.update(market_cap=info['marketCap']*rate,currency=financial_currency,fx_rate=rate,fx_date=fx_day,fx_pair=pair,
                   fcf=row['ocf']-row['capex'])
        if row['ocf']>0 and row['capex']/row['ocf']>.5:
            row['data_warning']='Cash capex exceeds 50% of operating cash flow; reported FCF may differ materially from normalized earnings power.'
        try:row.update(enterprise_value(info,financial_currency,factory))
        except ValueError as exc:row['data_warning']+=' '+str(exc)
        reported=panic.number(column.get('FreeCashFlow')) if not financials else None
        if reported is not None and abs(reported-row['fcf'])>max(1,abs(row['fcf'])*.01):
            row['data_warning']+=' Provider FCF differs from OCF minus capex; review the source statement.'
    except Exception as exc:
        row['data_warning']=str(exc)
    if row.get('financial_note'):
        row['data_warning']+=' '+row['financial_note']
    return panic.normalize(row)


def add_or_update(db,symbol,factory=None,list_kind='manual'):
    row=lookup(symbol,factory)
    matches=[r for r in panic.load(db,list_kind) if r['ticker'].upper()==row['ticker']]
    if len(matches)>1:raise ValueError('Multiple entries share this ticker. Use the Excel import to update the correct company.')
    if matches:
        row['issuer_id']=matches[0]['issuer_id']
        if row['fcf'] is None and not row.get('specialist'):
            raise ValueError(row['data_warning']+'; previous snapshot retained')
    panic.save(db,[row],list_kind);return row


def refresh_all(db,factory=None,on_progress=None,list_kind='manual'):
    rows=panic.load(db,list_kind);outcomes=[]
    for i,old in enumerate(rows):
        try:
            if not old.get('ticker'):raise ValueError('Missing ticker; add the exchange-qualified ticker in the import')
            updated=add_or_update(db,old['ticker'],factory,list_kind)
            outcomes.append({'ticker':old['ticker'],'status':'updated','detail':updated.get('data_warning','')})
        except Exception as exc:
            outcomes.append({'ticker':old.get('ticker') or old['issuer_id'],'status':'failed','detail':str(exc)})
        if on_progress:on_progress(i+1,len(rows),outcomes[-1])
    return outcomes
