# Agentic Equity Research v0 — affordable data and AI screening

Research date: 19 October 2026. Vendor documentation reviewed; paid datasets have not been tested. Prices are USD, personal-use offers unless stated, before taxes. This document supersedes prior provider and budget choices.

## 1. Scope

Only two strategies are active:

1. **Quality under panic selling:** large or small businesses with durable economics, priced attractively after pessimism, controversy or selling pressure. Oversold price action is a discovery signal, not evidence of undervaluation or quality.
2. **Businesses before material improvement:** average businesses becoming good, or good businesses becoming great, before sustained earnings, cash flow or business-quality improvements are fully reflected in price.

Microcaps belong in either lane when appropriate; quantitative cheapness alone is insufficient. Special situations, macro, biotech speculation, leveraged ETFs and options are outside v0. Retain configurable geographic eligibility and specialist-sector exclusions.

## 2. GPT-6 Luna decision

Use the direct OpenAI API with `gpt-6-luna`. Use `reasoning_effort: none` for the high-volume retrieval, extraction and memo pipeline, and keep the model ID configurable for future benchmarks. Model cost does not establish research quality, and cheap tokens are not permission to analyze every irrelevant document.

The current official Flash tariff lists uncached input/output prices per million tokens of $0.30/$1.20 at peak and $0.15/$0.60 off-peak. Budget at peak rates. An illustrative 20 million uncached input tokens plus 2 million billed output tokens costs $8.40; this is arithmetic, not a workload forecast. Include reasoning output, retries, search and other paid services in actual accounting. Start with a $10 monthly application cap.

[GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) supports Chat Completions and JSON mode. Validate every result against evidence IDs, exact quotations and deterministic calculations. Retry bounded failures; do not accept empty or truncated output. There is no DeepSeek fallback.

## 3. Lowest-cost data options

| Source | Relevant advertised price | Fit and limitations |
|---|---|---|
| EODHD | Fundamentals $59.99/month; world EOD $19.99/month; annual totals $599.90 and $199 | First global vendor to test. Fundamentals and price history are separate entitlements. Combined subscription availability must be confirmed before relying on their sum. |
| EODHD All-in-One | $99.99 monthly or $999.90 annually | Simpler bundle, but exceeds the total monthly budget once AI/hosting are included; annual equivalent leaves little headroom. |
| FMP | Global Ultimate $99/month equivalent, billed annually | Alternative for comparison; lower tiers are US or US/UK/Canada, not equivalent global access. |
| Twelve Data | Grow page lists $79/month, $66 annual equivalent | Potential alternative, but lower-selector prices and market entitlements vary; verify the exact quote and required exchange/fundamental access. |
| SimFin | Free; Start $15/month equivalent billed annually | Useful US supplement. Pricing page advertises 5,000 US stocks; not verified as a global substitute. Free bulk history is delayed. |
| Alpha Vantage | Free allowance: 25 calls/day | Useful spot checks/prototype; inadequate for broad recurring global screening at this allowance. |
| Yahoo via yfinance | No library subscription fee | Personal prototype/fallback only; unofficial integration, no contractual completeness/reliability assurance. |
| Regulators and issuer IR | Generally no subscription for public access | Original filings and reports; normalization, discovery and maintenance are our responsibility. |

