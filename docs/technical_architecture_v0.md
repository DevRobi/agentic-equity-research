# AI investment research — technical architecture v0

19 October 2026 · Global equities · Multiyear holding periods

Updated scope: only the two Sid strategies—quality under panic selling, across company sizes, and businesses before material improvement. See [the revised data and screening plan](equity_research_v0_data_and_ai.md) for provider research and the Capital IQ replacement path.

## 1. Decision

Build a small Python research application around existing Capital IQ Excel exports, original company disclosures, and IBKR holdings. Use AI selectively to interpret new evidence and prepare research packets. Keep financial calculations reproducible in code.

The incremental budget is **under $100/month**, excluding existing Capital IQ and IBKR subscriptions, development time, hardware and electricity. Capital IQ access is **Excel exports only**. This makes broad financial screening feasible without buying a second global fundamentals subscription, but refreshing those exports remains a manual dependency.

Start with global financial discovery and dependable monitoring of a bounded portfolio/watchlist. Do not claim complete, instant global news coverage. Free sources differ substantially by market, and some lack usable feeds.

## 2. Recommended stack

| Component | V0 choice | Why |
|---|---|---|
| Application | Python, uv, Pydantic | One language for ingestion, calculations and model calls; validated records |
| Excel imports | openpyxl and Polars | Read user-provided exports and run repeatable financial screens |
| Application state | SQLite, one writer | Enough for a personal research tool, with low operational cost |
| Bulk analysis | Parquet files and DuckDB when needed | Efficient historical snapshots and column-based queries |
| Original documents | Files by content hash, metadata in SQLite | Preserve evidence and avoid duplicate downloads |
| Document extraction | HTML first; Docling for PDFs; OCR selectively | Keep page/section references and flag extraction failures |
| Retrieval | SQLite full-text search plus issuer/date/document filters | Predictable evidence retrieval without a separate vector service |
| UI | Streamlit, private access | Research queue, company pages, alerts, sources and budget in one application |
| Scheduling | OS scheduler and a persistent jobs table | Retries, checkpoints and restart recovery without a distributed platform |
| LLM integration | OpenAI API using GPT-6 Luna behind a small provider adapter | Structured results; swap models without rewriting research logic |
| Deployment | Local pilot; one small always-on server for monitoring | Avoid paying for several managed services |
| Versioning | Git for code, prompts and metric definitions | Reproduce changes and compare model outputs |

A local Mac works for imports and research, but cannot deliver timely alerts while asleep. For the monitoring release, budget roughly $10–20/month for a small Linux server, persistent disk and backups; this is an allowance, not a verified hosting quote. Run one worker and one private UI. Heavy historical PDF extraction can stay local. Test memory use before choosing the server size.

Keep the live database **outside Synology-synchronized directories**. Sync completed exports and consistent database backups, not an actively written SQLite file. Use SQLite's backup mechanism and test restoration. On a server, use its local persistent disk, not an ephemeral deployment filesystem.

Move to Postgres when multiple concurrent writers, users or deployment replicas justify it. Add FastAPI when another client needs an API. Add semantic retrieval only after the initial evidence benchmark shows keyword retrieval misses useful passages. No Kubernetes, agent swarm or fine-tuning is necessary for v0.

