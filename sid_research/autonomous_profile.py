"""Generic analyst mandate: evidence establishes facts; uncertainty gets modeled."""
from . import independent_profile

NAME='autonomous-v2'
MANDATE='''
AUTONOMOUS ANALYST MANDATE: Missing future observations are valuation assumptions,
not a reason to omit valuation. Independently select numerical bear/base/bull ranges
for market size, incidence where relevant, eligibility, adoption, realized pricing,
costs, capital, financing, dilution, discount rates and terminal economics. Separate
observed facts, calculations and explicit assumptions. Explain basis, uncertainty,
alternatives, sensitivity and falsification. Do not require management forecasts or
nationally representative measured uptake to make an assumption. Choose sensible
bounds when evidence is sparse, and widen the cases. Do not invent reported facts or
quotes. Neither an attractive value nor a buy recommendation is required. A complete
valuation may support monitoring or rejection. Use only the supplied pre-cutoff sources
for factual claims; supplied calculated scenarios are assumptions, not external facts.
This workflow does not receive user pitches or earlier research conclusions.
When calculation_facts is supplied, its formulas, signs and discounted versus
undiscounted amounts are authoritative. Reviewer feedback is advisory and may itself
contain mistakes; do not follow feedback that contradicts those calculated facts.
Net claims are debt minus cash plus included claims; equity value is EV minus net
claims. Cash minus debt has the opposite sign to debt minus cash. Terminal share is
DISCOUNTED terminal value divided by EV; a share below 100% must not be described as
exceeding 100%. State the
actual calculated relationship for each case rather than a generic terminal-value
warning. Round narrative monetary amounts and per-share values readably.
'''


def prompts():
    result=independent_profile.prompts()
    result['synthesis']+=MANDATE
    result['memo']=result['memo'].replace(
        'If\nvaluation_status is insufficient_evidence, explain the recorded gaps and make an\nevidence-based judgment without inventing scenarios, values, targets or a margin of\nsafety. An independent research memo may conclude that valuation is not established.',
        'All three calculated cases must be discussed, with their assumptions and limitations.')+MANDATE
    result['review']+=MANDATE+' Review assumptions on plausibility and arithmetic; do not reject them solely because they are not observed forecasts.'
    return result


PLAN='''Return JSON {biomedical:boolean,pubmed_queries:[string],web_queries:[string],
source_questions:[string]}. From these newly read public-source notes, decide which
additional original sources would most improve an operating valuation. Generate at
most two focused PubMed queries if clinical epidemiology or treatment evidence is
material, and at most three web searches for issuer/regulator documents, pricing,
industry procedure/customer counts or competition. Select the queries yourself.
Seek contrary evidence as well as favorable evidence. Exclude investor pitches,
newsletters, Substack and stock recommendations. Do not use post-cutoff events.
Unknown forward uptake or costs will ultimately be modeled as assumptions, not
treated as required published forecasts.'''

ANCHORS='''Return only JSON {market:{company,currency,financial_currency,
shares_outstanding,shares_date,shares_source_url,balance_date,balance_filed_at,
balance_source_url,debt,cash,bridge_basis,historical:[{period_end,filed_at,source_url,
months,revenue,operating_income,operating_cash_flow,capex,fcf_after_capex,
depreciation_amortization,ebitda,net_income,effective_tax_rate,basis}]}}.
Extract dated reported financial anchors from these public-source notes. Use absolute
monetary units, not thousands or millions. Use the latest share count in the supplied
sources. Do not guess missing reported data: use null for missing financial flow
fields. Identify the actual reporting currency; do not silently convert currencies.
Explain the economic debt and cash definition, distinguishing principal, carrying
amounts, derivatives and royalty pass-through balances. Every source URL must be in
the supplied documents and every filing date must match that document's publication
date. Retain a reported quarter as a quarter (months=3), and annuals as months=12;
the program will calculate separate run rates. Do not annualize values yourself.
Derivative or transaction-distorted net income must not be used as normalized income;
set that denominator to null and explain. Do not make any forward assumptions here.
The dated quote is independently retrieved and must not be changed.'''

