"""Checks that make every valuation follow the research method, not only describe it.

1. Value three ways: the DCF is cross-checked by an exit-multiple value from named peer and
   precedent-transaction multiples, plus replacement cost where assets are scarce. Code calculates
   all three and the agent-chosen weights blend them into the reported case value.
2. Demand completeness: every demand stream named in the sources is modelled or excluded with a reason.
3. Each risk counted once: every material risk names where it is applied in the model.
4. Margin calibration: the variable-cost ratio is compared with the contribution margin measured from
   several reported periods; a different assumption needs a stated reason.
"""
from . import driver_dcf

METRICS = ('ebit', 'ebitda', 'revenue', 'fcff')
MARGIN_TOLERANCE = 0.10  # Base contribution margin may differ from the measured one by 10 points without a reason


def operating_leverage(db, ticker):
    """Contribution margin measured over several reported periods.

    Fits operating income = contribution margin x revenue - fixed costs across the last twelve
    reported quarters (and the annual history), the same structure the DCF uses
    (revenue x (1 - cogs_ratio) - fixed opex). Returns None when the pipeline has no statements.
    """
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='pl_quarterly'").fetchone():
        return None
    out = {}
    for label, table, count in (('quarterly', 'pl_quarterly', 12), ('annual', 'pl_financials', 6)):
        rows = {}
        for period, field, value in db.execute(
                f"SELECT period_end,field,value FROM {table} WHERE ticker=? AND field IN ('revenue','operating_income','gross_profit')",
                (ticker,)):
            rows.setdefault(period, {})[field] = value
        points = [(p, v['revenue'], v['operating_income'], v.get('gross_profit')) for p, v in sorted(rows.items())
                  if v.get('revenue') and v.get('operating_income') is not None][-count:]
        if len(points) < 4:
            continue
        xs = [p[1] for p in points]; ys = [p[2] for p in points]
        mx = sum(xs) / len(xs); my = sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        if not sxx:
            continue
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
        intercept = my - slope * mx
        syy = sum((y - my) ** 2 for y in ys)
        r2 = (slope ** 2 * sxx / syy) if syy else 0
        steps = [dict(period=b[0], change_in_revenue=b[1] - a[1], incremental_operating_margin=(b[2] - a[2]) / (b[1] - a[1]))
                 for a, b in zip(points, points[1:]) if abs(b[1] - a[1]) > 0.03 * max(abs(a[1]), 1)]
        out[label] = dict(periods=[p[0] for p in points], observations=len(points),
                          contribution_margin=slope, implied_variable_cost_ratio=1 - slope,
                          implied_fixed_costs_per_year=-intercept * (4 if label == 'quarterly' else 1), r_squared=r2,
                          gross_margins={p[0]: p[3] / p[1] for p in points if p[3] is not None},
                          period_to_period_incremental_margins=steps[-8:])
    if not out:
        return None
    out['basis'] = ('Least-squares fit of reported consolidated operating income on revenue (operating income = '
                    'contribution margin x revenue - fixed costs). It mixes segments and one-off items; use segment '
                    'disclosures and management-stated contribution margins where they are better evidence.')
    return out


def reliable_margin(evidence):
    """The measured contribution margin, when the fit is good enough to hold the model to it."""
    for label in ('quarterly', 'annual'):
        fit = (evidence or {}).get(label)
        if fit and fit['observations'] >= 6 and fit['r_squared'] >= 0.5 and 0 < fit['contribution_margin'] < 1:
            return label, fit['contribution_margin']
    return None, None


def _text(value):
    return isinstance(value, str) and len(value.strip()) >= 12


