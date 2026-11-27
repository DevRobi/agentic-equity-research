"""Fundamental investing mandate; examples teach method, never target outcomes."""
from . import autonomous_profile

NAME='agentic-v3'
AUTONOMOUS=('autonomous-v2',NAME)

STRATEGY='''
RESEARCH MANDATE: Evaluate two distinct opportunities: (1) a business approaching
material improvement before it is obvious in reported earnings; (2) an extremely
cheap business with a credible, shareholder-friendly path to value realization.
Prefer underfollowed smaller companies, especially below USD 2 billion when dated
currency-consistent market capitalization is available; larger companies remain
eligible. Do not require high historical growth, margins or ROIC to investigate.
Cheap multiples alone are not a thesis. Distinguish value traps, capital-allocation
leakage, governance risk, insolvency, financing/dilution and actual realization.
Trace leading evidence -> issuer value capture -> operating units/pricing -> margins
-> incremental capital and cash -> existing shareholders. Separate normalization
from peak cycle economics, improvement from rerating, company guidance from evidence.
Calculate Bear, Base, Bull AND an explicit No improvement counterfactual. Failure of
the proposed transformation is not automatically the Bear scenario or liquidation.
Test what existing operations, assets and capital allocation can deliver without
the improvement. Downside protection and a satisfactory failure-case return are
objectives to demonstrate, never guarantees or reasons to force a favorable value.
Report severe permanent-loss scenarios even when a no-improvement case is resilient.
Connect qualitative diligence and independently retrieved passages to the numerical
model. Missing future inputs receive explicit assumptions with uncertainty.
FORWARD-LOOKING ECONOMICS: Value the future business conditional on the proposed
change, not a capitalized version of today's earnings or cash burn. Current cash
flows calibrate the starting point, runway and financing; they do not cap future
cash generation. Model the full causal transition over ten explicit forecast
periods: demand/adoption, unit pricing, capacity/utilization, incremental margins,
reinvestment, working capital and eventual cash generation. A new product,
regulatory approval, capacity expansion, restructuring or cycle recovery can
justify very different future economics, but is not proof of commercial success.
Choose scenario-specific timing, scale and mature economics; missing published
forecasts are a reason to make transparent assumptions and wider ranges, not to
freeze current losses. Explain why the improvement succeeds or fails in each case.
Do not force positive values. If all modeled values are zero, diagnose the actual
drivers, units, demand definitions, cost scaling, financing and horizon before
accepting that conclusion; distinguish an economically unsuccessful transition
from an arbitrary cutoff or mechanically repeated launch-period economics.
Terminal cash flow must represent sustainable economics after the modeled
transition, including competition, asset/product life, patent expiry where relevant,
maintenance reinvestment and replacement needs. Do not capitalize a temporary peak
or assume a monopoly lasts forever. If cash generation remains negative through
the full horizon, explicitly explain why rather than assigning zero because no
historical positive FCF or disclosed long-term forecast exists. Positive company
value does not guarantee value for existing shareholders: model funding/dilution.
Analyst reviews may disagree. Use evidence and calculator identities to resolve
disputes; preserve unresolved material disagreements. All investment acceptance,
position sizing and execution remain human decisions. Never place a trade.
User-authored company pitches and the strategy document's illustrative target prices,
backtest returns and asserted costs are not issuer evidence or expected outputs.
'''