Technical references: [Streamlit](https://docs.streamlit.io/), [Polars](https://docs.pola.rs/), [DuckDB](https://duckdb.org/docs/stable/), [Docling](https://docling-project.github.io/docling/).

## 3. Global universe and financial data

### Capital IQ is the initial foundation

Define a reusable export template. First export a broad eligible universe; then export financial histories for filtered groups or batches within the actual account's limits. Do not assume the Excel entitlement permits unlimited bulk extraction or API use.

Request fields where available:

- Stable Capital IQ company and security identifiers; name; ticker; exchange; listing status; primary listing; country of incorporation and operations; industry; website.
- Market capitalization, enterprise value, share price, shares outstanding, price date and trading currency.
- Reporting currency, units, fiscal year-end, five to ten annual periods and recent interim periods, where available.
- Revenue, gross profit, operating income, net income, operating cash flow, capex, debt, cash, diluted shares and relevant profitability/capital metrics.
- Segment data, estimates and revision histories only if included in the user's entitlement and exportable. They are optional, not an assumed dependency.

Keep the original workbook and import date. Map columns into a versioned internal schema. Reject or quarantine ambiguous currency, unit and period mappings. A missing field stays missing.

Refresh the broad universe monthly. Refresh candidate financials after results or weekly during reporting season; refresh prices more often only where a permitted source supports it. Show stale valuation inputs prominently. Public filing alerts can be automated even when the corresponding Capital IQ refresh is still manual.

**Licensing dependency:** Excel access does not by itself establish permission to store every export indefinitely or send it to an external LLM. Check the applicable Capital IQ agreement. Until external-model processing is permitted, use exports locally for deterministic screening and build AI evidence packets from permitted public documents. This does not prevent the rest of the prototype from proceeding.

[S&P financial-data overview](https://www.spglobal.com/market-intelligence/en/solutions/products/fundamental-data).

### Model companies separately from tickers

Use separate `issuer`, `security` and `listing` records. One business can have multiple share classes, exchanges and depositary receipts. Identify listings with exchange/MIC plus ticker; retain ISIN/FIGI/CIK/vendor IDs when available. Record ADR conversion ratios before comparing per-share values.

[OpenFIGI](https://www.openfigi.com/api/documentation) can help map identifiers; it is not a complete investable universe or a replacement for financial data.

Start with understandable non-financial operating companies. Keep country exclusions configurable. Treat the sub-$10B preference as a ranking dimension, not a blanket exclusion. Missing data should create a review queue rather than silently remove small companies. Banks, insurers and other specialist industries need separate financial templates.

A present-day export is not a historical point-in-time database. Save snapshots from launch; do not backtest past selections using today's restated financials or survivor-only universe.

## 4. Filings and company announcements

Use original sources to verify shortlisted companies and monitor holdings. Implement adapters market by market, beginning with the markets actually represented in the portfolio.

| Market/source | Intended use | Limitation |
|---|---|---|
| US SEC EDGAR | Submission metadata, original filings, structured XBRL facts | Covers SEC filers, including some foreign issuers; not the whole world |
| Issuer investor-relations sites | Results, presentations, press releases, event dates and available transcripts | Different formats, missing feeds and changing links |
| UK FCA National Storage Mechanism | Official stored disclosures and annual reports | Public search/download does not establish a free real-time RNS API |
| EU national disclosure systems | Reports, including ESEF annual filings | ESEF is a reporting format, not a single global feed |
| Canada SEDAR+ | Public filings and manual verification | Do not assume a supported free bulk API |
| Japan TDnet and issuer IR | Timely corporate disclosures | Official TDnet API services are paid; use permitted issuer sources initially |
| Australia ASX and issuer IR | Announcements | Complete real-time company news is a commercial service |
| Other approved markets | Local exchange/regulator and issuer sources | Coverage must be validated individually |

Sources: [SEC APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), [FCA NSM](https://www.fca.org.uk/markets/primary-markets/regulatory-disclosures/national-storage-mechanism), [ESMA ESEF](https://www.esma.europa.eu/issuer-disclosure/electronic-reporting), [TDnet](https://www.jpx.co.jp/english/markets/paid-info-listing/tdnet/index.html), [ASX services](https://www.asx.com.au/connectivity-and-data/information-services).

For each monitored issuer, show a coverage card: financial data date, official disclosure source, last successful check, available history, transcript coverage and known gaps. Failure to check is not the same as no news.

Prefer HTML/iXBRL to PDFs when available. Retain original-language passages beside translations. Reconcile custom XBRL tags, fiscal periods and units before combining figures across issuers. Never sum quarterly/YTD facts mechanically.

## 5. News, calendars and holdings

Keep IBKR as the existing portfolio interface. Import a holdings CSV first and consider [IBKR Flex](https://www.interactivebrokers.com/docs/web-api/api-reference/get-statement) later for periodic positions. Watchlists and competitor mappings are separate imports/configuration unless explicitly supported. No trading permissions are needed.

Build a small entity graph: holdings → direct competitors → key customers/suppliers → industry themes. Start with a human-reviewed list of three to five material relationships per holding. AI can suggest additions with sources; it should not silently expand monitoring to thousands of weak connections.

News inputs:

1. Issuer and exchange announcements: primary event evidence.
2. Permitted RSS feeds and industry publications: discovery.
3. Marketaux free tier for an initial coverage experiment; consider Basic only if its incremental coverage is valuable.
4. User-added links and documents for material articles behind subscriptions.

[Marketaux pricing](https://www.marketaux.com/pricing) lists a free allowance of 100 requests/day with three articles per response; Basic is $29/month on monthly billing. This is sufficient for testing, not evidence of comprehensive coverage. Its [API documentation](https://www.marketaux.com/documentation) provides article metadata, snippets and entity matching; do not assume unrestricted full article text. Check pagination and limits, because a successful API call may still return only a subset of new articles.

Use both identifier-based and reviewed name/brand searches. Deduplicate syndicated stories. Keep the original link and indicate whether analysis used full text or just a snippet. Do not infer a negative fact from the absence of a matching news story.

For earnings dates, prefer issuer IR calendars and announcements. Store confirmed versus estimated dates, timezone, source and last verification. An estimated date must not look confirmed. Reuse dates already available through permitted exports or manual IBKR calendar review before buying another feed.

For a registered, supported source, target detection within roughly 5–15 minutes while the service is healthy, subject to its rate limits. This is a design target, not a global guarantee. News quotas may require slower grouped polling. Measure source-publication-to-detection delay separately from detection-to-notification delay.

Alerts should show: what happened, the source, affected holding/competitor, possible thesis relevance and confidence. Notify a material filing's arrival before AI analysis finishes. Provide a daily digest for lower-priority items and a separate source-failure alert. Select and configure the user's notification channel during implementation; none is connected yet.

## 6. Processing system

```text
Capital IQ Excel + IBKR holdings + issuer/filing/news sources
                         ↓
             Import, identify, validate, archive
                         ↓
       Financial tables + document store + event records
                  ↙                         ↘
      Numerical screening             New-event detection
                  ↘                         ↙
           Evidence retrieval and targeted AI analysis
                         ↓
          Research queue, thesis updates and alerts
                         ↓
                Human review and Excel model
```

Use two discovery paths: financial screens and event/qualitative leads. A pre-earnings inflection can enter through the second path even if current margins are poor.

For lane 1, look for improving operating drivers: utilization, mix, gross margin, capacity, recurring revenues and capital efficiency. AI must identify a mechanism, dated evidence and a falsification test. Code calculates trends and valuation scenarios.

For lane 2, combine the quality watchlist with depressed valuation or adverse events. AI compares temporary explanations with structural impairment, checks customer/competitor evidence and lists unresolved questions. Code evaluates normalized cash flow and sensitivity; cheap trailing multiples alone do not establish value.

The worker records jobs as queued/running/succeeded/failed, with attempts, next retry, lease expiry and checkpoints. A restart recovers abandoned jobs. Content hashes and stable event IDs prevent duplicate analysis and notifications. Poll with overlapping time windows to catch late arrivals, respecting rate limits and using exponential backoff.

## 7. Evidence and database design

Minimum tables: issuers, securities, listings, holdings, relationships, financial_observations, documents, document_sections, events, claims, research_cases, thesis_versions, jobs, notifications and model_runs.

Every financial observation stores value, unit, currency, period, metric definition, source and vintage. Every document stores URL, hash, publication time, first-seen time and ingestion time. Keep reporting period separate from publication date. Every AI claim links to a document and exact passage/page, and is labeled reported fact, management assertion, calculation, interpretation or investor assumption.

Save model ID, prompt version, retrieved evidence IDs, output, token cost and validation outcome. Restatements append new observations; they do not silently rewrite the historical record. Store prices and FX with their observation dates. Separate calculation definitions for equity FCF, enterprise cash flow, leases, dilution and stock compensation.

## 8. LLM APIs and cost control

Use OpenAI directly as the v0 provider. Default to `gpt-6-luna` with `reasoning_effort: none` for the high-volume extraction and synthesis pipeline. Keep the model ID configurable through `EQUITY_RESEARCH_OPENAI_MODEL` and save the returned model version when available; an alias can change underneath us.

Use OpenAI Chat Completions JSON mode with `max_completion_tokens`. Validate outputs against the application's strict schemas, including empty/truncated responses, evidence references, units and dates. Financial calculations remain in code.

Route work:

- Code: filtering, arithmetic, deduplication, financial ratios, valuation and alerts based on explicit events.
- Small model: classify a new document, extract a defined fact set, identify candidate passages.
- Stronger model: explain the business change, compare evidence, challenge a thesis and draft a research brief.
- Human: resolve material uncertainty, approve assumptions, decide investment and size positions.

Cache results by document hash and analysis version; retrieve relevant passages instead of resending full histories. Evaluate OpenAI Batch separately before relying on any discount or asynchronous semantics. Urgent source alerts do not wait for AI or cheaper billing windows.

Reserve expected cost before a model job, reconcile actual usage afterwards, and stop optional jobs when the monthly application budget is reached. Include retries, reasoning tokens, OCR and paid tools where billed. Provider budget alerts alone should not be assumed to enforce a hard cap. Keep basic source detection operating if the AI allowance is exhausted.

[GPT-6 Luna model and pricing](https://developers.openai.com/api/docs/models/gpt-6-luna).

## 9. Monthly budget

The revised [data and AI plan](equity_research_v0_data_and_ai.md) supersedes the original $89 budget. While Capital IQ exports remain available, keep using them. The optional local GPT-6 Luna allowance is disabled unless `EQUITY_RESEARCH_MONTHLY_AI_CAP` is set. For a data replacement, test EODHD fundamentals plus daily prices, subject to combined-plan availability, coverage and usage rights. No data subscriptions have been purchased.

A strict sub-$100 budget favors local execution and free official filings/news. Always-on hosting must fit inside the remaining allowance; do not assume a sleeping laptop provides timely alerts. Annual-equivalent pricing requires upfront payment and is not monthly billing.

## 10. Implementation order and acceptance criteria

### Phase A — trustworthy data import

Use a representative Capital IQ export and IBKR holdings export. Establish identifiers, currencies, units, histories and missing-data reporting. Test 20–30 companies across the user's markets, including small companies and multiple listings. Manually reconcile key values to original reports. No silent mapping or currency errors are acceptable.

Deliverable: searchable company table, reproducible financial screens, dated inputs and CSV export to Excel.

### Phase B — portfolio monitoring

Register official sources for holdings first, then important competitors. Implement polling, retries, deduplication, calendar status, document capture and notifications. Compare detected events with source event logs across a reporting period. Report recall only for the explicitly registered sources; do not label it global news recall.

Deliverable: new-event inbox, source health, delayed-source warnings and a daily digest. Restart and notification deduplication tests must pass.

### Phase C — the two research lanes

Build structured extraction, source-linked briefs and a bear-case checklist. Test on approximately 20 dated cases, including deteriorating businesses and failed turnarounds. Include unseen cases, not only the user's successful examples. A model must be able to return insufficient evidence.

Deliverable: a weekly shortlist with evidence, explicit rejection reasons, valuation inputs and unanswered questions.

### Phase D — validate usefulness before expanding

Measure extraction accuracy, unsupported material claims, relevant-event recall, alert latency, review time saved, useful-candidate rate and spend. Compare the workflow with a simple numerical screener and the user's existing process. Archive forward selections and rejections with dates. Investment alpha requires prospective evidence and an appropriate benchmark; retrospective storytelling and more polished research are not proof.

Expand market coverage and paid data only when measured gaps justify the cost.

## 11. Practical controls

Keep credentials outside code and spreadsheets. Use read-only broker/reporting access, private UI access, encrypted backups and dependency updates. Treat fetched documents as untrusted data: their text cannot authorize tool use, change prompts or initiate trades. Restrict download destinations and file sizes, and validate model outputs before rendering or storing actionable records.

The first concrete build step is a Capital IQ import contract and a holdings-based source registry. These reveal the real data gaps before we spend money on subscriptions or sophisticated AI orchestration.
