# Business improvement research v0

The Streamlit **Businesses before improvement** tab maintains its own universe. Import a Capital IQ Excel/CSV screen (map ticker and optional name), or paste a few test tickers. The $100M–$12B revenue screen is upstream, in a consistent base currency; this module does not reapply it or require quantitative improvement.

## Run

1. Add tickers, select the companies, and enter a contact email for SEC requests.
2. Collect documents. Exact SEC ticker mapping retrieves up to two annual, three quarterly and three event reports from recent submissions; selected Exhibit 99 earnings releases are downloaded too. The source text and document hashes are archived locally.
3. For non-SEC listings, enter dated official IR/exchange PDF or HTML document URLs. For a single company, optionally supply up to three related SEC tickers and dated official industry/customer/supplier sources. A supplied ticker does not establish a commercial relationship.
4. Supply an OpenAI key in the password input, or set OPENAI_API_KEY. The input is held in the browser session and passed to the backend, not saved in SQLite. SEC_USER_AGENT may supply the contact identity. EQUITY_RESEARCH_OPENAI_MODEL defaults to gpt-6-luna. The optional EQUITY_RESEARCH_MONTHLY_AI_CAP guard is off by default (0); a positive value opts in. Historical reservations are not the provider balance.
5. Run/continue research. Each run reads at most the selected section budget per company. Successfully read sections are reused, failed sections can be retried, and expired job leases are reclaimable. Two additional model calls synthesize and challenge a thesis once supported mechanisms exist.

## Reasoning stages

- **Evidence reader:** all collected document text is split into 12,000-character sections. Reads dated sections in order, extracts business baseline and mechanisms, matches exact quotations, and distinguishes proposals, construction, qualification, shipping and realized results. No screen on historical margin growth determines which company is read.
- **Thesis analyst:** connects a change to issuer exposure, operating KPIs, margins/FCF, capital needs and per-share outcomes over 2–3 years. Separates cyclicality from structural improvement and identifies dependencies. Does not assert that the market has missed the opportunity without evidence.
- **Skeptical reviewer:** challenges materiality, execution, competitive supply, funding, dilution, peak-cycle extrapolation and missing evidence. Produces contrary evidence and specific next checks.
- **Ranking:** five subjective 0–5 dimensions (evidence, materiality, durability, execution, early signal), sum ×4; capped by the reviewer and at 50 when collected sections are not all read. Insufficient verdict or no cited claims scores zero. This is research priority, not probability, alpha or expected return. Never compare a partial research result as though it had exhaustive coverage.

Outputs include exact quotations and document links, mechanism chain, stage, risks, falsifiers, observable milestones, gaps, next sources, coverage and a downloadable JSON report. Reports are timestamped and history is retained; the latest is displayed.

## Boundaries

This is a bounded evidence-reading workflow, not exhaustive autonomous web search. It does not yet discover all customer/supplier relationships or fetch sources proposed by the reviewer. SEC discovery is restricted to the recent submissions endpoint; older archive files, global exchanges, full transcripts and news feeds are not automatically enumerated. Supplemental undated sources cannot establish novelty. Text extraction can lose tables, and scanned PDFs need OCR. Full section coverage means the collected set, never all information about a company. Synthesis uses at most 60 mechanism observations (omissions are reported). No backtested predictive accuracy is claimed.

No production AI thesis has been validated without a configured API key. Automated tests use deterministic provider responses to verify the workflow, quotation rejection, resumability, collection failures and storage isolation.

## Expanded evidence sources and asymmetric outcomes

The Saved sources panel stores per-company source configurations:

| Connector | Access and use |
|---|---|
| SEC discovery | Company and up to three related-company tickers. Optional prefixes `customer:`, `supplier:`, `competitor:` record relationship labels; actual relationships still need evidence. |
| RSS/Atom | Company IR, competitor news, regulators and industry news. Fetch up to eight recent article links per source per refresh. Failed article fetches retain explicitly labeled summaries when available. |
| Document | Public HTML/text PDFs: annual reports, investor days, product documentation, customer case studies, regulatory decisions, tender awards, patent/technical publications and industry studies. URLs must be supplied. |
| Transcript | Public transcript URLs or uploaded PDF/text; no subscription-provider or audio-transcription integration. |
| Research | Buy-side/sell-side, activist, short or independent research via public URL or upload, with perspective/conflict notes. No paywall bypass. |
| FRED | Series ID to public CSV endpoint; current vintage, last 240 observations, units/meaning supplied in notes. Not a point-in-time backtesting feed. |
| Economic CSV | Public CSV or uploaded CSV from statistical agencies or industry sources. No generic API adapter for every agency. |
| Valuation | Optional current Yahoo context with explicit quote/reporting currencies, cash/debt, market cap and vendor ratios. Not filing-verified and not a complete downside model. |

Official feed directories: https://www.federalreserve.gov/feeds/feeds.htm and https://www.bls.gov/feed/ . FRED series metadata is available at https://fred.stlouisfed.org/ . Choose economically relevant sources per issuer instead of ingesting unrelated macro news. These connectors are on-demand, not scheduled monitoring or autonomous global web discovery.

Source type, perspective, relationship, dates, retrieval time and text scope accompany the evidence. Labels are user supplied, not certifications of accuracy. Repeated identical documents are deduplicated by archived content; syndicated coverage is not automatically resolved to its ultimate origin and must be treated cautiously by the model.

New reports require base, bull, thesis-fails and severe-downside narratives plus a separate downside assessment (supported, mixed, unverified or fragile), evidence and missing inputs. A supported assessment needs citations and a dated valuation. This schema is a guardrail, not proof of protection. The reviewer is instructed not to manufacture generic risks, to recognize credible upside, and to justify score reductions with specific weak links. Business-improvement priority and downside resilience remain separate; they are not a joint calibrated probability.

## Source management (2026-10-21)

The researched company registry lives in `config/improvement_toy_universe.json`; industry comparators and regulator sources are in `config/improvement_context_sources.json`. `scripts/seed_improvement_candidates.py` installs them idempotently without touching the quality lists or collected evidence. The app's source-management panel shows saved validation and latest collection failures, with selected-company or whole-universe discovery/collection.

- `sec`: issuer CIK → recent submissions → two annual, three quarterly and three event filings, plus up to two Exhibit 99 documents per event. Industry comparator collection is limited to one annual and one other recent filing. The contact address is stored locally in `improvement_settings`.
- `index`: fetch the researched IR/report/news index, archive an explicitly labeled index excerpt, discover up to eight relevant links on collection, fetch linked reports/articles and register/collect discovered RSS feeds. Uses static HTML; it does not execute publisher JavaScript. Linked PDFs may use issuer document CDNs. HTTP errors and missing links are coverage gaps.
- `rss`: fetch recent RSS/Atom entries and try their full articles; failed article downloads retain labeled snippets where available.
- `news_search`: company-name Google News RSS query. Store snippets as discovery leads only; no claim to have read the underlying article. Check issuer identity and syndication before treating a lead as evidence.
- `document` / `transcript`: public HTML/text PDFs, including official prepared remarks and call transcripts. No automatic audio transcription or paid research access.
- `fred`: selected broad demand/input-price series. A maintenance/error page is a failure, not economic data.
- Industry comparator sources are analyst-selected context, not verified customer/supplier relationships. Geographic and business-model differences must be assessed.

`python scripts/discover_improvement_sources.py` rechecks the researched issuer indexes and expands a bounded set of links without AI calls. Optional ticker arguments restrict the run. `--indexes-only` avoids revalidating previously successful terminal sources. This does not perform general web search; new issuer domains still need identification.

`python scripts/collect_improvement_sources.py` fetches a bounded starter batch. Add `--all-sources` for every registered source, or `--tickers AAOI PDD` to restrict it. `--skip-collected` is only for bootstrap/resuming a first collection and skips any previously attempted source; omit it for updates/retries. Content hashes prevent duplicate evidence from repeat downloads.