ANALYST_METHOD='''
RESEARCH FIRST PRINCIPLES (distilled from winning Value Investors Club ideas: NVR 2001, Quilmes 2005,
Coherent 2024, Perma-Fix 2026, B&M 2025). Apply them in every stage; they are method, not evidence.

A. What the market believes and why it is wrong
1. Name the market's frame first, then test it. Make the price's implicit assumption explicit: a reverse DCF
   (what growth the price implies), the multiple versus the company's own history and peers, the metric the
   market fixates on (like-for-like sales, a trough quarter, cycle fears). The thesis is the gap between that
   assumption and what the evidence supports.
2. Split growth and earnings into their sources (same-unit vs new units, price vs volume, segment by segment)
   and measure each one's historical contribution. Mispricing usually sits in the source the market ignores.
3. Diagnose a slowdown before extrapolating it: structural or self-inflicted, company or industry-wide
   (weather, cycle), with independent evidence (traffic, price checks against named competitors,
   availability, customer and former-employee testimony). Find a past episode in the same stock to calibrate.
4. Confront the sector's standard bear case directly and explain why this company's model does or does not
   avoid the failure mechanism; a strong model can gain share when weaker peers fail.

B. How the business actually makes money
5. Start from the structural practice that makes the business different (how it sources its key input, when
   it commits capital, how it sells), then show the financials as the consequence of that practice.
6. Research the customer, not only the company. When value depends on a customer, program, regulator or
   market, the decisive evidence is in their primary documents: budgets and program plans, regulator
   decisions and permits, agency and audit reports, procurement documents, reference architectures,
   conference keynotes, public meeting slides, competitor filings. Treat dated primary documents as evidence.
7. Build volume from physics and units, not headlines: capacity, throughput, attach ratios, units per
   installation, conversion ratios, legal deadlines, storage limits, stores x revenue per store. Sense-check
   the result a second way (penetration per 100k people versus other countries, power budgets, share of
   the customer's spend). Leave the most aggressive scenario out of the base case.
8. Anchor prices on market evidence: published rates, agency cost studies, competitor prices, unit cost
   curves, and the customer's alternative (its next-best option sets a price umbrella). Model deflation
   explicitly where it exists. "Undisclosed" means triangulate, never pick a low number for safety.
9. Prove the moat in unit economics against peers (revenue and gross profit per unit, cost per unit,
   advertising spend versus competitors' revenue, distribution coverage, market share by market), not
   adjectives. Look for latent pricing power: price increases taken without volume loss.

C. Returns, cash and capital
10. Measure operating leverage and capital efficiency from several reported periods: contribution margin,
    incremental EBIT margin, change in working capital or inventory versus change in revenue, ROIC latest and
    multi-year, maintenance versus growth capex, payback and ROIC per new unit. Never calibrate costs on one
    trough quarter; normalize margins on a long-run average and exclude windfall periods.
11. Read capital allocation as part of the thesis: share count history (buybacks and dilution), dividends,
    acquisitions and what they earned, prices at which equity was issued, and management incentives (what
    the pay plan rewards explains behavior; operators versus finance managers; founders' record).
12. Restate the accounts when needed: local GAAP oddities, treasury stock, deferred taxes, tax losses that
    lower cash taxes, acquisition amortization, convertibles and preferreds (model the dilution), each debt
    tranche's cost and repayment order, leases.

D. Value and catalysts
13. Value three ways and reconcile them: DCF; normalized earnings or FCF times named peer multiples and
    precedent transactions (search for them); replacement cost or asset value where assets are scarce. Value
    segments separately; treat non-core asset sales as optionality, not base case.
14. Count each risk once: in the scenario probabilities, or the discount rate, or a volume/price haircut,
    not all three. Grade evidence by bindingness (legally mandated or contracted > customer's published plan >
    management guidance, calibrated against its track record > speculation) and set probabilities from it.
15. Show the return without heroics: earnings growth plus cash yield plus buybacks, before any re-rating.
    State the worst realistic case explicitly (trough volumes and margins) and the margin of safety.
16. Find the catalyst in mechanics: contracts and their formulas (put/call terms, earn-outs), law (mandatory
    bid rules, squeeze-out rights), buyback authorizations, index or listing changes, management change,
    dated program or regulatory decisions, results that reveal suppressed earnings power.
17. Start from variant perception, then attack it: build the strongest evidence-based case for what the
    market misses, then the bear case and observable kill criteria. A memo can still conclude "pass".

E. By opportunity type
- Cheap and quality (NVR, B&M): low multiple on normalized cash flow plus a durable model; prove durability,
  show buybacks and reinvestment at high returns, and that the price implies little or no growth.
- Quality / moat (Quilmes): show dominance and unit-cost advantage, latent pricing power, and the ownership
  or contractual mechanics that will force value recognition.
- Business improvement (Coherent, Perma-Fix): anchor demand in a physical or legal bottleneck at the customer,
  build units bottom-up from reference designs or program plans, triangulate market size, and show how
  incremental margins convert the ramp into cash before dilution.
- Cheap below a no-growth reverse DCF (B&M): decompose growth, show the ignored engine (new units) with unit
  economics and penetration, normalize margins, and show a double-digit return without re-rating.
'''