def validate(value, market, timeline, evidence=None, comparables_searched=True):
    """Raises ValueError with a correction instruction when the specification skips a required check."""
    years = [p['year'] for p in timeline]
    base = value['cases']['Base']

    # 1. Value three ways.
    cross = value.get('cross_checks')
    if not isinstance(cross, dict):
        raise ValueError('Provide cross_checks: value the business by DCF, by exit multiples from named peers and precedent '
                         'transactions, and by replacement cost where relevant (RESEARCH FIRST PRINCIPLES 13).')
    if cross.get('normalized_year') not in years:
        raise ValueError('cross_checks.normalized_year must be one of the forecast years: the first year the business '
                         'reaches the normalized, mature economics the multiple applies to.')
    if cross.get('metric') not in METRICS:
        raise ValueError('cross_checks.metric must be one of ' + ', '.join(METRICS))
    comps = cross.get('comparables')
    if not isinstance(comps, list):
        raise ValueError('cross_checks.comparables must be a list of named peers and precedent transactions')
    for c in comps:
        if not isinstance(c, dict) or not c.get('name') or c.get('kind') not in ('peer', 'transaction'):
            raise ValueError('Each comparable needs a name and kind "peer" or "transaction"')
        driver_dcf.number(c.get('multiple'), 'comparable multiple for ' + str(c.get('name')))
    status = cross.get('comparables_status')
    if status not in ('found', 'searched_not_found'):
        raise ValueError('cross_checks.comparables_status must be "found" or "searched_not_found"')
    if status == 'found':
        kinds = {c['kind'] for c in comps}
        if len(comps) < 3 or kinds != {'peer', 'transaction'}:
            raise ValueError('List at least three comparables including both public peers and precedent transactions, '
                             'each with its multiple, metric and source; or set comparables_status "searched_not_found".')
    elif not comparables_searched:
        raise ValueError('comparables_status "searched_not_found" is only allowed after the peer and transaction searches ran.')
    multiples = cross.get('multiples')
    if not isinstance(multiples, dict) or set(multiples) != {'Bear', 'Base', 'Bull'}:
        raise ValueError('cross_checks.multiples needs a Bear, Base and Bull exit multiple')
    for name, m in multiples.items():
        if driver_dcf.number(m, name + ' exit multiple') < 0:
            raise ValueError('Exit multiples cannot be negative')
    if not _text(cross.get('multiple_basis')):
        raise ValueError('cross_checks.multiple_basis must explain the chosen multiples against the comparables '
                         '(growth, margins, risk, size, cycle point).')
    weights = cross.get('weights')
    if not isinstance(weights, dict) or not all(isinstance(weights.get(k), (int, float)) for k in ('dcf', 'multiples')):
        raise ValueError('cross_checks.weights needs numeric dcf and multiples weights')
    if abs(weights['dcf'] + weights['multiples'] - 1) > 1e-6 or not all(0.2 <= weights[k] <= 0.8 for k in ('dcf', 'multiples')):
        raise ValueError('cross_checks.weights for dcf and multiples must each be between 0.2 and 0.8 and sum to 1; '
                         'neither method may carry the whole valuation.')
    if not _text(cross.get('weight_basis')):
        raise ValueError('cross_checks.weight_basis must explain the weights (e.g. heavier on multiples when the DCF '
                         'depends mostly on the terminal value).')
    rc = cross.get('replacement_cost')
    if not isinstance(rc, dict) or not _text(rc.get('basis')):
        raise ValueError('cross_checks.replacement_cost needs {value:number|null, money_unit, basis}: estimate what it would '
                         'cost to rebuild the assets, permits and customer position, or explain why it is not relevant.')
    if rc.get('value') is not None:
        scales = {'units': 1, 'thousands': 1000, 'millions': 1000000}
        if rc.get('money_unit') not in scales:
            raise ValueError('cross_checks.replacement_cost.money_unit must be units, thousands or millions')
        rc['value'] = driver_dcf.number(rc['value'], 'replacement cost') * scales[rc['money_unit']]
        rc['money_unit'] = 'units'

    # 2. Demand completeness.
    inventory = value.get('demand_inventory')
    if not isinstance(inventory, list) or not inventory:
        raise ValueError('Provide demand_inventory: every distinct demand stream, program, contract, product line or customer '
                         'named in the sources, each with status "modeled" (and the driver name) or "excluded" (and why).')
    names = {d.get('name') for d in base['drivers']}
    for item in inventory:
        if not isinstance(item, dict) or not item.get('stream'):
            raise ValueError('Each demand_inventory item needs a stream name')
        if item.get('status') == 'modeled':
            if item.get('driver') not in names:
                raise ValueError(f"demand_inventory stream {item.get('stream')!r} is marked modeled but its driver "
                                 f"{item.get('driver')!r} is not a Base driver name ({', '.join(sorted(map(str, names)))}). "
                                 'Model separate programs as separate drivers.')
        elif item.get('status') == 'excluded':
            if not _text(item.get('reason')):
                raise ValueError(f"demand_inventory stream {item.get('stream')!r} is excluded without a reason")
        else:
            raise ValueError('demand_inventory status must be "modeled" or "excluded"')

    # 3. Each risk counted once.
    risks = value.get('risk_placement')
    if not isinstance(risks, list) or len(risks) < 3:
        raise ValueError('Provide risk_placement: at least three material risks, each with applied_at (the model paths or '
                         'case probability where it is reflected). Count each risk once (RESEARCH FIRST PRINCIPLES 14).')
    for item in risks:
        where = item.get('applied_at') if isinstance(item, dict) else None
        if not isinstance(where, list) or not where or not item.get('risk'):
            raise ValueError('Each risk_placement item needs a risk and a non-empty applied_at list')
        if len(where) > 1 and not _text(item.get('not_double_counted_because')):
            raise ValueError(f"Risk {item['risk']!r} is applied in {len(where)} places ({', '.join(map(str, where))}). "
                             'Apply it once (remove the other haircuts), or explain in not_double_counted_because why '
                             'the places capture different parts of the risk.')

    # 4. Margin calibration against several reported periods.
    calibration = value.get('margin_calibration')
    if not isinstance(calibration, dict) or not _text(calibration.get('evidence')):
        raise ValueError('Provide margin_calibration {evidence, base_contribution_margin, reason_for_difference}: the '
                         'contribution margin measured over several periods (segment disclosures, management-stated '
                         'contribution margins, supplied measured_operating_leverage), not one trough quarter.')
    label, measured = reliable_margin(evidence)
    if measured is not None:
        mature = base['cogs_ratio'][len(years) // 2:]
        assumed = 1 - sum(mature) / len(mature)
        calibration['measured_contribution_margin'] = measured
        calibration['assumed_base_contribution_margin'] = assumed
        if abs(assumed - measured) > MARGIN_TOLERANCE and not (_text(calibration.get('reason_for_difference'))
                                                              and len(calibration['reason_for_difference'].split()) >= 15):
            raise ValueError(f'The Base contribution margin in the later forecast years ({assumed:.0%}) differs from the '
                             f'{measured:.0%} measured over {evidence[label]["observations"]} reported {label} periods by more '
                             'than 10 points. Either calibrate cogs_ratio to the measured evidence or give a specific '
                             'reason in margin_calibration.reason_for_difference (segment mix, disclosed contribution '
                             'margins, a one-off period), at least 15 words.')
    return value


def triangulate(market, spec, cases):
    """Adds exit-multiple and replacement-cost values to each DCF case and blends them by the chosen weights.

    The exit-multiple value is the present value of FCFF through the normalized year plus the
    normalized year's metric times the case multiple, discounted from that year. The case
    value_per_share becomes the weighted value; the DCF value stays in dcf_value_per_share.
    """
    cross = spec.get('cross_checks')
    if not isinstance(cross, dict) or not cross.get('multiples'):
        return cases
    weights = cross['weights']
    rc = (cross.get('replacement_cost') or {}).get('value')
    for case in cases:
        name = case['case']
        if name not in cross['multiples'] or case.get('dcf_value_per_share') is not None:
            continue
        rows = case['forecast']
        index = next(i for i, r in enumerate(rows) if r['year'] == cross['normalized_year'])
        row = rows[index]
        metric = {'ebit': row['ebit'], 'ebitda': row['ebit'] + row['depreciation_amortization'],
                  'revenue': row['revenue'], 'fcff': row['fcff']}[cross['metric']]
        annual = metric / row['period_years'] if row['period_years'] else metric
        multiple = cross['multiples'][name]
        explicit = sum(r['present_value'] for r in rows[:index + 1])
        exit_value = max(0, annual * multiple) / (1 + case['discount_rate']) ** row['discount_years']
        ev = explicit + exit_value
        shares = case['valuation_shares']
        equity = max(0, ev - case['net_claims'] + case['nonoperating_value'])
        multiple_value = equity / shares
        # The multiple the DCF implies for the same year, so the two methods can be compared directly.
        beyond = (case['enterprise_value'] - explicit) * (1 + case['discount_rate']) ** row['discount_years']
        implied = beyond / annual if annual > 0 else None
        blended = weights['dcf'] * case['value_per_share'] + weights['multiples'] * multiple_value
        case['triangulation'] = dict(
            normalized_year=row['year'], metric=cross['metric'], normalized_metric=annual, exit_multiple=multiple,
            dcf_implied_multiple=implied, exit_multiple_enterprise_value=ev, exit_multiple_value_per_share=multiple_value,
            replacement_cost=rc,
            replacement_cost_value_per_share=(max(0, rc - case['net_claims']) / shares) if rc is not None else None,
            weights=dict(weights), dcf_value_per_share=case['value_per_share'],
            basis='Exit-multiple value = PV of FCFF through the normalized year + normalized-year metric x exit multiple, '
                  'discounted at the case rate; case value = weighted DCF and exit-multiple values. Replacement cost is a '
                  'reference, not weighted.')
        case['dcf_value_per_share'] = case['value_per_share']
        case['dcf_upside'] = case['upside']
        case['value_per_share'] = blended
        case['upside'] = blended / market['price'] - 1
    return cases