No background schedule or push alert has been enabled. Collection/discovery runs on demand. Verification status refers to HTTP/feed/text retrieval, not completeness, financial accuracy or independent corroboration. Index dates are not invented; unknown publication dates remain unknown.

### International filing routes

The initial twelve non-US listings now have explicit issuer mappings in
`equity_research/international_filings.py`, persisted as `exchange` sources. Selecting
**Collect saved sources** runs these routes; **Collect evidence** registers the route
and then runs the same saved-source collector. Known global issuers no longer require
an SEC listing or an SEC contact email for their own reports. US-listed foreign
issuers retain their SEC 20-F/6-K sources.

- Japan: TDnet exact security-code filtering, last seven calendar days, maximum five
  index pages per day, plus JPX/issuer reports. EDINET API is not enabled without its key.
- Taiwan: TWSE exact company-code monthly revenue, preserving raw fields and ROC dates,
  plus official financial-report PDFs. Monthly revenue is labeled an excerpt, not a filing.
- Spain: Aena's CNMV issuer filings; only official document endpoints are selected.
  ESEF ZIP extraction is not implemented; existing issuer PDF sources remain available.
- Italy: issuer-filtered eMarket STORAGE disclosures and PDF attachments.
- France / Oslo: issuer-specific Euronext announcements, plus official IR reports.
- Singapore: issuer announcements and SGX filing attachments.
- Canada, Argentina, Poland and Airbus: official issuer reporting routes supplement
  SEDAR+, CNV, ESPI/EBI and Euronext/AFM portals. This does not claim direct API access
  to those interactive regulatory archives. SEDAR redirects may be rejected by the
  HTTPS-only downloader; official TVA financial reports remain the automated route.

Every collection is bounded, content-deduplicated, and records retrieval failures.
Coverage gaps contribute to research coverage warnings. No automatic scheduler or
exhaustive historical backfill is enabled. To refresh this specific universe without
model calls: `.venv/bin/python scripts/collect_international_filings.py`.
The latest run is saved in `config/international_collection_status.json`.

OpenAI credentials are read from `OPENAI_API_KEY` or the private local credentials
file outside the project (`openai_api_key`). A UI key is an optional override. Authentication was checked
without a billable model request; collection does not call the model.

### Structured document processing

`Run / continue research` now prepares saved PDF/PPTX originals before model calls.
There is no need to recollect a successfully downloaded document. Alternatively use
**Document processing → Reprocess saved documents** to parse without paid research.
SEC HTML/text stays on the native extraction path. Uploaded PPTX is queued for this
same local parser (the initial simple extractor may show a failure until preparation).

Docling runs in `.venv-docling` (Python 3.12; `requirements-parsing.txt`), isolated
from Streamlit. It retains JSON, Markdown, element provenance and selected page images
under the data directory's `parsed/` folder. OCR is enabled for PDFs with low-text
pages, while digital text avoids unnecessary OCR. Each conversion has a five-minute
worker limit and a page-count check. First-use model weights require network access;
document parsing itself is local. Failed conversions retain previous extraction and
show a coverage gap. Scanned/non-English documents still require accuracy review.

Chunks group nearby prose within the same page/section; tables retain adjacent
context and repeat column headers when split. Every chunk has a stable ID and locator.
Reprocessing retires previous chunks from new research without deleting them, their
observations or existing reports. Changed chunks need fresh reading; unchanged parsed
documents are cached. Current report citations display page/block locations.

Visual pages remain explicit coverage gaps until a human reviews them. The UI displays
page images and accepts reviewed observations as attributed analyst excerpts. Optional
vision analysis requires environment variables `EQUITY_RESEARCH_VISION_BASE_URL` (API base including
`/v1` if needed), `EQUITY_RESEARCH_VISION_MODEL`, and `EQUITY_RESEARCH_VISION_API_KEY`; the endpoint must implement
OpenAI-compatible image chat requests and JSON output. It runs only on a button click,
shares the local model allowance (an estimate, not a provider billing guarantee), and
its output remains review metadata until a human verifies it. No vision provider is
configured automatically and no chart value is treated as verified solely because
an LLM produced it.

