"""Calculate valuation from agent-selected operating assumptions, never prose math."""
from datetime import date
import math


def number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(label+' must be a finite number')
    return value


def periods(as_of,years=5):
    if isinstance(years,bool) or not isinstance(years,int) or not 5<=years<=10:
        raise ValueError('Forecast horizon must be five to ten years')
    cutoff=date.fromisoformat(as_of)
    first=cutoff.year+(cutoff.month==12 and cutoff.day==31)
    result=[]
    for index in range(years):
        year=first+index
        end=date(year,12,31)
        days=(date(year+1,1,1)-date(year,1,1)).days
        fraction=(end-cutoff).days/days if index==0 and year==cutoff.year else 1
        result.append(dict(year=year,period_years=fraction,
                           discount_years=(end-cutoff).days/365.25))
    return result


def values(obj, key, count=5):
    result=obj[key]
    if not isinstance(result,list) or len(result)!=count:
        raise ValueError(key+f' needs {count} annual values')
    return [number(x,key) for x in result]


def cases(snapshot, spec):
    timeline=spec['periods']
    count=len(timeline)
    if not 5<=count<=10:raise ValueError('Five to ten forecast periods required')
    if set(spec['cases'])!={'Bear','Base','Bull'}:raise ValueError('Bear, Base and Bull numerical assumptions are required')
    assumptions=spec.get('assumptions')
    if not isinstance(assumptions,list) or not assumptions:
        raise ValueError('An explicit assumption register is required')
    for item in assumptions:
        if not all(item.get(key) for key in ('parameter','units','rationale','uncertainty','falsifier')):
            raise ValueError('Assumptions need units, rationale, uncertainty and falsifiers')
        if not all(key in item for key in ('bear','base','bull')):
            raise ValueError('Assumption register must cover all three cases')
    output=[]
    for name in ('Bear','Base','Bull'):
        scenario=spec['cases'][name]
        discount=number(scenario['discount_rate'],'discount rate')
        terminal_growth=number(scenario['terminal_growth'],'terminal growth')
        if not -0.05<=terminal_growth<discount<=1:
            raise ValueError(f'{name} case: discount rate must exceed terminal growth (terminal_growth {terminal_growth:.3f}, '
                             f'discount_rate {discount:.3f}); terminal growth must be at least -0.05 and discount rate at most 1')
        tax=number(scenario['tax_rate'],'tax rate')
        if not 0<=tax<=.6:raise ValueError('Tax rate outside supported range')
        cogs=values(scenario,'cogs_ratio',count)
        opex=values(scenario,'annual_fixed_opex',count)
        da=values(scenario,'annual_depreciation',count)
        capex=values(scenario,'annual_capex',count)
        wc=values(scenario,'working_capital_ratio',count)
        opening=number(scenario['opening_working_capital'],'opening working capital')
        multiplier=number(scenario['share_count_multiplier'],'share count multiplier')
        claims=number(scenario['net_claims_adjustment'],'net claims adjustment')
        other=number(scenario['nonoperating_value'],'nonoperating value')
        if multiplier<1 or other<0:raise ValueError('Invalid dilution or nonoperating value')
        drivers=scenario['drivers']
        if not isinstance(drivers,list) or not drivers:raise ValueError('At least one operating revenue driver required')
        paths=[]
        for driver in drivers:
            if not driver.get('name'):raise ValueError('Every revenue driver needs a name')
            arrays={key:values(driver,key,count) for key in ('annual_market_units','incidence',
                'eligible_share','penetration','net_revenue_per_unit','approval_probability','economic_share')}
            for key,path in arrays.items():
                if any(x<0 for x in path):raise ValueError('Negative driver input: '+key)
                if key not in ('annual_market_units','net_revenue_per_unit') and any(x>1 for x in path):
                    raise ValueError('Probabilities and shares cannot exceed one: '+key)
            paths.append((driver['name'],driver.get('unit_definition',''),arrays))
        forecast=[];pv=0;previous=opening
        for i,period in enumerate(timeline):
            fraction=number(period['period_years'],'period fraction')
            time=number(period['discount_years'],'discount time')
            if not 0<fraction<=1 or time<=0 or (i and time<=timeline[i-1]['discount_years']):
                raise ValueError('Forecast periods must increase from cutoff')
            contributions=[];annual_sales=0
            for label,unit_definition,arrays in paths:
                market_units=arrays['annual_market_units'][i]*fraction
                incident=market_units*arrays['incidence'][i]
                eligible=incident*arrays['eligible_share'][i]
                served=eligible*arrays['penetration'][i]
                revenue=served*arrays['net_revenue_per_unit'][i]*arrays['approval_probability'][i]*arrays['economic_share'][i]
                annual_sales+=revenue/fraction
                contributions.append(dict(name=label,unit_definition=unit_definition,market_units=market_units,incident_units=incident,
                    eligible_units=eligible,served_units=served,net_revenue_per_unit=arrays['net_revenue_per_unit'][i],
                    approval_probability=arrays['approval_probability'][i],economic_share=arrays['economic_share'][i],revenue=revenue))
            if not 0<=cogs[i]<1 or min(opex[i],da[i],capex[i])<0 or not -.5<=wc[i]<=1:
                raise ValueError('Invalid operating expense, investment or working-capital assumption')
            revenue=annual_sales*fraction
            ebit=revenue*(1-cogs[i])-opex[i]*fraction
            nopat=ebit-max(ebit,0)*tax
            working_balance=annual_sales*wc[i]
            working=previous-working_balance
            cashflow=nopat+da[i]*fraction-capex[i]*fraction+working
            present=cashflow/(1+discount)**time
            forecast.append(dict(**period,revenue=revenue,annualized_revenue=annual_sales,
                cogs=revenue*cogs[i],fixed_opex=opex[i]*fraction,ebit=ebit,nopat=nopat,
                depreciation_amortization=da[i]*fraction,capex=capex[i]*fraction,
                working_capital_balance=working_balance,working_capital_cash_effect=working,
                fcff=cashflow,present_value=present,drivers=contributions))
            previous=working_balance;pv+=present
        end=forecast[-1];first=forecast[0]
        terminal=max(0,end['fcff']*(1+terminal_growth)/(discount-terminal_growth))
        terminal_pv=terminal/(1+discount)**end['discount_years']
        ev=pv+terminal_pv
        net_claims=snapshot['equity_bridge']+claims
        raw_equity=ev-net_claims+other
        equity=max(0,raw_equity)
        shares=snapshot['shares_outstanding']*multiplier
        per_share=equity/shares
        first_sales=first['annualized_revenue'];last_sales=end['annualized_revenue']
        cumulative=0;trough=0
        for row in forecast:
            cumulative+=row['fcff'];trough=min(trough,cumulative)
        span=end['year']-first['year']
        output.append(dict(case=name,status='illustrative',model='operating_drivers',
            forecast=forecast,discount_rate=discount,terminal_growth=terminal_growth,tax_rate=tax,
            starting_revenue=first_sales,starting_ebit_margin=first['ebit']/first['revenue'] if first['revenue'] else 0,
            revenue_growth=(last_sales/first_sales)**(1/span)-1 if first_sales and last_sales else 0,
            forecast_years=count,first_positive_fcff_year=next((row['year'] for row in forecast if row['fcff']>0),None),
            peak_cumulative_cash_deficit=-trough,
            indicative_funding_gap=max(0,-trough-snapshot.get('cash',0)),
            funding_gap_basis='Undiscounted cumulative operating FCFF deficit less reported cash; excludes debt maturities, interest, restricted cash and financing receipts. A liquidity diagnostic, not an additional DCF deduction.',
            forward_path=scenario.get('forward_path',{}),
            target_ebit_margin=end['ebit']/end['revenue'] if end['revenue'] else 0,
            depreciation_ratio=da[0]/first_sales if first_sales else 0,
            capex_ratio=end['capex']/end['revenue'] if end['revenue'] else 0,
            wc_cash_ratio=end['working_capital_cash_effect']/end['revenue'] if end['revenue'] else 0,
            terminal_value=terminal,terminal_share=terminal_pv/ev if ev>0 else None,
            enterprise_value=ev,net_claims=net_claims,nonoperating_value=other,
            raw_equity_value=raw_equity,equity_value=equity,valuation_shares=shares,
            share_count_multiplier=multiplier,value_per_share=per_share,
            upside=per_share/snapshot['price']-1))
    return output
