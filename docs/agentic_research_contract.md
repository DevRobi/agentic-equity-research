# Agentic research contract

This implements the corrected “Agentic Research Motivation” document supplied on November 4, 2026. It is the mandate for new `agentic-v3` runs. Archived `standard`, `independent-v1` and `autonomous-v2` research remains distinguishable.

## Why this system exists

- Investigate underfollowed businesses before improving economics become obvious in financial statements, and extremely cheap securities with credible value realization.
- Prefer smaller companies, especially below USD 2 billion when measured on a dated, currency-consistent basis. Bigger companies remain eligible. Capital IQ or another upstream screen sets investability, revenue and balance-sheet eligibility; the research workflow does not require already excellent growth, profitability or ROIC.
- Preserve original filings, industry and competitor material, exact attributed evidence and reusable notes. A permanent corpus supports repeated research without pretending that every document fits into one model context.
- Translate qualitative developments into explicit operating assumptions, capital requirements, cash generation and per-share value. Models estimate missing future variables rather than declining to value the business.
- Rank ideas for human attention. The program does not accept an investment, size a position or execute a trade.

## Behavior and implementation

| Requirement | Implemented behavior |
| --- | --- |
| Two opportunity types | `research_portfolio` classifies material improvement, cheap with realization, both or neither. Governance, capital allocation and concrete realization matter. |
| Permanent searchable evidence | Originals and source notes persist in SQLite/archive files. `retrieval` maintains incremental FTS and local multilingual E5 vectors, rechecks permissions, retirement, company scope and cutoff at query time, and reports keyword-only fallback honestly. |
| Research beyond a fixed context window | Full documents are read separately. Bounded recent notes plus question-specific original passages enter synthesis. Omitted notes remain stored and searchable. |
| Valuation request efficiency | Valuation receives reading notes and all diligence-cited exact excerpts once. Duplicate passage arrays, repeated excerpt text and uncited retrieval excerpts are omitted from that request, with coverage recorded; the full originals and notes remain saved/searchable. Financial extraction uses issuer notes without the entire diligence packet. |
| Retry costs | Source-error logs alone do not invalidate otherwise identical financial-anchor, classification or forecast caches. Financial repairs can return changed fields for merge, validation and recalculation. HTTP 520 stops with a saved-work message and does not trigger an automatic paid retry. Local reservation amounts are not provider charges; missing usage on failed requests does not establish that they were free. |
| Diligence | Fourteen standing investment questions plus up to six company-specific questions. Answers must quote original passages or original-verified reading-note support. Mistyped references can be repaired only by an unambiguous original quotation; unverifiable compound answers are withheld as unresolved. Raw provider responses remain auditable. |
| Learning from examples | NVR, Quilmes/Quinsa, Micron and Coherent method summaries are isolated teaching material. Full original writeups were not present in this workspace. The system does not claim to have read or trained weights on them. |
| Independent issuer research | User-authored issuer theses, illustrative target prices/backtest outcomes, investment pitches and analyst recommendation pages do not enter issuer evidence. Teaching examples have no evidentiary source IDs. |
| Numerical valuation | Agent-selected Bear/Base/Bull operating DCFs and a separate numerical No improvement counterfactual. Source facts, assumptions and deterministic calculations stay separate. |
| Forward economics | New runs use ten explicit forecast periods, including a possible initial stub. Each scenario explains the business transition, adoption/scale, future margins, reinvestment, funding/dilution and sustainable terminal economics. Historical losses calibrate the baseline and cash runway; they are not a ceiling on future cash generation. Missing forecasts are estimated, not treated as permanent zero cash flow. |
| Cash-generation and funding audit | Code reports the first positive FCFF year, peak cumulative FCFF deficit and an indicative funding gap after reported cash. The gap excludes interest, debt maturities, restricted cash and financing receipts and is not deducted again from enterprise value. Failure to reach positive FCFF requires an explicit economic explanation. |
| Economic challenge | Analyst reconciliation receives calculated peak revenue, operating break-even revenue, revenue at full uptake within the selected funnel, and separate market-unit, net-price and fixed-cost sensitivities. Mechanical sensitivities hold other inputs constant and are not selected forecasts or requested target prices. Material challenges require a correction or a specific reason for retaining the input; uncertainty wording alone is insufficient. |
| Publication recovery | Discovered DOI/PII identifiers can be matched exactly to NLM records when publisher pages are undated, revised or inaccessible. The independently dated original PubMed abstract is saved as an excerpt with identifier provenance; the rejected publisher page is not admitted. Historical cutoffs still apply. Rejected scholarly leads from the job's own unanswered filing questions can be retried without another Exa search. |
| Failure-case resilience | Existing-business economics are modeled without the proposed transformation. Principal protection is an objective to test, not a promise. Unsupported protection claims are rejected when the modeled failure value or return contradicts them. |
| Holding-period IRR | Code derives exit equity/per-share price from an explicit future operating metric, assumed multiple, net claims, other assets and dilution, then calculates dated shareholder IRR including assumed dividends. Present DCF fair value is not silently treated as a future exit price. |
| Analyst debate | Opportunity, downside and valuation analysts receive separate contexts. One model reconciliation applies or rejects their arguments and recalculates; separate memo challenges precede final revision. These are role contexts using the configured model, not independent providers or calibrated probabilities. Material disagreements persist. |
| Ranking | Cases with supported modeled failure resilience rank first; the disclosed within-tier score combines evidence, realization, governance, base upside and No improvement value/price. Displayed scenario returns remain assumptions, not expected returns. |
| Durable history and human judgment | Every new agentic publication is versioned; latest rankings point to a version. Watch/Shortlist/Reject decisions and human notes attach to that exact version. |
| Recurring updates | Opt-in local worker collects, indexes and reads new sources daily, and queues full research every 7, 14 or 30 days for explicitly selected companies. Expiring leases, queue deduplication and saved checkpoints support retries. The computer must remain running; reopening the app resumes configured schedules. |
| Deterministic quality/panic screen | The existing positive-FCF quality screen stays separate from agentic research and uses no AI for its threshold calculation. |

## Limits kept explicit

- A strategy hypothesis about market inefficiency is not a proven source of excess returns. The document’s BME/OMER outcomes and asserted per-stock costs are not validation results or targets for the model to reproduce.
- Point-in-time runs use original publication dates, hashes and dated price bars. Publisher revisions and latent later model knowledge cannot be completely excluded; this is not proof of a blind historical experiment.
- The operating model and exit valuation use simplified financing/dilution assumptions. They are not a complete funding, tax, options or capital-structure simulation. Negative outcomes and zero modeled equity values remain valid.
- Ten explicit periods do not guarantee that an improvement succeeds. Analyst reviews test whether zero values reflect economic failure rather than an arbitrary short horizon or repeated launch-period economics. Terminal assumptions must consider competition, product/asset life and replacement investment. Earlier five-period saved models remain archived and labeled; a new run is needed to apply the revised model.
- Retrieval is selective, not exhaustive. Original sources can be missing, inaccessible or ambiguous. Keyword fallback is labeled when local vector processing fails.
- Source reading, web search, diligence and analyst reviews incur actual usage-dependent costs. No fixed eight-cent-per-stock cost or portfolio-scale performance claim is assumed.
- The durable queue supports broad imported universes, but a 2,000–5,000-stock production workload has not been benchmarked here.
- Recurring paid work is disabled until the user enables a company set and cadence. No broker or outbound messaging integration is included.