METHOD_EXAMPLES='''
IN-CONTEXT TEACHING MATERIAL — SUMMARIZED METHODS, NOT FULL ORIGINAL PITCHES:
The repository contains these method summaries, not the full four historical texts.
Do not describe them as original documents or use their facts as current evidence.
- NVR: test why land options and pre-sold homes can reduce capital and inventory
  risk; reconcile backlog, cash needs, downside and buybacks to per-share economics.
- Quilmes/Quinsa: connect cost advantage, brands/distribution and pricing power to
  normalized cash flow; examine ownership incentives, control contracts and country risk.
- Micron: investigate second-order supply effects and customer economics; test wafer
  capacity, yield and contracts; separate cyclical pricing from sustainable earnings.
- Coherent: start from the customer's connectivity bottleneck, map products and rival
  responses, build demand from units/pricing, and include capex, debt and dilution.
Learn the causal method; do not copy conclusions, claims, numerical assumptions or
subsequent outcomes. These examples have no source-note IDs and cannot support claims.
'''


def prompts():
    result=autonomous_profile.prompts()
    for key in ('synthesis','memo','review'):
        result[key]=result[key].replace('five-year FCFF build','supplied-horizon FCFF build')
        result[key]=result[key].replace('No investor-pitch examples, outside research or earlier conclusions.',
            'No outside valuation recommendations or earlier company conclusions as evidence.')
        result[key]=result[key].replace('Do not use\ninvestor pitches, historical pitch examples or earlier research conclusions.',
            'Do not use investor recommendations or earlier company conclusions as evidence.')
        result[key]+='\n'+STRATEGY+'\n'+ANALYST_METHOD+'\n'+METHOD_EXAMPLES+exemplar_methods()
    result['read']+='\nPreserve capital allocation, governance, realization catalysts and leading operating indicators for either improvement or cheap-with-realization research. Do not import teaching-example facts.'
    result['memo']+='''\nThe supplied diligence contains targeted answers and exact retrieved source passages.
Use their supplied R note IDs for evidence. Discuss the opportunity type, the
no-improvement value and holding-period return calculation, its explicit exit
multiple/net-claims/dilution/dividend assumptions and uncertainty. A future exit
multiple is an assumption, not a market forecast. Discuss contrary analyst views.
Conclude with a conditional human-review recommendation, never a trade instruction.'''
    result['memo']+='\n'+SENIOR_STANDARD
    return result