ASSUMPTIONS='''Return only a JSON operating valuation specification with keys
{cases:{Bear:CASE,Base:CASE,Bull:CASE},assumptions:[ASSUMPTION],model_basis:string}.
You are the autonomous underwriting analyst. Choose ALL numerical assumptions
yourself from the supplied fresh sources, reported anchors and forecast periods.
There is no user-provided thesis, target price, country allocation, incidence choice,
uptake path, margin or discount rate to reproduce. Unknown forward variables MUST
be estimated as explicit assumptions. Do not return missing_inputs or an
insufficient_evidence substitute for numerical cases. Sparse data requires broader
case ranges and lower confidence, not no model. Preserve the distinction between
reported facts and assumptions. Do not force a bullish outcome or rerating.

CASE={money_unit,discount_rate,terminal_growth,tax_rate,opening_working_capital,
share_count_multiplier,net_claims_adjustment,nonoperating_value,
cogs_ratio:[5 numbers],annual_fixed_opex:[5 numbers],
annual_depreciation:[5 numbers],annual_capex:[5 numbers],
working_capital_ratio:[5 numbers],drivers:[DRIVER]}.
DRIVER={name,unit_type,population_stage,unit_definition,price_unit,annual_market_units:[5 numbers],incidence:[5 numbers],
eligible_share:[5 numbers],penetration:[5 numbers],net_revenue_per_unit:[5 numbers],
approval_probability:[5 numbers],economic_share:[5 numbers]}.
ASSUMPTION={parameter,paths:[string],units,rationale,source_note_ids:[string],
uncertainty,falsifier}. Include at least eight material assumption-register entries.
Each paths entry is an exact slash-separated path within CASE, for example
"drivers/0/annual_market_units", "drivers/0/penetration", "annual_fixed_opex",
"discount_rate" or "share_count_multiplier". Use the same driver order in all cases.
Group multiple related paths if useful. Do not duplicate numeric bear/base/bull
values in the assumption register: the program fills those from the actual CASE
inputs at these paths, preventing a discrepancy between table and calculator.
Register numeric choices even when evidence is imperfect. Cite actual supplied note
IDs where relevant; an assumption with no direct source may have no note IDs, but
needs an economic rationale, explicit low confidence and a falsifier.

All driver and cost arrays are ANNUAL run-rate inputs for the five supplied calendar
years. The calculator scales each year's revenue, fixed cost, depreciation and capex
by its period_years (the first period can be a stub). It calculates market units ×
incidence × eligible share × penetration × net revenue per unit × regulatory/launch
probability × retained economic share. Each fraction is between 0 and 1. For an
ordinary operating business, incidence and eligibility can be 1. Choose suitable
units for that business; an aggregate-revenue driver is permitted if granular unit
data are unavailable, with that proxy explicitly disclosed. This shortcut is NOT
permitted when the supplied business_model is biomedical. For a drug, choose
unit_type="procedures" or "patients" and estimate a plausible procedure/patient
population and realized revenue per course even when public inputs are sparse.
Do not encode dollars as market units or use unit price 1 as a revenue proxy. Separate
procedures, incidence, diagnosis/eligibility, treatment uptake, doses and net pricing.
Evaluate material geographies yourself; model them in separate drivers when relevant.
Assess contingent/pipeline assets yourself; exclude with rationale or probability-
weight their present value in nonoperating_value. Never use a milestone ceiling as
earned cash. Projection inputs do NOT need to have been disclosed as forecasts.

COGS ratios are between 0 and 1. annual_fixed_opex includes depreciation. EBIT is
revenue less COGS less fixed operating expense. Cash tax is positive EBIT × tax rate.
FCFF adds depreciation, subtracts capex and the change in working capital. Working
capital at each period end is annualized sales × working_capital_ratio; starting
working capital is opening_working_capital, estimated if necessary. Ratios can be
negative for businesses sustainably financed by payables, with rationale. State any
NOL simplification. Discount rate must exceed terminal growth. Terminal growth may be negative (not below -0.05) for a business in structural decline.
Terminal value uses final full-year FCFF and is floored at zero if FCFF is negative.
All money is in the snapshot's financial currency. EACH CASE MUST declare money_unit
as "units", "thousands" or "millions" for its cost, investment, working-capital,
net-claims and nonoperating-value inputs. EACH DRIVER MUST separately declare
price_unit as "units", "thousands" or "millions" for net_revenue_per_unit. The program
converts the explicitly declared scales to currency units; it never guesses whether
a decimal price means millions. Fractions and population counts are unscaled.
population_stage must be "upstream", "incident", "eligible" or "served". If counts
are already incident patients, incidence must be 1; if already eligible, both incidence
and eligible_share must be 1; if already served, also penetration must be 1. This avoids
discounting the same diagnosis/eligibility/adoption step twice. unit_definition must
state exactly what is counted before applying the downstream fractions.
share_count_multiplier is at least
1 and is an explicit approximation for dilution; quantify financing/dilution risk.
net_claims_adjustment is additional net claims beyond the dated reported bridge,
including estimated cash use between balance date and cutoff if material. Value per
share = max(0, operating EV − reported net claims − net_claims_adjustment +
nonoperating_value) / (reported shares × share_count_multiplier). Do not calculate
price targets yourself; code calculates the outputs. Explain all simplifications.
'''