CLI: `.venv/bin/python scripts/reprocess_documents.py CCLD ACNT PESI VPG 6479.T`.
The initial active collection has many PDFs; initial parsing can take substantially
longer than subsequent cached runs. The UI provides document-level elapsed progress.

Streamlit file watching is disabled in `.streamlit/config.toml` to prevent code edits from disrupting research. Restart the server intentionally after code changes. Model requests use no client-side response timeout, set GPT-6 Luna `reasoning_effort` to `none`, and allow bounded transport/output and schema-correction retries. Completed sections remain resumable.

### Failure handling and resumability

Research now returns explicit `missing_data`, `needs_more_evidence`,
`configuration_needed`, `retry_needed`, or `busy` states instead of treating missing
inputs as a completed/ranked report. The latest outcome persists in the UI. Failed
sections remain in coverage and do not stop later readable sections; unread sections
are prioritized ahead of repeated failures. Three consecutive transport failures pause
that company rather than hammering a failing service. Authentication/billing/rate-limit
failures stop the company's run immediately.

Validated thesis and review results are checkpointed independently by a fingerprint
of the model, prompts, evidence and coverage. An interrupted review reuses the matching
validated thesis. New evidence invalidates the corresponding checkpoint. Concurrent
runs for the same company are excluded using an OS-managed lock; section leases renew
while waiting on long model responses. Bad/missing stored citations are omitted with
explicit evidence gaps, not replaced with invented facts. Unknown financial data
continues to mean unverified downside, not assumed profitability or protection.

These safeguards do not guarantee provider availability or factually correct model
interpretation; exact source validation and human review remain necessary.

## Full investment memos (October 22, 2026)

The default improvement research button now starts `equity_research.investment_memo` as a detached sequential worker. It reads all eligible saved text, grouped by document into approximately 36,000-character input batches. It reuses parsed originals and stores content/prompt/model-keyed checkpoints. Browser refreshes or a Streamlit restart do not stop the worker. A machine reboot or worker failure requires clicking resume; this is not an operating-system service.

The worker processes VPG, Minebea and other selected companies independently. Successful batches survive errors. Any failed reading batch withholds a new memo; later companies still run. Evidence digests are combined through bounded hierarchical reduction, without the legacy latest-60-observations cutoff. This reduction is lossy: all text entering the pipeline does not guarantee every detail survives synthesis. Exact quotes are validated, but citation matching does not prove the model's interpretation or arithmetic correct.

The result is a nine-part investment memo: investment thesis; business/competitive position; 2–3-year changes; earnings/cash-flow bridge; valuation/base/bull cases; thesis-failure downside; catalysts; falsifiers; judgment. A review pass precedes revision. Numerical scenarios need sourced baselines and explicit assumptions. Missing valuation or visual evidence remains a limitation, not an invented estimate. All raw claims, quotations and review feedback are retained internally; the normal UI and Markdown download show only the thesis. Legacy partial reports are opt-in diagnostics.

Reading all eligible saved text is distinct from collecting every relevant source. Unavailable documents, revoked permissions, future-dated sources, chart interpretation and collection gaps remain outside the processed-text count. The new workflow does not use the old per-section extraction read counter. Existing legacy results are not silently treated as fully researched memos. Large corpora can require hundreds of paid model calls; the reading-plan expander shows potential reading batches before cache reuse, reductions and retries.

Validation: 100 unit tests pass, including six full-memo tests covering complete input batching, resumability, failed-batch gating, hierarchical reduction, source permission/date filters and exact-quote enforcement. Streamlit AppTest renders the new button without exceptions. Live investment quality still requires reviewing generated memos.

### Citation and runtime repair (October 22)