Sources: [EODHD pricing](https://eodhd.com/pricing), [FMP plans](https://site.financialmodelingprep.com/pricing-plans), [Twelve Data pricing](https://twelvedata.com/pricing), [SimFin pricing](https://www.simfin.com/en/prices/), [Alpha Vantage](https://www.alphavantage.co/premium/), [yfinance project](https://github.com/ranaroussi/yfinance).

EODHD's [fundamentals documentation](https://eodhd.com/financial-apis/stock-etfs-fundamental-data-feeds) describes international statements and company data, with uneven history and missing fields. Its large ticker count includes instruments other than operating companies and does not establish complete small-cap financials. Prefer its recommended versioned endpoint for new integration; test schema changes. Bulk-fundamental access is not assumed from an ordinary plan.

Twelve Data weights endpoints differently: a financial-statement query can consume substantially more credits than a price query. Confirm automated non-display research rights for the chosen plan. Do not interpret an exchange appearing in a reference list as permission to retrieve its full data.

SimFin's published terms require deletion of downloaded data and backups after cancellation. This matters for an enduring research archive. StockAnalysis explicitly says it has no programmatic API, so its inexpensive website is not an automation substitute. [SimFin terms on pricing page](https://www.simfin.com/en/prices/), [StockAnalysis API policy](https://stockanalysis.com/help/faq/api-access/).

**Recommendation:** test EODHD first; retain Capital IQ during validation. The least expensive free approach has more engineering work and weaker global consistency. No tested evidence yet establishes a cheap vendor as a full Capital IQ replacement.

## 4. Filings: build a free-source layer

| Market | Starting source | Integration distinction |
|---|---|---|
| US/SEC filers | [EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | Submission metadata and XBRL facts; raw documents support detailed verification. |
| Japan | [EDINET API v2 guidance](https://disclosure2dl.edinet-fsa.go.jp/guide/static/disclosure/WEEK0060.html) | Registered API key; statutory reports. Do not confuse with the separate TDnet timely-disclosure service. |
| South Korea, if eligible | [OpenDART](https://opendart.fss.or.kr/intro/main.do) | Original disclosures and financial information; key-based endpoints, local accounting/period mapping. |
| UK | [FCA NSM](https://www.fca.org.uk/markets/primary-markets/regulatory-disclosures/national-storage-mechanism) | Free public search/download; no assumed real-time RNS bulk API. |
| EU | National repositories and issuer IR; [ESEF](https://www.esma.europa.eu/issuer-disclosure/electronic-reporting) | Structured annual reporting format, not a unified feed. |
| Canada | [SEDAR+](https://www.sedarplus.ca/) and issuer IR | Public documents; automated bulk access must be checked. |
| Australia | [ASX announcements](https://www.asx.com.au/markets/trade-our-cash-market/announcements) and issuer IR | Free public viewing differs from licensed real-time feed access. |
| Other eligible markets | Issuer IR and local exchange/regulator | Add country adapters only after validating availability and access terms. |

Start with holdings and a limited shortlist. Fetch annual/interim reports, earnings releases, presentations and available transcripts. Do not attempt to build a normalized financial database by OCR-ing every global company's history on day one. Paid standardized financials serve broad discovery; original reports verify candidates and provide leading operational evidence.

## 5. Budget and Capital IQ replacement path

A conditional EODHD fundamentals-plus-EOD combination totals $79.98/month, or $798.90/year ($66.58/month equivalent). The annual plan requires upfront payment. GPT-6 Luna usage is metered separately at current OpenAI API rates, with local execution and backup/storage added as needed. Hosting figures are estimates, not offers. Combined-plan purchase/support and licensing are unresolved; do not describe this combination as a confirmed available bundle.

For a confirmed single-plan route, All-in-One annual-equivalent plus $10 AI and $5 reserve is about $98.33/month before tax, using existing compute. It is too close to the ceiling for a comfortable always-on deployment.

Therefore keep Capital IQ exports while testing, start locally, and choose an annual commitment only after sample validation. A $0-data prototype is possible with official sources and free tools, but it will not provide equally complete automated global coverage.

The replacement target is the subset we need: company directory, listing identifiers, financial history, daily prices/corporate actions, primary documents and research records. Do not promise equivalent consensus estimates, ownership, segments, transaction comparables, point-in-time history or analyst support.

Test 40–50 companies across the actual target countries and sizes. Include illiquid small companies, ADRs, dual listings, recent IPOs, restatements and non-December fiscal years. Compare at least ten critical financial/price observations per company with primary reports and Capital IQ, resolving definition differences rather than treating either vendor as infallible.

Measure field coverage, stale periods, update delay, identifier errors, raw versus adjusted prices, split/dividend handling, currency and unit errors, and historical completeness. Map GBp versus GBP, ADR ratios, diluted shares, consolidated versus parent accounts and YTD versus standalone quarters. Save issuer/security/listing identities separately. Build the universe from exchange listings, not just companies with available fundamentals; retain a missing-data queue.

Retire Capital IQ only when the replacement supports the required workflow over at least one reporting cycle, with known gaps documented. Keep lawful snapshots with publication and ingestion dates; present-day restated data cannot support a credible historical point-in-time backtest by itself.

## 6. Exact role of AI in screening

| Step | Deterministic processing | GPT-6 Luna's task | Human review |
|---|---|---|---|
| Identity and evidence intake | Map identifiers; deduplicate; normalize periods and currencies | Suggest ambiguous entity matches and extract cited facts | Approve ambiguous mappings |
| Broad discovery | Compute growth, margins, returns, leverage, drawdowns, valuation | Classify business models and detect qualitative leads from new documents | Set universe and exclusions |
| Quality assessment | Show multi-year economics and cash conversion | Find evidence of loyalty, retention, switching costs, pricing power and competitive advantage | Decide whether the moat is durable |
| Panic diagnosis | Detect price/volume/relative-performance changes | Explain the event; separate temporary stress from structural damage; compare competitors | Judge downside and uncertainty |
| Improvement discovery | Track leading metrics and financial changes | Identify causal mechanisms before reported earnings improve | Assess feasibility and industry dynamics |
| Longitudinal comparison | Align successive reports and metric definitions | Detect changed wording, delayed milestones and contradictions | Resolve material inconsistencies |
| Valuation | Calculate scenarios, reverse valuation and sensitivity | Propose sourced operating assumptions and challenge optimism | Approve assumptions and required return |
| Research prioritization | Keep separate dimensions and evidence completeness | Draft concise case, countercase and missing information | Investigate, monitor or pass |
| Monitoring | Detect new evidence and breached thresholds | Explain implications for the saved thesis | Revise thesis or investment decision |

The output is a dated research card, not an automatic buy signal. Required fields: strategy, trigger, quality evidence, mechanism, strongest counterevidence, financial bridge, valuation scenarios, balance-sheet risk, falsifiers, sources, missing data and next milestone. Each material claim needs a supporting passage. Missing evidence is not a low-quality score and a model's confidence is not a calibrated probability.

### Lane A: quality under panic selling

Maintain an evergreen quality watchlist, while allowing new candidates from the broader universe. Initial numerical triggers can include a 20–30% drawdown, severe sector-relative underperformance, unusual volume, or a low historical valuation percentile. These are illustrative research thresholds to calibrate, not validated alpha signals. None should be a universal hard gate.

Calculate consistent split-adjusted price changes, and use an explicit dividend/total-return convention for relative performance. Illiquid/stale prices can mimic distress. RSI can be an optional queue tag, never proof of cheapness. A company down 50% may still be expensive against impaired earnings.

AI should answer: What caused the repricing? Did unit economics, customers or competitive position deteriorate? Can the balance sheet survive? What supports normalized earnings? What would prove the temporary explanation wrong? Seek customer/competitor disclosures and repeated realized results, not just management assurances. Small companies receive extra governance, dilution, liquidity and customer-concentration checks.

### Lane B: businesses before material improvement

Run an event-based discovery path alongside numerical screens, so lack of current earnings growth does not exclude the intended opportunity. Read for capacity commissioning, qualification/customer wins, product mix, distribution, recurring revenue, pricing resets, operating leverage and industry supply constraints.

For each lead, require the chain:

**Observable change → operating KPI → margin/capital effect → cash flow per share → valuation implication.**

Record the earliest dated evidence, expected lag, dependencies and a disconfirming observation. Compare management's plan with actual implementation and external evidence. Backlog may cancel; new capacity may lack demand; price increases may reduce volumes; cyclical margins may be temporary. AI must surface these alternatives.

Example: a factory's completion is a lead. Customer qualification, orders and utilization provide stronger evidence. Code models utilization and contribution margin; AI explains the evidence and weaknesses. The human decides whether the expected payoff compensates for the risk.

For either lane, show returns under unchanged, higher and lower valuation multiples. Multiple expansion is a possible outcome, not a prerequisite secretly embedded in the base case. Without reliable consensus, label the case a hypothesis about mispricing rather than a demonstrated disagreement with market expectations.

## 7. Operating cadence and evaluation

- Daily: update available prices, filings and event triggers; prioritize holdings and active cases.
- Weekly: review a bounded queue from both lanes, including candidates with incomplete numerical data.
- After results: refresh financials and compare the thesis with new evidence.
- Monthly: audit missing coverage, model costs, false alerts and rejected candidates.

Use historical cases with information cut off at the decision date, including failures, and an unseen evaluation set. Measure citation support, extraction errors, useful-candidate rate and research time saved. Forward-track selections against appropriate global/sector benchmarks and a basic non-AI screener. Avoid optimizing thresholds to a handful of successful examples. More coherent narratives do not establish alpha.

## 8. Implementation order

1. GPT-6 Luna adapter and versioned evidence schema, with a small extraction/synthesis benchmark.
2. Capital IQ importer plus an interchangeable vendor interface for issuer lists, financials, prices and corporate actions.
3. EODHD sample validation; exact subscription combination and rights verification.
4. Original-source connectors for holdings and research candidates.
5. The two screening lanes and evidence-linked review queue.
6. Gradual Capital IQ retirement after measured acceptance, not before.

No API accounts, subscriptions or live services were created by this research update.
