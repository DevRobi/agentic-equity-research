# Agentic Equity Research

> **Live snapshot:** [https://devrobi.github.io/demo/agentic-equity-research/](https://devrobi.github.io/demo/agentic-equity-research/) (the real frontend on frozen data, no backend needed) · **All projects:** [https://devrobi.github.io](https://devrobi.github.io)

A runnable local prototype for two strategies: quality under panic selling, and businesses before material improvement. Python 3.10+; the core uses the standard library, with no installation or paid call required for imports, screening or reports.

New agentic research values a forward business transition over ten explicit forecast periods. Bear/Base/Bull and No improvement cases model adoption or utilization, unit economics, operating leverage, reinvestment and financing. Current losses inform the baseline and runway; they do not impose permanent losses. Reports show the first positive FCFF year and indicative funding needs, and require an economic explanation when cash generation never becomes positive. Earlier five-period runs remain saved and labeled; rerun research to apply the revised model. See [the research contract](docs/agentic_research_contract.md).

## Project map

- [PORTFOLIO.md](PORTFOLIO.md) — short overview: what this is and how I use it.
- `equity_research/` — the package (CLI: `python3 -m equity_research --help`); `streamlit_app.py` — the web app; `tests/` — unittest suite.
- `docs/` — design and workflow notes: [research contract](docs/agentic_research_contract.md), [investing process](docs/investing_process_v0.md), [technical architecture](docs/technical_architecture_v0.md), [data and AI plan](docs/equity_research_v0_data_and_ai.md), [screener spec](docs/ai_screener_spec.md), [Capital IQ export guide](docs/CAPITAL_IQ_EXPORT_GUIDE.md), [event sources](docs/EVENT_SOURCES.md), [disclosure workflow](docs/DISCLOSURE_WORKFLOW.md), [improvement workflow](docs/IMPROVEMENT_WORKFLOW.md), [retrieval](docs/RETRIEVAL_WORKFLOW.md), [free news](docs/FREE_NEWS_WORKFLOW.md), [institutional source map](docs/INSTITUTIONAL_SOURCE_MAP.md), [research prompts](docs/RESEARCH_PROMPTS.md), [source coverage export](docs/SOURCE_COVERAGE.md).
- `examples/` — a rendered one-page memo (`OMER_2026-06-01_memo.html`, historical replay) and the original synthetic two-lane report.
- `outputs/` — saved research runs and their databases (local data, not in this public repo; the live snapshot includes a few).

### One-page memo and memo viewer

The **Research memo viewer** tab lists every saved memo (live data dir plus `outputs/` replays) and shows value per share by scenario against the dated price, the ten-period FCFF path, the scenario table and each cited source note with its quote-verification status. It is read-only and makes no model or market-data calls. The same view exports a self-contained HTML memo; from the command line:

```sh
.venv/bin/python -m equity_research.memo_report --list
.venv/bin/python -m equity_research.memo_report OMER --db outputs/historical-tests/runs/OMER_2026-06-01_0196a563f8/research.sqlite3 -o omer_memo.html
```

## Start with your exports

Read [CAPITAL_IQ_EXPORT_GUIDE.md](docs/CAPITAL_IQ_EXPORT_GUIDE.md) for exact fields and CSV header contracts. Save values from Excel as UTF-8 CSV. The importer expects tidy rows; arbitrary Capital IQ workbook layouts require a mapping/reshape step once a real sample is available.

From this project directory:

```sh
python3 -m equity_research import companies /absolute/path/companies.csv
python3 -m equity_research import financials /absolute/path/financials.csv
python3 -m equity_research screen
python3 -m equity_research report research_report.html
```

Default database/archive location on this Mac: `~/Library/Application Support/EquityResearch`, outside Synology synchronization. Override with `--data-dir /path/to/local/data` **before the subcommand**. Reports may be saved inside the project. Imports are atomic, originals are archived by hash, repeated files are idempotent, and later financial vintages do not erase originals.

## Evidence sources

Read [EVENT_SOURCES.md](docs/EVENT_SOURCES.md). Copy `config/sources.example.json` to a personal registry and supply actual Capital IQ issuer IDs, SEC CIKs and verified RSS/Atom URLs. All examples are disabled. SEC supplies metadata/document links; feeds supply snippets. Run `collect` afterward to download and extract document bodies.

Set `SEC_USER_AGENT` to an application name and contact email for SEC requests, then:

```sh
python3 -m equity_research poll /absolute/path/sources.json
```

Polls run once. No background scheduler, email, brokerage connection or push notification is installed. Repeat through a scheduler only after source coverage and permissions are verified. The local report is the notification inbox for this release. Retry source discovery on the next poll. Document collection and research jobs have persisted status and explicit retries. Feed history can be incomplete.

Add permitted evidence text manually (UTF-8, no PDF):

```sh
python3 -m equity_research add-evidence COMPANY_ID /absolute/path/excerpt.txt --title 'Trading update' --url 'https://issuer.example/report' --published 2026-10-19 --scope excerpt --allow-ai
```

`--allow-ai` records permission to include that text in a model request. Omit it for locally stored evidence. For RSS entries, set `llm_allowed: true` only for content permitted for that processing. Capital IQ imports are excluded from AI packets regardless of this flag.

## Research model: Claude (three ways to run it)

Every model call goes through `equity_research/llm.py`. The default model is **Claude Sonnet 5.5** (`claude-sonnet-5-5`, $2 / $10 per 1M input/output tokens on the API; no per-token charge through the Claude Code CLI). Override it with `EQUITY_RESEARCH_LLM_MODEL`. The universe pipeline also uses Sonnet for triage, PDF extraction and scoring (`EQUITY_RESEARCH_TRIAGE_MODEL`, `EQUITY_RESEARCH_EXTRACT_MODEL`, `EQUITY_RESEARCH_SCORE_MODEL`) and Opus 5.5 for the short-seller pass (`EQUITY_RESEARCH_SHORT_MODEL`). Choose the route with `EQUITY_RESEARCH_LLM_PROVIDER`:

| Mode | How | Cost |
| --- | --- | --- |
| **Claude Code CLI** (`EQUITY_RESEARCH_LLM_PROVIDER=claude-code`; the default when no API key is set) | Every call runs `claude -p --output-format json --tools "" --no-session-persistence` with the prompt on stdin. Needs the `claude` CLI installed and logged in (`claude`, then `/login`). | Uses your Claude subscription; no API credits |
| **In a Claude Code session** (skill `research-memo`) | In Claude Code, in this folder, type `/research-memo OMER` (or "research OMER"). Claude Code gathers filings (`python -m equity_research gather OMER`), reads them, writes the memo JSON and imports it (`python -m equity_research import-memo OMER research/OMER/memo.json`). The import re-runs the exact-quote check, the cutoff checks and the Python DCF. | No API calls at all |
| **Anthropic API** (`EQUITY_RESEARCH_LLM_PROVIDER=anthropic`; the default when a key is set) | Set `ANTHROPIC_API_KEY`, or set `ANTHROPIC_API_KEY` in the environment. The official `anthropic` SDK sends `output_config={"effort": "low"}`, with no sampling parameters and no prefill. | Billed per token |

Inspect the exact payload without any call:

```sh
python3 -m equity_research analyze COMPANY_ID --dry-run
```

The adapter enforces several rules:

- It sends bounded evidence and validates every source quote exactly.
- It checks `stop_reason` before reading output: `max_tokens` gets one larger retry, and `refusal` is reported to you.
- It separates rate limits and quota failures and never retries them automatically.
- Only approved non-metadata evidence is sent. Capital IQ financial rows, holdings and broker data are never sent.

The optional local allowance is off by default (`EQUITY_RESEARCH_MONTHLY_AI_CAP=0`):

- Each call first reserves twice the Haiku-priced estimate.
- On success, an API call is booked at its real token cost and a Claude Code call at $0 (the API-equivalent cost is kept in `_usage`).
- Failed calls keep the conservative reservation.

Web search (when Exa is not configured) uses Claude's web search tool through the same provider. A URL is accepted only if the search tool itself returned it.

## What works / what remains

Implemented: validated CSV import, dated histories, two transparent heuristic screens, evidence intake, source-health records, Claude call/validation, budget reservation and an escaped HTML report.

Added: universe-wide document intake and section jobs, HTML/text and optional PDF extraction, SEC history and attachment discovery, dated baseline facts, earlier-evidence comparisons, an append-only mechanism ledger, human review and coverage reporting. See [DISCLOSURE_WORKFLOW.md](docs/DISCLOSURE_WORKFLOW.md) for the complete operational workflow. Use `research --all` for this path; the older `analyze` command remains a bounded inbox brief.

Not yet implemented: native XLSX/wide-layout conversion, global regulator adapters beyond SEC, OCR, exhaustive semantic retrieval, automated external corroboration, calibrated rankings, portfolio synchronization, notifications or scheduling. The quality screen uses annuals only. The improvement-memo view now has a separate, illustrative valuation model based on dated Yahoo Finance statements and prices; its assumptions require analyst review and do not establish an investment recommendation.

Financial quality proxies are not moat judgments; observed margin improvement is not a forecast. The qualitative evidence path exists to discover changes before those numerical triggers appear. No trades are placed.

## Verification

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-web.txt
.venv/bin/python -m unittest discover -s tests
```

The suite needs the web/document dependencies (pandas, yfinance, Streamlit); a bare system Python cannot import several modules.

Tests (367, about 10 seconds, no network or paid calls) cover normalization, import atomicity, restatements, currencies, missing data, source failure/deduplication, AI permission boundaries, quotation validation, budget caps and HTML escaping. Live Capital IQ exports and a full live Claude research run have not been tested yet; the Claude adapters are covered by mocked tests.

## Streamlit webapp

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-web.txt
.venv/bin/streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

Open http://localhost:8501. The app has three pages:

- **Research** (the default page): paste a list of stocks (tickers or names) and press **Research these stocks**. Each company gets its own worker: investor-site harvest, news and web search, five years of filings, standardized statements, a quick-screen valuation, the short-seller check and the full valuation memo. The page shows progress per company, then one table ranked by upside (value per share against price; the full memo's Base case once it finishes, the quick screen before), and the selected company's memo.
- **Ask the filings**: questions answered only from each company's stored documents, with checked quotes.
- **Quality screen**: the below-10x FY FCF screen.

### Static live snapshot (no server)

The same app runs in the browser with [stlite](https://github.com/whitphx/stlite) (Streamlit on Pyodide) on a frozen copy of a few finished runs, the quality list and the saved screener tables. Under Pyodide (or with `EQUITY_RESEARCH_DEMO=1`) `equity_research/demo.py` switches on demo mode: Results, memos, Quality screen and the screeners read the snapshot; Research and Ask the filings show recorded examples; every Claude, network, refresh and run action is disabled.

```sh
# optional, costs a few Claude Code calls: record Ask-the-filings answers (read-only on the databases)
.venv/bin/python scripts/record_demo_answers.py --spec questions.json -o examples/demo_ask_answers.json
# build index.html + app.zip (runs and memos chosen in scripts/demo_snapshot.json); optional standalone HTML memos
.venv/bin/python scripts/export_demo_snapshot.py --out ../showcase/demo/agentic-equity-research --samples ../showcase/samples
```

The export copies memos only (no raw document text, search indexes or embeddings) and replaces quotes from third-party articles with a note; SEC, government and company IR excerpts are kept.

### Autonomous research and historical replay

New live and autonomous historical jobs use the `agentic-v3` profile described in [the research contract](docs/agentic_research_contract.md). It evaluates two opportunities: material business improvement before obvious earnings, and extreme cheapness with credible value realization. It combines persistent keyword/vector retrieval, exact-source diligence, historical method summaries, separate opportunity/downside/valuation analyst challenges, Bear/Base/Bull and No improvement DCFs, explicit holding-period return scenarios, versioned memos and transparent ranking. Investment acceptance, sizing and execution remain human decisions. Earlier profiles remain available for archived replay.

Forward uptake, realized pricing, costs, capital requirements, discount rates and dilution are chosen by the program as explicit assumptions. Missing published forecasts do not prevent numerical valuation. Reported facts remain dated and attributed; unknown factual fields remain unknown. A recommendation to monitor or reject remains valid after valuation. The four historical teaching examples are method summaries; full original writeups were not found in the workspace. The user's illustrative stock outcomes and cost estimates are not supplied as issuer facts or desired numerical outputs.

In the webapp, **Agentic fundamental research** provides ranked ideas, original-source search, research-version downloads, human review and opt-in recurring updates. Daily collection, local indexing and paid reading of new documents can be combined with full research every 7, 14 or 30 days. Schedules apply only to explicitly selected tickers. A local detached worker persists work and uses expiring leases; the computer must remain running, and reopening the app resumes enabled schedules. No recurring research is enabled automatically.

For a new historical investigation, enter only a ticker and cutoff in **Autonomous historical research**, or run:

```sh
.venv/bin/python -m equity_research.autonomous_research OMER --as-of 2026-06-01
```

That command starts with a fresh database, resolves the issuer, selects pre-cutoff filings and exhibits, reads them, generates and executes follow-up searches, checks original-source dates, chooses numerical assumptions, calculates scenarios, and publishes a saved memo. It accepts no pitch, curated source-list or numerical forecast inputs. Jobs and their event logs are saved under `outputs/autonomous-research/`; frozen sources/manifests and final memos use the historical-test directories below. Partial source failures are logged. Coverage is bounded rather than exhaustive, and unverified/post-cutoff sources are excluded. A missing forecast parameter is estimated with uncertainty; unavailable issuer identity, a dated price, or reported equity anchors is a retrieval/configuration error to retry, not permission to invent a reported fact.

Live autonomous jobs and new autonomous historical investigations share an evidence-led web-search loop. The agent creates focused questions about financial disclosures, operating denominators, pricing, competitors and financing; reads downloaded originals; then changes its searches in response to new notes, contradictions, empty results and failed downloads. After a preliminary valuation, it can search again for high-impact weak assumptions and rebuild the valuation using the new evidence. The loop allows up to eight search requests (each capped at four web-tool calls) and four original downloads per request, with a persisted budget and completed-phase checkpoints. PubMed and registered-source collectors remain separate. This bounds work rather than promising exhaustive coverage or a monetary spending ceiling.

Only selected URLs present in the search tool's consulted-source list or citations can enter this loop. Search-generated claims never become document notes. Originals are downloaded, extracted and deduplicated by URL/content hash. Historical originals require a publisher metadata or visible header publication date, and detected post-cutoff revisions are rejected. Live originals with no verified date are explicitly labeled. Requests, responses, questions, accepted/rejected URLs and unresolved gaps are saved in `web_research/` inside each historical job (and copied to its final run); live audits are in `EQUITY_RESEARCH_DATA_DIR/web_jobs/<job-id>/web_research/`. Frozen historical replay still performs no web searches.

Exa is optional. Set `EXA_API_KEY` in the server environment. The field saves outside the project using the same owner-only credential store as the Anthropic key. New research runs read and retrieve issuer filings first, classify each question against original filing passages, and use Exa only for the unresolved portion. Missing, unread or unverifiable filing coverage blocks Exa. Issuer-filing bootstrap discovery uses the existing search provider. Exa failures can fall back to Claude web search for the same unanswered question. The routing audit records the filing answer and external question.

The app plans its own searches, reads original papers or clearly labeled PubMed abstracts, and builds its own assumptions and valuations. Exa highlights are discovery leads, not evidence or forecasts. Provider-extracted content is labeled as an excerpt. Supported historical Exa snapshots require confirmed cached content; the rolling five-month window cannot reconstruct older dates (including June 1, 2026 on November 4). Outside that window, original publication checks apply and known post-cutoff revisions remain rejected.

The operating model separates market units, incidence where applicable, eligibility, penetration, net unit revenue, approval probability and retained economics. Annual costs and investment are scaled for the remaining first-year period. Working capital uses changes in modeled balances, and code calculates the net-claims/equity bridge. Each case includes a share-count multiplier as a dilution approximation; it is not a complete financing cash-proceeds simulation. The assumption register records case choices, rationale, uncertainty and falsifiers. Autonomous model views are read-only; the agent owns forecast selection.

Previously saved replay packets remain reproducible historical records:

The improvement tab's **Historical test mode** runs frozen, dated document packets for OMER at the June 1, 2026 close and BME.L at the January 30, 2026 close. It uses a separate database for each packet, blocks any source or financial input after the cutoff, verifies document hashes, and sends the cutoff to every model call. Each packet includes a dated closing price, a debt/cash bridge, two or more valuation multiples and bear/base/bull five-year DCF cases. The audit records the source dates and assumptions. Later model knowledge and publisher changes to historical PDF files cannot be ruled out completely; this is a point-in-time reconstruction, not a guaranteed historical feed.

The OMER packet uses a U.S. and conditional Europe incident-patient DCF. Its pre-cutoff evidence includes the prospective MIDAS severe TA-TMA estimate, the January 2026 Omeros launch call's U.S. transplant and list-price estimates, and the EBMT's European transplant count. The five-year waterfall separates diagnosed incidence, treated patients, gross list price, realized net revenue, European approval and partner economics, operating costs, capital needs and discount rates. Treatment penetration and all unreported financial inputs are labeled analyst assumptions. The model checks that treated patients do not exceed incident cases. Europe was unapproved at the June 1 replay cutoff, so its base-case sales are probability-weighted. Source excerpts are labeled as excerpts; the older NMDP plan's exact release day is unavailable, so its cross-check uses a conservative 2024 effective date.

For live biomedical research, the document agent now generates focused PubMed searches from its initial source notes, downloads dated original-study abstracts, and reads those attributed excerpts before synthesis. It also uses a bounded web search to locate original drug-price, dosing and procedure-count sources, downloads their bodies, and reads those bodies rather than model-written search snippets. Web-discovered documents are marked date-unverified until their release date is independently checked. For an already marketed drug, a missing readable numerical price source leaves the job in retry status instead of publishing an unsupported course-price valuation. The search is bounded and does not make coverage exhaustive. Historical replay never performs live search: every study and price source must first be inspected, dated, hashed and added to the frozen packet.

To search the web for additional patient, pricing, reimbursement or competition sources before freezing a historical packet:

```bash
.venv/bin/python -m equity_research.web_discovery OMER --as-of 2026-06-01 --output outputs/historical-tests/OMER_2026-06-01_search_leads.json
```

This uses Claude web search through the configured provider (Claude Code CLI or API key). Search output is labeled unverified and never enters a historical memo automatically: inspect the original source, verify that its information was available by the cutoff, then save a dated local copy or excerpt and its SHA-256 in the manifest.
The same search is available as **Find valuation source leads** in the web app's Historical test mode.

Run or validate a packet from the command line:

```sh
.venv/bin/python -m equity_research.historical_test outputs/historical-tests/packets/OMER_2026-06-01.json --dry-run
.venv/bin/python -m equity_research.historical_test outputs/historical-tests/packets/BME_L_2026-01-30.json
```

Completed memos, source notes, audit files and the isolated SQLite database are written to `outputs/historical-tests/runs/`. A new ticker/date can use the same manifest format with locally frozen documents and hashes. The runner never calls the live source collector or live market snapshot.

The earlier OMER June 1 **Independent** variant (`independent-v1`) is retained for comparison, including its source-intake record and prompts under `outputs/historical-tests/independent-2026-11-04/`. That experiment had assistant-selected sources and ended in an evidence-only memo. It is superseded for new work by `autonomous-v2`, which performs source selection itself and requires numerical bear/base/bull assumptions. Earlier saved memos are preserved rather than rewritten.

For quality, export one row per company with `issuer_id`, `name`, `ticker`, `market_cap`, `fcf`, `currency`, `fy_end`, `price_date`. Custom column names can be mapped in the app. Select the common financial units (millions/thousands/units); market cap and FCF must share currency and units. Use **latest reported FY FCF**, not LTM or forecast FCF. FCF means operating cash flow minus capital expenditure. Blank financial fields support a name-only watchlist. Workbooks must contain saved numeric values; unresolved Capital IQ formulas cannot be evaluated by the app.

A candidate is flagged only when positive FY FCF and market cap yield a multiple strictly below 10. Exactly 10× is excluded. Stale snapshots are flagged; this is not a live-price feed or notification service. Quality is your manual/Capital IQ selection, not inferred from the valuation multiple. The database defaults to the existing local research directory; set `EQUITY_RESEARCH_DATA_DIR` to override it. Older dated imports are rejected rather than replacing newer observations. Imported rows replace matching IDs; omitted companies remain on the list.

### Ticker-only manual entry

Manual entry now asks only for a Yahoo Finance ticker (e.g. `AAPL`, `6479.T`, `0700.HK`). Add / refresh retrieves the company name, market cap, quote timestamp and latest available **annual** operating cash flow and capital expenditure through yfinance. FCF is calculated as OCF minus absolute capex, not taken from the TTM quote summary. Lookup runs on demand, not continuously. Annual periods and dates remain visible. Unsupported symbols produce an error. Valid equities with unavailable annual data can be saved with a Needs data status; failed refreshes retain the prior snapshot. Market cap is converted from quote currency into reporting currency using a recent Yahoo FX close (direct or inverse pair); FX rate, date and native market cap are retained. No multiple is computed if FX is unavailable. Pence quote labels are mapped to the major currency for provider market caps. Banks, insurers, mortgage REITs and identifiable brokerages are marked Not applicable for standard P/FCF; their missing capex is never assumed zero. Reusing an exact ticker updates a uniquely matching existing record, including its financial values; Capital IQ identifiers are preserved. Use exchange suffixes to avoid ticker ambiguity. Excel import remains supported.

Lookup reference: https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.get_cashflow.html

The Refresh all companies button updates each saved ticker independently and reports failures. The calculation-details panel exposes the annual period, OCF, cash capex, native market cap, currency conversion, timestamps and resulting multiple. Reported FCF is not normalized for one-off payments or growth capex. Global availability remains limited by Yahoo coverage; unsupported listings need an Excel import, and this is not a universal global-data entitlement.

### Filing-first financials

The quote reader now prefers SEC Company Facts annual US-GAAP data for mapped SEC tickers. It matches annual duration (330–380 days), currency, period and accession, then computes operating cash flow less cash PP&E and separately tagged intangible/software investment. SEC metadata is cached for six hours (ticker map: one day). Set `SEC_USER_AGENT` to an identifying application/contact string for ongoing collection. Unsupported custom tags, IFRS-only mappings and unmapped listings fall back to Yahoo with an explicit source label; this is not exhaustive global filings coverage.

ASML's 2025 US-GAAP SEC filing yields EUR11.0273bn FCF; MIAX's 2025 filing yields USD132.965m including software development. BYD's reviewed HKEX FY2025 extraction is stored in `config/verified_financials.json`, with report URL, pages, currency and component definition; it requires review when a newer annual report appears. Its negative FCF is real and shown as Nonpositive FCF, not missing data. IBKR remains a specialist brokerage excluded from the standard FCF screen. Exchange operators are no longer excluded because their customer descriptions mention broker-dealers.

Price/market-cap and FX data remain Yahoo-sourced. Cash-flow basis, filing date and investment components are available in the calculation-details panel. Standard tag aggregation needs reconciliation for issuer-specific overlapping or custom cash-flow categories; missing values are not assumed to be zero.
