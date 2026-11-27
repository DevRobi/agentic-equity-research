# AI investment screener — draft specification

> Scope update, 24 October 2026: v0 includes only the two Sid strategies: high-quality businesses under panic selling (large or small), and businesses before material improvement. Other strategies below are a future backlog. GPT-6 Luna is the selected LLM. See [revised data and AI plan](equity_research_v0_data_and_ai.md).
Based on the user's supplied Methodology Basics. Draft dated 2026-10-19.

## Purpose

Surface a manageable queue of global equity opportunities for human research, primarily over a 3–5 year holding period. Preserve IBKR TWS and Excel as the portfolio/watchlist tools. The screener proposes research candidates; it does not execute trades or imply verified alpha.

## Design principles

- Separate strategy-specific screens; a single composite score can hide fatal weaknesses.
- Use deterministic calculations for financial filters and valuation. Use AI to extract, compare and interpret source evidence.
- Distinguish reported facts, management statements, calculated values, model inferences and investor assumptions.
- Missing data means unknown, not zero or automatic rejection. Route potentially interesting incomplete cases to review.
- Every material conclusion requires dated source evidence. Unavailable licensed content must be marked unavailable.
- Price declines, low multiples and management optimism are discovery signals, not proof of mispricing or quality.
- Treat broad claims about passive investing, the demise of cigar-butt investing, or special-situation efficiency as hypotheses, not hard-coded facts.
- User-provided historical examples and performance figures are unverified illustrations, not calibration targets.

## Strategy lanes

### 1. Improving businesses

Intent: identify average-to-good or good-to-great business transitions before they are fully recognized.

Discovery: operating-margin and cash-conversion changes; segment mix; utilization; capacity commissioning; customer wins; unit economics; balance-sheet repair.

Evidence: compare several periods; reconcile organic versus acquired growth; distinguish structural improvements from commodity cycles, FX, accounting changes and one-off cost cuts. Determine what was already disclosed or anticipated.

Size: below USD 10 billion market cap is a preferred region from the notes, not a universal cutoff. The USD 300–500 million revenue reference needs clarification before being used as a minimum, maximum or target band.

### 2. Quality at a depressed valuation

Discovery: deterioration in valuation or price combined with resilient operating indicators.

Evidence: retention, pricing versus volumes, market position, competitive responses, capital intensity and incremental returns. Explain the reason for pessimism and test for permanent impairment.

Valuation: normalized cash generation, scenarios and reverse valuation; do not infer cheapness from a historical multiple alone.

### 3. Underfollowed small companies

Discovery: market cap below USD 1 billion; positive or improving earnings/cash generation; balance-sheet capacity; potentially attractive valuation.

Evidence: ownership, minority-shareholder treatment, dilution, related-party transactions, customer concentration, industry health and capital allocation.

Liquidity: record turnover and spreads where available; do not automatically discard illiquidity, which the user explicitly allows. Position feasibility remains a human decision.

### 4. Special situations

Discovery: announced mergers, spin-offs, restructurings, asset sales, tenders, special distributions, activism and liquidation proposals.

Event record: announcement source; current legal stage; approvals and financing conditions; proposed consideration; expected timeline; failure case; remaining obligations.

Do not treat proposed consideration, timing or completion as certain. Calculate success, delay and failure scenarios separately. Distressed debt requires a separate instrument and capital-structure module and is outside the initial equity MVP.

### 5. Dominant businesses in emerging markets

Discovery: strong local business position, cash generation and potentially attractive valuation relative to economically relevant peers.

Evidence: governance, shareholder rights, capital allocation, debt and revenue currency exposures, regulation, capital controls and repatriation constraints.

Country exclusions must be an explicit user-approved list. Do not infer blanket exclusions from generalized political descriptions or treat a US valuation gap as proof of mispricing.

### 6. Biotech liquidation candidates

