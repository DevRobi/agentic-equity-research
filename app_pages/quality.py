"""Quality screen: hand-picked quality businesses flagged below 10x FY FCF. Shown as a view inside Primary screeners."""
import io

import pandas as pd
import streamlit as st

from equity_research import demo, panic
from equity_research.ui_common import open_db

db, root = open_db()
st.write('Add businesses you already consider high quality, or import your Capital IQ quality screen. Flag companies when either Price/FY FCF or EV/FY FCF is strictly below 10×, with positive FCF.')
st.caption('FCF = operating cash flow − capital expenditure. Either multiple below 10× qualifies; zero or negative FCF does not qualify. Market cap and FCF must use the same currency and units. A low multiple is a research trigger; it does not establish quality or panic selling.')
list_label=st.radio('Quality list',['Manually curated','Capital IQ screener'],horizontal=True)
list_kind='manual' if list_label=='Manually curated' else 'capital_iq'
if demo.ENABLED:demo.note(demo.NO_REFRESH+' Multiples are evaluated as of the snapshot date.')
if list_kind=='manual' and not demo.ENABLED:
    with st.expander('Add or refresh by ticker',expanded=False):
        with st.form('manual'):
            ticker=st.text_input('Ticker',placeholder='AAPL, 6479.T, 0700.HK',help='Use Yahoo Finance symbols, including the exchange suffix for non-US listings.')
            submit=st.form_submit_button('Add / refresh company')
        st.caption('Fetches market cap from Yahoo Finance; prefers SEC annual cash-flow facts or verified regulator filings, with a labeled Yahoo fallback. Re-enter a ticker to refresh it. Your Excel import remains available below.')
        if submit:
            try:
                from equity_research.quotes import add_or_update
                with st.spinner('Fetching company and annual cash flow…'):
                    saved=add_or_update(db,ticker)
                st.success(f"Saved {saved['name']} · {saved['currency']}")
                if saved.get('data_warning'):st.warning(saved['data_warning'])
            except Exception as exc:st.error(f'Could not update: {exc}')
if list_kind=='capital_iq' and not demo.ENABLED:
    with st.expander('Import Capital IQ Excel or CSV',expanded=False):
        st.write('Use one row per company. Export company ID, name, ticker, current market cap, latest reported FY FCF, FY end and market cap date. Choose a common reporting currency in Capital IQ, or map a currency column. Export numeric values rather than live Capital IQ formulas.')
        uploaded=st.file_uploader('Quality-screen export',type=['xlsx','csv'])
        if uploaded:
            try:
                if uploaded.name.lower().endswith('.xlsx'):
                    book=pd.ExcelFile(io.BytesIO(uploaded.getvalue()),engine='openpyxl')
                    sheet=st.selectbox('Worksheet',book.sheet_names)
                    header=st.number_input('Header row (1-based)',min_value=1,value=1)
                    frame=pd.read_excel(book,sheet_name=sheet,header=int(header)-1)
                else:frame=pd.read_csv(io.BytesIO(uploaded.getvalue()))
                frame=frame.dropna(how='all');frame.columns=frame.columns.astype(str)
                st.dataframe(frame.head(10),hide_index=True)
                st.caption('Map the exported columns. Missing financial columns are allowed for a name-only list and will appear as Needs data.')
                mapping={};options=['— not supplied —']+list(frame.columns)
                for i,field in enumerate(panic.FIELDS+['enterprise_value']):
                    default=options.index(field) if field in options else 0
                    mapping[field]=st.selectbox(field,options,index=default,key='map_'+field)
                scale=st.selectbox('Units for both market cap and FCF',['Millions','Thousands','Units'])
                fallback=st.text_input('Common currency if no currency column',value='USD')
                confirmed=st.checkbox('These are my quality candidates; FCF is latest reported FY (not LTM/forecast), and both amounts use the same currency and units.')
                if st.button('Import / update watchlist',disabled=not confirmed):
                    rows=[]
                    for idx,source in frame.iterrows():
                        values={key:(source[column] if column!=options[0] and pd.notna(source[column]) else '') for key,column in mapping.items()}
                        if not values['currency']:values['currency']=fallback
                        try:rows.append(panic.normalize(values,{'Millions':1e6,'Thousands':1e3,'Units':1}[scale]))
                        except (ValueError,TypeError) as exc:raise ValueError(f'Row {idx+2}: {exc}') from exc
                    count=panic.save(db,rows,list_kind);st.success(f'Saved {count} companies. Matching company IDs were updated.')
            except Exception as exc:st.error(f'Import could not be completed: {exc}')