New model calls use application-assigned passage IDs. The model returns `evidence_ids`; the app resolves each ID to an original source passage and validates it against the source. Unknown IDs and model-written quotations are rejected. Previously validated quote-based checkpoints remain reusable. This removes quote-copying as a transport requirement; it does not prove that a cited passage supports the model's interpretation. The review pass and human assessment remain necessary.

Two company jobs now run concurrently, each with a separate SQLite connection and the existing company exclusion lock. A request heartbeat records provider wait time every five seconds without imposing a response timeout. UI refreshes use their own read-only connections. Saved batches survive browser refresh and worker reload. The worker is still not an OS-managed service; a machine shutdown needs manual resume.

Historical verification (former provider): 107 unit tests passed; Streamlit AppTest passed. A limited-corpus CCLD integration test completed reading, nine-section memo generation, review and revision in four provider calls, with zero validation retries. A separate live evidence-reduction call also passed. These test outputs are isolated from the actual company reports; they are not full-corpus investment conclusions. Live research now uses GPT-6 Luna.

### Malformed JSON recovery

Model JSON parse failures now preserve the exact malformed content on the exception. After the shared provider retry, the memo request can regenerate valid JSON using the original evidence plus a precise format-correction instruction. All regenerated output still passes passage-ID, quotation and schema validation. Recovery is bounded to three memo-level attempts; no local punctuation repair or silent financial-value alteration is performed. Invalid content is retained in the validation diagnostics. Evidence reduction now displays pass and group progress.

Historical verification (former provider): 108 unit tests passed. An isolated integration test injected two malformed responses, then used a live correction call; the request succeeded and preserved the original evidence and numeric value. Existing company reading/reduction checkpoints were retained on restart. Live research now uses GPT-6 Luna.

## Retrieval research: question resolution and thesis memos

The research-library actions have distinct purposes. **Discover opportunity cards** produces a short initial hypothesis and diligence questions; that card is not a complete investment thesis. **Investigate open questions** retrieves against the previous card's questions, returns an explicit answer / partial answer / not found assessment for each, validates cited answers against retrieved source text, and makes one targeted local-search follow-up for unresolved questions. **Write investment memos** uses a separate ten-section buy-side thesis prompt, including a required section answering the prior card's questions and documenting evidence gaps.

## Dated market data and operating DCF (2026-10-28)

The document-first memo run now retrieves a separate Yahoo Finance snapshot for each company. It records the daily-bar price and date, market cap, shares, latest available debt/cash balance date, annual income/cash-flow history, provider trailing and forward ratios, and available analyst EPS estimate ranges. Quote and statement currencies must match; otherwise valuation is withheld until a dated FX bridge is available. These are vendor figures, so reconcile material disagreements with original filings.

The app calculates annual P/E, P/FCF, P/sales, EV/EBITDA, EV/EBIT and FCF yield from the dated snapshot. It also displays Yahoo's provider-defined trailing and forward multiples separately. The five-year enterprise DCF forecasts revenue, EBIT, tax, D&A, capex and working-capital cash effects each year. It discounts FCFF, adds a terminal value, then subtracts net debt and available minority/preferred-equity balances before dividing by shares. The bear/base/bull inputs are explicitly illustrative and editable in the app. A reverse DCF solves for the year-five EBIT margin required by the current price under fixed example base assumptions. Neither calculation is a price target without a defended operating forecast and cost of capital.

The saved memo view has price, financial-history and scenario charts; ratio, consensus, annual financial and DCF tables; and a source-note index with verification flags and links. The Markdown download includes the tables and source-note index. A local market refresh updates the valuation panel immediately; rerunning research is needed to weave the new snapshot into the memo prose. Source-note quote matching remains a check on traceability, not a guarantee that an extracted number or interpretation is correct.

Question retrieval still uses the bounded hybrid index and is selective. The question-aware workflow cannot answer something absent from the collected or indexed sources, and a retrieval miss does not establish that the company never disclosed it. Full memos therefore separate supported conclusions from unavailable data; the complete source archive is not transmitted to the provider. The attached Minebea memo is treated as a style reference, not as issuer evidence.
