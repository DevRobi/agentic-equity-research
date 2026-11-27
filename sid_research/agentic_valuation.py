"""No-improvement valuation and dated shareholder-return arithmetic."""
from copy import deepcopy
from datetime import date
from . import autonomous_valuation,driver_dcf,valuation_checks


class ForecastReviewRequired(ValueError):
    """Give the autonomous repair loop the calculator's economic diagnostics."""
    def __init__(self,missing,calculated,currency):
        super().__init__(', '.join(missing)+' must explain why no positive cash flow is reached over ten years; current losses or missing forecasts alone are not sufficient')
        self.repair_context=dict(kind='forecast_economics_review',currency=currency,
            cases_missing_explanation=missing,
            instruction='The narrative and computed economics disagree. Review the actual computed revenue, costs and FCFF, driver units, cost scaling and adoption. Correct economically inconsistent assumptions, or retain a supported loss-making path and explicitly explain its economic cause in forward_path.no_positive_cash_flow_reason. Do not force profitability, invent reported facts, or merely claim positive cash flow when the calculator shows losses. Return only the JSON fields needing correction; unchanged fields are retained and the merged specification is recalculated.',
            calculated_cases=[dict(case=row['case'],first_positive_fcff_year=row['first_positive_fcff_year'],
                value_per_share=row['value_per_share'],indicative_funding_gap=row['indicative_funding_gap'],
                forecast=[{key:period[key] for key in ('year','revenue','cogs','fixed_opex','capex','working_capital_cash_effect','fcff')} for period in row['forecast']]) for row in calculated])


def validate_spec(value,market,notes,timeline,biomedical=False,require_forward_path=False,checks=None):
    value=autonomous_valuation.validate_spec(value,market,notes,timeline,biomedical)
    if checks is not None:
        # Value three ways, demand completeness, each risk once, multi-period margin calibration.
        valuation_checks.validate(value,market,timeline,checks.get('evidence'),checks.get('comparables_searched',True))
    if not value.get('failure_case') or not value.get('failure_basis'):
        raise ValueError('Provide a numerical failure_case and failure_basis for the No improvement counterfactual')
    failure=dict(cases={name:deepcopy(value['failure_case']) for name in ('Bear','Base','Bull')},
        assumptions=value.get('failure_assumptions',[]))
    normalized=autonomous_valuation.validate_spec(failure,market,notes,timeline,biomedical)
    value['failure_case']=normalized['cases']['Base'];value['failure_assumptions']=normalized['assumptions']
    returns=value.get('return_assumptions',{})
    if returns.get('exit_year') not in [p['year'] for p in timeline if 1.9<=p['discount_years']<=3.1]:
        raise ValueError('Choose an exit_year approximately two to three years after the information cutoff')
    if set(returns.get('cases',{}))!={'Bear','Base','Bull','No improvement'}:
        raise ValueError('Return assumptions must cover Bear, Base, Bull and No improvement')
    for case in returns['cases'].values():
        scales={'units':1,'thousands':1000,'millions':1000000}
        if case.get('money_unit') not in scales or case.get('dividend_unit') not in scales:
            raise ValueError('Return assumptions must declare money_unit and dividend_unit')
        for key in ('exit_net_claims','exit_nonoperating_value'):case[key]=driver_dcf.number(case[key],key)*scales[case['money_unit']]
        case['dividends_per_share']=[x*scales[case['dividend_unit']] for x in driver_dcf.values(case,'dividends_per_share',len(timeline))]
        case['money_unit']='units';case['dividend_unit']='units'
        if case.get('metric') not in ('revenue','ebit','fcff'):raise ValueError('Invalid exit valuation metric')
        for key in ('exit_multiple','exit_net_claims','exit_nonoperating_value','exit_share_multiplier'):
            driver_dcf.number(case[key],key)
        if case['exit_multiple']<0 or case['exit_nonoperating_value']<0 or case['exit_share_multiplier']<1:
            raise ValueError('Invalid exit multiple, nonoperating value or dilution')
        if min(driver_dcf.values(case,'dividends_per_share',len(timeline)))<0:raise ValueError('Dividend payments cannot be negative')
        if not case.get('basis') or not case.get('uncertainty'):raise ValueError('Return assumptions require basis and uncertainty')
    if require_forward_path:
        if len(timeline)!=10:raise ValueError('New agentic research requires ten explicit forecast periods')
        calculated=driver_dcf.cases(market,value)+[no_improvement(market,value)]
        missing=[]
        for row in calculated:
            path=row['forward_path']
            required=('mechanism','adoption_and_scale','margin_and_reinvestment','funding_and_dilution','competitive_and_duration','terminal_basis')
            if not isinstance(path,dict) or any(not isinstance(path.get(key),str) or not path[key].strip() for key in required):
                raise ValueError(row['case']+' requires a forward_path explaining improvement, scale, future margins, capital, financing and terminal economics')
            if row['first_positive_fcff_year'] is None and (not isinstance(path.get('no_positive_cash_flow_reason'),str) or not path['no_positive_cash_flow_reason'].strip()):
                missing.append(row['case'])
        if missing:raise ForecastReviewRequired(missing,calculated,market.get('currency'))
        value['schema_version']=3
    return value


def no_improvement(market,spec):
    failure=dict(periods=spec['periods'],cases={name:spec['failure_case'] for name in ('Bear','Base','Bull')},
        assumptions=spec['failure_assumptions'])
    case=driver_dcf.cases(market,failure)[1];case['case']='No improvement'
    case['basis']=spec['failure_basis']
    return case


def xirr(flows):
    start=date.fromisoformat(flows[0]['date'])
    dated=[((date.fromisoformat(f['date'])-start).days/365.25,f['amount']) for f in flows]
    if dated[0][1]>=0 or any(amount<0 for _,amount in dated[1:]):raise ValueError('IRR needs one initial purchase and nonnegative future cash flows')
    if not any(amount>0 for _,amount in dated[1:]):return -1.0
    def npv(rate):return sum(amount/(1+rate)**years for years,amount in dated)
    low=-.999999;high=1.0
    while npv(high)>0 and high<1e6:high*=2
    if npv(high)>0:return None
    for _ in range(160):
        mid=(low+high)/2
        if npv(mid)>0:low=mid
        else:high=mid
    return (low+high)/2


def returns(market,spec):
    cases=market['dcf']+[market['no_improvement_case']]
    end=spec['return_assumptions']['exit_year'];output=[]
    for case in cases:
        a=spec['return_assumptions']['cases'][case['case']]
        row=next(row for row in case['forecast'] if row['year']==end)
        ev=max(0,row[a['metric']]*a['exit_multiple'])
        equity=max(0,ev-a['exit_net_claims']+a['exit_nonoperating_value'])
        price=equity/(market['shares_outstanding']*a['exit_share_multiplier'])
        flows=[dict(date=market['as_of'],amount=-market['price'])]
        for i,period in enumerate(spec['periods']):
            if period['year']>end:break
            flows.append(dict(date=f"{period['year']}-12-31",amount=a['dividends_per_share'][i]+(price if period['year']==end else 0)))
        output.append(dict(case=case['case'],exit_year=end,exit_price=price,exit_enterprise_value=ev,
            annualized_irr=xirr(flows),cash_flows=flows,assumptions=a))
    return output