if st.button('Refresh selected list',disabled=demo.ENABLED or not panic.load(db,list_kind),help='Fetch fresh Yahoo Finance market caps, latest annual filing cash flows and FX quotes for every saved ticker.'):
    from equity_research.quotes import refresh_all
    progress=st.progress(0,text='Starting refresh…')
    outcomes=refresh_all(db,list_kind=list_kind,on_progress=lambda done,total,result:progress.progress(done/total,text=f"{done}/{total} · {result['ticker']}"))
    progress.empty()
    updated=sum(r['status']=='updated' for r in outcomes)
    st.success(f'Refreshed {updated} of {len(outcomes)} companies.')
    for result in outcomes:
        if result['status']=='failed':st.warning(f"{result['ticker']}: {result['detail']}")
rows=[panic.evaluate(r,demo.as_of()) for r in panic.load(db,list_kind)]
a,b,c=st.columns(3)
a.metric('Quality universe',len(rows));b.metric('Below 10×',sum(r['status']=='Below 10×' for r in rows));c.metric('Needs data',sum(r['status']=='Needs data' for r in rows))
if rows:
    only=st.checkbox('Show only below 10×',value=False)
    visible=[r for r in rows if not only or r['status']=='Below 10×']
    table=pd.DataFrame(visible)
    if not table.empty:
        table['min_multiple']=table.reindex(columns=['multiple','ev_fcf']).min(axis=1,skipna=True)
        table=table.sort_values('min_multiple',na_position='last',kind='stable')
        display=table.copy()
        for key in ('multiple','ev_fcf'):
            display[key]=[panic.ratio_label(r,key) for r in table.to_dict('records')]
        st.dataframe(display.reindex(columns=['name','ticker','issuer_id','status','multiple','ev_fcf','currency','market_cap','fcf','threshold_market_cap','fy_end','price_date','notes']),hide_index=True,width="stretch",column_config={'ev_fcf':st.column_config.TextColumn('EV / FY FCF'),'multiple':st.column_config.TextColumn('Price / FY FCF'),'market_cap':st.column_config.NumberColumn('Market cap (units)',format='%.0f'),'fcf':st.column_config.NumberColumn('FY FCF (units)',format='%.0f'),'threshold_market_cap':st.column_config.NumberColumn('10× FCF market cap',format='%.0f')})
        st.download_button('Download results CSV',table.to_csv(index=False),'quality_screen.csv','text/csv')
    else:st.info('No companies currently meet the filter.')
    with st.expander('How the multiples are calculated'):
        st.write('Market cap ÷ (latest reported annual operating cash flow − cash capital expenditure). This is reported FY FCF, not adjusted FCF, earnings or a forecast. High multiples can result from heavy investment or one-off cash payments. EV/FCF uses Yahoo enterprise value for same-currency listings; cross-currency listings use market cap plus debt minus cash/short-term investments, converted separately to the FCF currency (a simplified EV excluding preferred equity and noncontrolling interests) and the same reported FCF denominator. This is not EV/unlevered FCF; operating cash flow can include interest payments. Provider EV may reflect lagged balance-sheet inputs.')
        selected=st.selectbox('Company calculation',[r['issuer_id'] for r in rows],format_func=lambda key:next(r['name'] for r in rows if r['issuer_id']==key))
        detail=next(r for r in rows if r['issuer_id']==selected)
        st.json({k:detail.get(k) for k in ('ticker','data_source','financial_source','financial_note','filing_date','accession','accounting_basis','capex_components','valuation_method','fy_end','price_date','retrieved_at','ev_components','native_enterprise_value','enterprise_value','enterprise_value_source','enterprise_value_date','ev_fcf','native_market_cap','quote_currency','financial_currency','fx_rate','fx_date','fx_pair','market_cap','currency','ocf','capex','fcf','multiple','notes','source_url')})
    if list_kind=='manual' and not demo.ENABLED:
        with st.expander('Remove from manually curated list'):
            remove=st.selectbox('Company ID to remove',[r['issuer_id'] for r in rows])
            if st.button('Remove selected company'):
                panic.remove_manual(db,remove)
                st.rerun()
else:st.info('Add your first quality business or import a Capital IQ export above. No sample companies are mixed into your watchlist.')
st.caption('Refresh all companies, refresh a ticker or upload a new export to check the threshold again. Quotes may be delayed; continuous monitoring and push notifications are not connected.')
db.close()