SENIOR_STANDARD='''WRITE AT THE STANDARD OF A SENIOR BUY-SIDE ANALYST: a write-up a portfolio manager would act on,
as good as the best Value Investors Club ideas, while staying strictly within the supplied evidence.
- Investment thesis: open with the variant view in two or three sentences: what the market price implies,
  what the evidence shows instead, and the gap in per-share terms from the calculated model. Then name the
  two to four drivers that decide the outcome.
- Build numbers from drivers, not adjectives. Revenue by segment or program = units x price (name the units:
  gallons, tonnes, subscribers, wafers, stores, contracts), with source and period. Derive incremental margin
  from reported history (change in operating profit / change in revenue between named periods), the fixed-cost
  base and breakeven revenue, and capacity versus utilization when the evidence allows.
- Use the latest annual and interim periods. Older years only as cycle context; do not lead with data more
  than about six years old.
- Valuation: report the calculated per-share value of each case against the dated price. Assign a subjective
  probability to Bear, Base and Bull that sums to exactly 100%, state it, and give the probability-weighted
  value and upside. Justify exit multiples against named public peers or transactions where the evidence
  supplies them; otherwise say plainly that the multiple is an assumption and why it is reasonable.
- Key debates: for the two to four questions that decide the outcome, give the bull reading, the bear reading,
  the evidence on each side and the observable fact that would settle it.
- Catalysts with expected dates; kill criteria that are observable in filings or announcements.
- Depth: full, specific paragraphs, typically 250-500 words per section; diligence answers may be longer.
  Every number carries its unit, currency and period. State uncertainty once and precisely; no filler and no
  repeated hedging.
- Write currency as "USD 12.3m" or "12.3m USD", never with a dollar sign, so the memo renders cleanly.'''
BREVITY_ASSUMPTIONS='''Be concise: keep each rationale, uncertainty, falsifier and forward_path text
under 40 words, and model_basis under 120 words. The numbers carry the model; prose only explains them.'''


ASSUMPTIONS=autonomous_profile.ASSUMPTIONS.replace('[5 numbers]','[N numbers]').replace('five supplied calendar','supplied forecast calendar')+'\n'+STRATEGY+'''
N is exactly the number of supplied forecast_periods (ten for new research).
Do not extrapolate the latest reported FCF, sales growth or launch-quarter margin
unchanged merely because longer-term forecasts are unavailable. Work from future
operating units, adoption/scale, pricing, costs and capital required to achieve it.
Each CASE, including failure_case, MUST include:
forward_path:{mechanism:string,adoption_and_scale:string,
margin_and_reinvestment:string,funding_and_dilution:string,
competitive_and_duration:string,terminal_basis:string,
no_positive_cash_flow_reason:string}.
Explain the scenario's causal path, dated milestones and why these assumptions fit
its evidence. If the calculated path never becomes FCFF-positive, give a specific
economic reason in no_positive_cash_flow_reason; otherwise it can be empty.
Distinguish achieved milestones from remaining risks. For an already authorized
product in an authorized geography/indication, regulatory approval_probability is
1; commercial execution belongs in uptake, pricing, access and costs, not a second
discount for obtaining an approval already received. Unapproved indications or
geographies retain their own explicit regulatory probabilities. Apply the same
principle to commissioned capacity, completed divestitures and other achieved changes.
Test fixed versus variable costs and operating leverage: do not grow fixed costs
at the same rate as revenue by default, or treat temporary launch/restructuring
spending as perpetual without a reason. Estimate ongoing maintenance and growth
investment rather than assuming all incremental revenue becomes free cash flow.
Anchor the expense baseline in the issuer's income statement: separate reported
COGS, R&D, selling/general/administrative costs and material exceptional charges.
Explain reported versus annualized periods. Bridge each component to the future
budget using staffing, launch activity, ongoing programs, transferred obligations
and management guidance. Neither mechanically preserve today's budget forever nor
assume unsupported cost cuts. Keep COGS separate from fixed opex and depreciation
inside operating expense before its FCFF add-back; avoid double-counting.
funding_and_dilution must reconcile the estimated cash trough with starting cash,
debt maturities, funding access and share dilution. Negative FCFF already reduces
operating EV: do not deduct that same cash burn again in net_claims_adjustment.
The calculator's indicative funding gap is a simplified diagnostic, not a second
DCF deduction or a fully integrated financing schedule. Uncertain future funding
receives explicit assumptions and failure scenarios, not assumed free capital.

ADDITIONAL REQUIRED JSON FIELDS:
failure_case: CASE, failure_assumptions:[ASSUMPTION], failure_basis:string.
Use at least eight failure_assumptions covering the No improvement case. Its paths
are within failure_case and may use its own driver order. Make genuine numerical
counterfactual assumptions; do not simply rename Bear. Explain existing-business
value, financing, capital allocation and what fails to improve.

return_assumptions:{exit_year:integer,cases:{Bear:RETURN,Base:RETURN,Bull:RETURN,
"No improvement":RETURN}}.
RETURN={money_unit:"units"|"thousands"|"millions",dividend_unit:"units"|"thousands"|"millions",metric:"revenue"|"ebit"|"fcff",exit_multiple:number,exit_net_claims:number,
exit_nonoperating_value:number,exit_share_multiplier:number,
dividends_per_share:[N numbers],basis:string,uncertainty:string}.
Choose exit_year from supplied forecast years approximately 2–3 years after cutoff.
Code multiplies that year's modeled metric by exit_multiple to obtain exit EV,
subtracts exit_net_claims and adds exit_nonoperating_value (both absolute currency
units after declared money_unit conversion), floors equity at zero, and divides by reported shares × exit_share_multiplier.
The N dividend inputs are actual per-share cash payments for the corresponding
forecast periods, not annualized rates, with their own declared dividend_unit; only payments through exit count. Code
calculates dated shareholder IRR including the exit price, using the supplied
period-end dates. Do not supply an IRR or exit price yourself. Relate each assumed
exit multiple, financing balance and dilution to that scenario's cash generation;
do not use today's discounted fair value as a future exit price. A negative metric
does not support a positive multiple valuation; select revenue with justified
economics, or accept a zero modeled exit EV. Dividends must be financeable and not
double-counted with retained cash in exit_net_claims. Explain this simplified exit
valuation and financing assumptions; it is not a fully integrated funding model.

'''+BREVITY_ASSUMPTIONS+''''''

