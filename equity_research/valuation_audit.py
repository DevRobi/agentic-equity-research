"""Deterministic economics checks; sensitivities are not selected forecasts."""
from copy import deepcopy
from . import driver_dcf


def diagnostics(market,spec):
    calculated=driver_dcf.cases(market,spec)
    summary=[]
    for case in calculated:
        scenario=spec['cases'][case['case']]
        i=max(range(len(case['forecast'])),key=lambda i:case['forecast'][i]['annualized_revenue'])
        row=case['forecast'][i]
        ceiling=sum(d['annual_market_units'][i]*d['incidence'][i]*d['eligible_share'][i]*d['net_revenue_per_unit'][i]*d['approval_probability'][i]*d['economic_share'][i] for d in scenario['drivers'])
        summary.append(dict(case=case['case'],peak_revenue_year=row['year'],peak_annual_revenue=row['annualized_revenue'],
            fixed_opex_at_peak=scenario['annual_fixed_opex'][i],
            operating_break_even_revenue=scenario['annual_fixed_opex'][i]/(1-scenario['cogs_ratio'][i]),
            same_funnel_revenue_at_full_penetration=ceiling,
            first_positive_fcff_year=case['first_positive_fcff_year'],indicative_funding_gap=case['indicative_funding_gap']))
    tests=[('Market units × 0.5','annual_market_units',.5),('Market units × 2','annual_market_units',2),
        ('Net unit price × 0.75','net_revenue_per_unit',.75),('Net unit price × 1.25','net_revenue_per_unit',1.25),
        ('Fixed operating costs × 0.75','annual_fixed_opex',.75),('Fixed operating costs × 1.25','annual_fixed_opex',1.25)]
    sensitivity=[]
    for label,field,factor in tests:
        altered=deepcopy(spec)
        for case in altered['cases'].values():
            targets=[case] if field=='annual_fixed_opex' else case['drivers']
            for target in targets:target[field]=[x*factor for x in target[field]]
        sensitivity.append(dict(test=label,values_per_share={c['case']:c['value_per_share'] for c in driver_dcf.cases(market,altered)}))
    return dict(currency=market['currency'],case_economics=summary,sensitivities=sensitivity,
        basis='Mechanical one-variable sensitivities across all forecast periods, not evidence-backed scenarios or price targets. Other assumptions, including financing/dilution and demand response, are held fixed. Operating break-even excludes reinvestment and financing. Full-penetration revenue retains the chosen population, incidence, eligibility, price, authorization and retained-share assumptions; it does not establish market size.')
