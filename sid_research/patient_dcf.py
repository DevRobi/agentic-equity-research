"""Auditable incident-patient DCF for a newly launched treatment.

Market size and list price are dated inputs; utilization, net realization and
costs are analyst scenarios. No future outcome is used to calibrate a case.
"""
def cases(snapshot, spec):
    baseline = spec['annual_us_transplants']
    baseline_year = spec['transplant_baseline_year']
    europe = spec.get('europe')
    first_period = spec.get('first_period_years', 1)
    if not isinstance(first_period, (int, float)) or not 0 < first_period <= 1:
        raise ValueError('First forecast period must be a positive fraction of a year')
    results = []
    for name in ('Bear', 'Base', 'Bull'):
        scenario = spec['cases'][name]
        incidence = scenario['incidence']
        price = scenario['net_revenue_per_course']
        discount = scenario['discount_rate']
        growth = scenario['terminal_growth']
        patients = scenario['treated_patients']
        if (len(patients) != 5 or any(type(p) is not int or p < 0 for p in patients)
            or not 0 < incidence <= 1 or not 0 < price <= spec['list_price_per_course']
            or not 0 <= scenario['annual_transplant_growth'] < 0.15
            or not 0 <= scenario['cogs_ratio'] < 1
            or not 0 <= scenario['tax_rate'] < 1
            or not 0 <= scenario['working_capital_investment_ratio'] < 1
            or not discount > growth >= 0):
            raise ValueError('Invalid patient DCF assumptions in ' + name)
        if any(len(scenario[key]) != 5 for key in ('fixed_opex', 'capex', 'depreciation_amortization')):
            raise ValueError('Patient DCF needs five years of operating inputs')
        eu_patients = scenario.get('eu_treated_patients', [0] * 5)
        eu_fixed_opex = scenario.get('eu_fixed_opex', [0] * 5)
        eu_probability = scenario.get('eu_approval_probability', 0)
        eu_share = scenario.get('eu_economic_share', 1)
        eu_price = scenario.get('eu_net_revenue_per_course', 0)
        eu_incidence = scenario.get('eu_incidence', incidence)
        eu_cogs_ratio = scenario.get('eu_cogs_ratio', scenario['cogs_ratio'])
        if (len(eu_patients) != 5 or len(eu_fixed_opex) != 5
            or any(type(p) is not int or p < 0 for p in eu_patients)
            or not 0 <= eu_probability <= 1 or not 0 <= eu_share <= 1
            or not 0 < eu_incidence <= 1 or not 0 <= eu_cogs_ratio < 1
            or any(p < 0 for p in eu_fixed_opex)
            or (any(eu_patients) and (not europe or eu_price <= 0))):
            raise ValueError('Invalid Europe patient DCF assumptions in ' + name)
        result = dict(case=name, model='incident_patient', incidence=incidence,
                      list_price_per_course=spec['list_price_per_course'],
                      net_revenue_per_course=price, discount_rate=discount,
                      terminal_growth=growth, forecast=[], status='illustrative',
                      starting_revenue=(snapshot['historical'][0]['revenue'] if snapshot.get('historical') else None),
                      tax_rate=scenario['tax_rate'])
        # A new product launched in the first forecast year has no prior-year
        # product sales. Never use an annualized quarter from that same year as
        # the opening working-capital balance.
        previous_revenue = spec.get('opening_product_revenue', 0)
        if previous_revenue < 0:
            raise ValueError('Opening product revenue cannot be negative')
        result['opening_product_revenue'] = previous_revenue
        pv = 0.0
        for i, treated in enumerate(patients):
            year = spec['first_forecast_year'] + i
            transplants = baseline * (1 + scenario['annual_transplant_growth']) ** (year - baseline_year)
            if i == 0:
                transplants *= first_period
            incident = transplants * incidence
            if treated > incident + 0.0001:
                raise ValueError(f'{name} {year} patients exceed modeled incident cases')
            us_revenue = treated * price
            eu_transplants = (europe['annual_transplants'] * (1 + scenario.get('eu_transplant_growth', 0)) ** (year - europe['baseline_year'])) if europe else 0
            if i == 0:
                eu_transplants *= first_period
            eu_cases = eu_transplants * eu_incidence
            if eu_patients[i] > eu_cases + 0.0001:
                raise ValueError(f'{name} {year} Europe patients exceed modeled incident cases')
            eu_revenue_if_approved = eu_patients[i] * eu_price * eu_share
            eu_expected_revenue = eu_revenue_if_approved * eu_probability
            revenue = us_revenue + eu_expected_revenue
            cogs = us_revenue * scenario['cogs_ratio'] + eu_expected_revenue * eu_cogs_ratio
            opex = scenario['fixed_opex'][i] + eu_fixed_opex[i] * eu_probability
            ebit = revenue - cogs - opex
            nopat = ebit - max(ebit, 0) * scenario['tax_rate']
            da = scenario['depreciation_amortization'][i]
            capex = scenario['capex'][i]
            # Incremental sales consume working capital once, not every year.
            working = -max(revenue - previous_revenue, 0) * scenario['working_capital_investment_ratio']
            fcff = nopat + da - capex + working
            discounted = fcff / (1 + discount) ** (i + first_period)
            result['forecast'].append(dict(year=year, transplants=transplants, incident_cases=incident,
                treated_patients=treated, treatment_share=treated / incident if incident else 0,
                us_revenue=us_revenue, eu_transplants=eu_transplants, eu_incident_cases=eu_cases,
                eu_treated_patients=eu_patients[i], eu_treatment_share=eu_patients[i] / eu_cases if eu_cases else 0,
                eu_approval_probability=eu_probability, eu_economic_share=eu_share,
                eu_net_revenue_per_course=eu_price, eu_revenue_if_approved=eu_revenue_if_approved,
                eu_expected_revenue=eu_expected_revenue,
                list_price_per_course=spec['list_price_per_course'], net_revenue_per_course=price,
                revenue=revenue, cogs=cogs, fixed_opex=opex, ebit=ebit, nopat=nopat,
                depreciation_amortization=da, capex=capex,
                working_capital_cash_effect=working, fcff=fcff, present_value=discounted,
                discount_years=i + first_period, period_years=first_period if i==0 else 1))
            previous_revenue = revenue
            pv += discounted
        final_fcff = result['forecast'][-1]['fcff']
        terminal_value = max(0, final_fcff * (1 + growth) / (discount - growth))
        ev = pv + terminal_value / (1 + discount) ** (4 + first_period)
        raw_equity = ev - snapshot['equity_bridge']
        equity = max(0, raw_equity)
        shares = snapshot['shares_outstanding']
        per_share = equity / shares
        result.update(terminal_value=terminal_value, enterprise_value=ev,
                      equity_value=equity, raw_equity_value=raw_equity,
                      value_per_share=per_share, upside=per_share / snapshot['price'] - 1,
                      terminal_share=(terminal_value / (1 + discount) ** (4 + first_period) / ev if ev > 0 else None),
                      revenue_growth=(result['forecast'][-1]['revenue'] / result['forecast'][0]['revenue']) ** .25 - 1,
                      target_ebit_margin=result['forecast'][-1]['ebit'] / result['forecast'][-1]['revenue'],
                      capex_ratio=result['forecast'][-1]['capex'] / result['forecast'][-1]['revenue'],
                      wc_cash_ratio=result['forecast'][-1]['working_capital_cash_effect'] / result['forecast'][-1]['revenue'])
        results.append(result)
    return results