ASSUMPTIONS += '''
REQUIRED METHOD CHECKS (code validates these and recalculates; it rejects a specification without them):
cross_checks:{normalized_year:integer,metric:"ebit"|"ebitda"|"revenue"|"fcff",
 comparables:[{name:string,kind:"peer"|"transaction",multiple:number,metric:string,date:string,source_note_ids:[string]}],
 comparables_status:"found"|"searched_not_found",multiples:{Bear:number,Base:number,Bull:number},
 multiple_basis:string,weights:{dcf:number,multiples:number},weight_basis:string,
 replacement_cost:{value:number|null,money_unit:"units"|"thousands"|"millions",basis:string}}.
 Value the business three ways. normalized_year is the first forecast year with mature, normalized
 economics. Code values each case as PV of FCFF through that year plus that year's metric times the
 case multiple, then blends it with the DCF by weights (each 0.2-0.8, summing to 1) into the reported
 case value. Take multiples from named listed peers and precedent industry transactions found in the
 sources (at least three, both kinds); adjust for growth, margins, risk and size in multiple_basis.
 Weight the multiples more when the DCF depends mostly on its terminal value. Replacement cost is what
 it would cost to rebuild the assets, permits, licences and customer position (null with a reason when
 not relevant); it is a floor reference.
demand_inventory:[{stream:string,status:"modeled"|"excluded",driver:string,reason:string,size_basis:string,source_note_ids:[string]}].
 List every distinct demand stream, program, contract, product line or customer group the sources name,
 including ones mandated by law, permits or a customer's published plan. Model separate programs as
 separate drivers (driver = the Base driver name); exclude one only with a reason. Do not merge distinct
 programs into one lump, and size each from the customer's own constraints (volumes, deadlines, capacity).
risk_placement:[{risk:string,applied_at:[string],not_double_counted_because:string}].
 For each material risk, name where the model reflects it: one path (e.g. drivers/1/approval_probability,
 drivers/1/economic_share, discount_rate) or the Bear case. Count each risk once: a contract risk reduced
 through approval_probability must not also cut share, price and the discount rate. More than one place
 needs not_double_counted_because.
margin_calibration:{evidence:string,base_contribution_margin:number,reason_for_difference:string}.
 measured_operating_leverage gives the contribution margin fitted over several reported periods
 (operating income on revenue). Use it, segment disclosures and management-stated contribution margins
 to set cogs_ratio (the variable-cost ratio; contribution margin = 1 - cogs_ratio). Do not calibrate on
 one trough quarter or discount a measured incremental margin without evidence. A Base contribution
 margin more than 10 points from the measured one needs a specific reason_for_difference.
'''