Discovery: evidence of a liquidation or capital-return process, potentially combined with a discount to realizable net assets.

Evidence: unrestricted cash; cash burn through the expected distribution date; debt; leases; severance; wind-down costs; contingencies; dilution; shareholder approvals; management incentives.

Clinical drug valuation and biotech shorting are separate specialist workflows, excluded from the initial MVP.

## Separate strategy modules

QDVE comparison, leveraged ETF timing, put selling and discretionary macro are not scored as individual-company value candidates. Any later implementation requires its own objective, data, risk model and evaluation. ETF performance is not used as a hurdle until dates, currency, distributions and methodology are verified.

## Candidate output

Each candidate card contains:

1. Issuer, listing, currency, security identifier and price timestamp.
2. Strategy lane and exact reason it was surfaced now.
3. Material evidence with source links, publication dates and relevant passages.
4. Financial history and explicitly defined calculations.
5. Quality assessment: evidence for, evidence against and unknowns.
6. Valuation scenarios and assumptions; no unsupported precise target price.
7. Catalyst status where relevant, including delay and failure cases.
8. Strongest disconfirming evidence and structural-decline checks.
9. Data quality, freshness and coverage gaps.
10. Next research question and status: investigate, monitor, pass, or insufficient evidence.

Present quality, improvement, valuation, catalyst and evidence confidence separately. Ranking determines research priority, not probability of investment success. A governance or solvency red flag must remain visible regardless of other scores.

## Data architecture

Inputs: permitted financial-data exports or APIs, original filings and issuer announcements, licensed news and transcripts where accessible, user notes and optional IBKR/Excel lists.

Keep issuer identity distinct from listings and share classes. Preserve fiscal periods, currencies, accounting standards, original-language passages and publication timestamps. Store original and restated figures separately where available.

Pipeline: ingest → identify issuer/event → validate and calculate → run strategy rules → retrieve evidence → generate candidate card → human review → record outcome.

Maintain dated observations. A fresh event should update an existing candidate rather than repeatedly generate the same idea. Monitor source failures explicitly.

No automatic subscription purchases, scraping of authenticated products, or assumed programmatic rights. An existing Capital IQ or broker subscription does not itself establish API entitlements.

## MVP proposal

Start with improving businesses and quality-at-depressed-valuation candidates. Those share much of the same financial and document infrastructure. Add small-company coverage once data completeness is understood; implement event situations separately.

Stage 1: agree data access and build a small representative evaluation set including successes, failures, rejected ideas and incomplete records.

Stage 2: implement reproducible numerical filters and evidence-linked candidate cards. Review a small weekly queue, initially around five names as a configurable attention budget, not a forced quota.

Stage 3: broaden discovery only when extraction accuracy, source coverage and human usefulness are adequate. Add strategy-specific modules independently.

Initial output can be a local research report; Excel export can be added when requested. No production data integration has been implemented by this specification.

## Evaluation

Measure extraction accuracy, citation correctness, stale-data incidence, duplicate rate, missed known candidates and useful candidates per review hour. Compare a numerical screen alone with the same screen plus AI review to test incremental value.

Keep selected and rejected candidates with their original reasoning. Historical performance tests need point-in-time financials and universe membership, delisted companies, realistic availability lags, FX treatment, costs and factor comparisons. Historical LLM knowledge can leak later outcomes even when input documents are date-limited; prospective records are essential.

Early process improvements are not evidence of durable alpha. A 3–5 year investment horizon requires longer evaluation and intermediate, falsifiable business forecasts.

## Inputs needed before implementation

- Financial data available in machine-readable exports or through an authorized API; particularly whether Capital IQ access is actually available.
- First markets and explicit country exclusions.
- Whether to include banks, insurers, property companies and other sectors requiring different financial templates in the first version.
- Optional examples of attractive candidates and false positives, evaluated using information available at the time.
- Clarification of the revenue-size preference and desired weekly review capacity.
