"""Calculator definitions and narrow, deterministic checks on valuation prose."""
import re


def facts(snapshot):
    if not snapshot or not snapshot.get('operating_dcf'):return {}
    cash=snapshot.get('cash');debt=snapshot.get('debt')
    result=dict(net_claims_definition='Debt minus cash plus other included claims. Subtract net claims from operating EV to obtain equity value.',
        reported_net_claims=snapshot['equity_bridge'],cash_less_debt=(cash-debt if cash is not None and debt is not None else None),
        market_ev_definition='Market capitalization plus reported net claims.',cases=[])
    for case in snapshot['dcf']+([snapshot['no_improvement_case']] if snapshot.get('no_improvement_case') else []):
        explicit=sum(row['present_value'] for row in case['forecast'])
        terminal_pv=case['enterprise_value']-explicit
        share=case.get('terminal_share')
        result['cases'].append(dict(case=case['case'],undiscounted_terminal_value=case['terminal_value'],
            discounted_terminal_value=terminal_pv,discounted_explicit_cash_flow=explicit,
            terminal_share_percent=100*share if share is not None else None,
            terminal_share_exceeds_100_percent=share>1 if share is not None else None,
            value_per_share=case['value_per_share'],dcf_value_per_share=case.get('dcf_value_per_share'),
            triangulation=case.get('triangulation'),forecast_years=len(case['forecast']),
            first_positive_fcff_year=case.get('first_positive_fcff_year'),
            peak_cumulative_cash_deficit=case.get('peak_cumulative_cash_deficit'),
            indicative_funding_gap=case.get('indicative_funding_gap'),
            funding_gap_basis=case.get('funding_gap_basis'),forward_path=case.get('forward_path',{})))
    if snapshot.get('investment_returns'):result['holding_period_returns']=snapshot['investment_returns']
    return result


def validate(memo,snapshot):
    calculated=facts(snapshot)
    if not calculated:return memo
    text='\n'.join(section['body'] for section in memo['sections'])
    cash_less_debt=calculated['cash_less_debt']
    if cash_less_debt is not None and cash_less_debt>0 and re.search(
        r'cash\s+(?:less|minus)\s+debt[^.!?]{0,70}(?:negative\s+\$?|-\s*\$)',text,re.I):
        raise ValueError('Cash less debt is positive in calculation_facts. The negative reported_net_claims equals debt LESS cash. Correct the bridge definition and sign; do not change calculator values.')
    pattern=r'(\d+(?:\.\d+)?)\s*%(?P<between>[^%]{0,180}?)(?:exceeds?|above|greater than|more than)\s*100\s*%'
    for match in re.finditer(pattern,text,re.I):
        # A statement such as "80%, not more than 100%" is correct.
        if re.search(r"\b(?:not|never|cannot|no)\b|n't\b",match['between'],re.I):continue
        if float(match[1])<=100 and 'terminal' in text[max(0,match.start()-250):match.start()].lower():
            raise ValueError('A terminal share at or below 100% cannot exceed 100%. Use calculation_facts: discounted terminal value divided by enterprise value. Keep undiscounted terminal value separate.')
    return memo