# The valuation assumptions follow the same analyst method: customer-derived volumes, market-anchored prices,
# multi-period operating leverage, peer and transaction multiples, and each risk counted once.
ASSUMPTIONS += '\n' + ANALYST_METHOD


# ---------- the user's favourite analyses, as method examples ----------
EXEMPLAR_DIR = __import__('pathlib').Path(__file__).resolve().parents[1] / 'config' / 'exemplars'
EXEMPLAR_SUMMARY = '''Summarize this investment write-up as METHOD LESSONS for an analyst researching a different
company: how the author found evidence (which kinds of sources), how volumes and prices were built, how margins
and operating leverage were derived, how valuation was triangulated (multiples, transactions, replacement cost,
DCF), how risks and probabilities were handled, and how the argument is structured. 8-15 bullet points, each a
reusable technique. Do not repeat the company's facts, numbers or conclusions. Return plain text.'''
# Each exemplar file may start with a line 'Type: ...' (e.g. cheap and quality, business improvement, quality),
# so the agent knows which kind of opportunity each method applies to.


def exemplar_methods(ticker=None):
    """Method lessons distilled from the user's favourite write-ups (config/exemplars/*.md|txt), cached by content.
    Teaching material only: never evidence, and a write-up about the company being researched is left out."""
    import hashlib
    import json
    import os
    ticker = ticker or os.environ.get('EQUITY_RESEARCH_TICKER')  # set by the per-company research worker
    if not EXEMPLAR_DIR.exists():
        return ''
    cache = EXEMPLAR_DIR / '.lessons.json'
    try:
        saved = json.loads(cache.read_text())
    except (OSError, ValueError):
        saved = {}
    lessons = []
    for path in sorted(p for p in EXEMPLAR_DIR.iterdir() if p.suffix.lower() in ('.md', '.txt') and p.stem.upper() != 'README'):
        if ticker and ticker.split('.')[0].upper() in path.stem.upper().replace('-', '_').split('_'):
            continue  # do not teach from a write-up on the same company
        text = path.read_text(errors='replace')
        key = hashlib.sha256(text.encode()).hexdigest()
        if key not in saved:
            try:
                from . import llm
                result = llm.complete({'system': EXEMPLAR_SUMMARY, 'max_tokens': 3000,
                                       'messages': [{'role': 'user', 'content': text[:120000]}]})
                saved[key] = {'file': path.name, 'lessons': result.text.strip()}
                cache.write_text(json.dumps(saved, indent=1))
            except Exception:
                continue
        first = text.strip().splitlines()[0] if text.strip() else ''
        kind = first[5:].strip() if first.lower().startswith('type:') else 'general'
        lessons.append(f"From '{path.stem}' (opportunity type: {kind}):\n{saved[key]['lessons']}")
    current = {hashlib.sha256(p.read_text(errors='replace').encode()).hexdigest()
               for p in EXEMPLAR_DIR.iterdir() if p.suffix.lower() in ('.md', '.txt')}
    if set(saved) - current:  # drop lessons of edited or removed write-ups
        cache.write_text(json.dumps({k: v for k, v in saved.items() if k in current}, indent=1))
    if not lessons:
        return ''
    return ('\nMETHOD LESSONS FROM THE USER\'S FAVOURITE ANALYSES (teaching material, not evidence; do not import '
            'their facts or conclusions):\n' + '\n\n'.join(lessons) + '\n')
