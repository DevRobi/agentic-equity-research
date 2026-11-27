# Universe research pipeline (next direction)

Status: **built** 2026-11-25 as `equity_research/pipeline/` (tests: `tests/test_pipeline.py`, `tests/test_ir_mapper.py`). The tables below describe the design; "Implementation" lists what runs today and what still needs keys or work.

## Goal

The goal is to go from "research one ticker I picked" to "screen a whole universe, research what survives, and hand me a ranked list of the best ideas every week". Everything runs locally on the Claude subscription through `claude -p`, with no API bill.

## How this differs from Shortcut, and why that's the opening

Shortcut ([shortcut.ai](https://shortcut.ai), Fundamental Research Labs) is an AI agent that builds and edits Excel models such as DCFs, LBOs and M&A models, from scratch or from a 10-K you give it. It runs as an Excel add-in, a desktop app, a CLI, a web app, and a Platform API for unattended batch spreadsheet jobs.

- **Pricing** (pricing page, Nov 2026):
  - Free: 20 credits a week.
  - Pro: $100/month billed annually, 1,000 credits a month.
  - Teams: $320/month plus $100 per seat.
  - A message typically costs 2–15 credits.
- **Benchmarks:** it claims 76% on its own 20-task benchmark, against 66% for Claude for Excel and 59% for Copilot. That benchmark is internal.

What Shortcut does **not** do, from its own site and docs:

- It finds no ideas. There is no screening and no universe; you bring the company and the documents.
- It sources no data. No SEC, Capital IQ or market-data connectors are documented; inputs come from you or from MCP connectors.
- It doesn't check evidence: there is no citation-to-source verification.
- It doesn't rank or compare across companies.
- It keeps no track record, so there's no measure of whether its models were right.

Shortcut helps an analyst work faster on a model. **Our product is the analyst's whole funnel:** universe, then screen, then evidence, then valuation, then a ranked list, then a measured track record. "Better" means each of these:

| | Shortcut | This pipeline |
|---|---|---|
| Where ideas come from | You | Capital IQ universe, then rules, then an AI triage |
| Inputs | Uploaded files | Regulator filings from seven markets (SEC, EDINET, DART, ESEF, ASX, HKEX, SEDAR+, OTC), prices and FX, fetched automatically and kept |
| Trust | "Check the output" | Every cited fact must quote a stored original (**exists**: exact-quote validation) |
| The math | The LLM writes formulas | The LLM picks assumptions; Python computes (**exists**: `driver_dcf`, `autonomous_valuation`). Excel export with live formulas for auditability |
| Output | One model | A ranked list of the whole universe, with memos for the top names |
| Accountability | None | Every score and value is dated, then compared with what the stock did (calibration) |
| Distribution | Spreadsheet | Excel, the memo viewer, and optionally published to Stakeprint as an AI research account with a public P&L |

Shortcut's real strength is Excel models with live formulas that bankers can audit. We should match that in the export (stage 8) rather than ignore it.

## The pipeline

```
1 Universe (Capital IQ export) ─► 2 Rules ─► 3 AI triage (cheap model)
   ─► 4 Identity map ─► 4b IR source map (always on) ─► 5 Fundamentals + prices
   ─► 6 Documents → corpus (FTS + vectors), fed daily by 4b and the regulator feeds
   ─► 7a Pass 1 score (cheap, everyone) ─► 7b Pass 2 deep research (strong, top ~15%)
   ─► 7c Short-seller pass (top names) ─► 8 Ranked list + Excel + memos
   ─► 9 Weekly incremental updates ─► 10 Outcome tracking / calibration
```

AI is used only in steps 3, 4b (classifying candidate IR pages, once per company) and 7. Everything else is plain Python and uses none of the subscription.

| Stage | What it does | Today | Gap |
|---|---|---|---|
| 1 Universe | Capital IQ export: ID, ticker, exchange, country, business description, market cap, LTM revenue/EBIT/FCF, net debt, shares | **exists** (importer, `CAPITAL_IQ_EXPORT_GUIDE.md`) | Add description and LTM fields; wide-layout XLSX reshaping |
| 2 Rules | Drop SPACs and shells (blank-check SIC 6770, names like "Acquisition Corp", zero revenue, `.P` capital-pool tickers), funds and trusts, below a liquidity floor | Partly (FCF screen) | New `prescreen.py`, no AI |
| 3 AI triage | A cheap model reads the description and LTM line and answers worth-researching (yes/no), the lane (improvement, cheap, both or neither), and one reason | No | Batch prompt, 20–40 companies per call |
| 4 Identity map | Ticker → CIK, EDINET code, DART corp code, SEDAR+ profile, Yahoo symbol | Partly (SEC ticker map) | `identity` table; EDINET and DART code lists are free downloads |
| 4b IR source map | For every company past triage: find the IR site, news/press page, RSS feeds, results and presentations library, events and webcasts page. Verified, stored, polled daily, re-resolved when broken | Partly (link discoverer, source registry and health; sources entered by hand) | Resolver run (see below) |
| 5 Fundamentals | Regulator XBRL where available, checked PDF extraction elsewhere, Yahoo as cross-check (see "Decided" below). Prices from yfinance with exchange suffixes; daily FX | Partly (SEC XBRL, yfinance, FX) | EDINET, DART, ESEF adapters; PDF statement extractor |
| 6 Documents | Annual and quarterly reports, earnings releases, presentations and transcripts into the hashed store and FTS plus multilingual E5 vectors | **exists** for SEC, IR pages, TDnet (7-day window) | EDINET API, OpenDART, SEDAR+ (no public API: IR pages or the paid Data Distribution Services); transcripts optional |
| 7a Pass 1 | **Fact pack** (below) → rubric score: quality, improvement evidence, cheapness, balance sheet, governance, red flags; plus a rough value range | No | New; this is the main volume of usage |
| 7b Pass 2 | Existing agentic-v3 research: diligence, Bear/Base/Bull/No-improvement DCF, analyst debate | **exists** | Run it from the queue for the top ~15% |
| 7c Short pass | An adversarial "why is this a short" memo on the top ~30; it can veto or downgrade | Partly (downside analyst) | Separate pass with its own prompt |
| 8 Output | Ranked list: probability-weighted upside × confidence tier; Excel with live-formula DCF sheets; memo links | Partly (results table, HTML memo) | `openpyxl` export with formulas, not values |
| 9 Incremental | Re-run only companies with a new filing or a price move greater than X% | Partly (schedules) | Filing-triggered queue |
| 10 Calibration | Store every score, value and date; after 3, 6 and 12 months compare with the realized return against SPY; adjust rubric weights | No | `outcomes` table and a monthly report |

### 4b: IR source map (always on)

**Built** 2026-11-25: `equity_research/ir_mapper.py`, tests in `tests/test_ir_mapper.py`.
```sh
.venv/bin/python -m equity_research.ir_mapper map CXZ.AX PESI 6268.T   # or: map --universe --limit 50
.venv/bin/python -m equity_research.ir_mapper poll                     # daily: collect due sources, queue re-maps
.venv/bin/python -m equity_research.ir_mapper status [TICKER]
```
First live run, 10 companies across the seven markets (CXZ.AX, PESI, 6268.T, 005930.KS, 0700.HK, TVA-B.TO, AIR.PA, XTB.WA, WSTL, KLNG):
- **Results:** all 10 mapped in 67 s with 4 workers, every one by the rules plus a single Haiku call. Web search was not needed.
- **What it found:** Perma-Fix's and Westell's separate `ir.` sites, and Connexion's news feed. It rejected Connexion's comments feed.
- **One poll of 3 companies:** 101 documents.
- **Known gaps:**
  - documents collected from library pages often get link text such as "View" as their title, with no publication date;
  - a polled page that renders with JavaScript returns only a template;
  - the model sometimes labels a single results press release as a library. Dated article URLs are now skipped while crawling to reduce this.

Every company that passes triage gets a mapped set of investor-relations sources. These are then polled mechanically, so new investor materials arrive without anyone asking. Regulator feeds (EDGAR, TDnet, ASX, EDINET, DART, HKEXnews) stay the baseline. IR sites add what regulators don't carry: presentations, webcast links, transcripts companies post themselves, trading updates and press releases before the filing.

**Why AI is needed here.** Tested 2026-11-25 with the existing mechanical link discoverer (`source_discovery.discover`):
- **connexionmobility.com:** it found `/investors/` and `/category/news/`, but also a WordPress comments feed.
- **perma-fix.com:** it found product brochures and a hotline poster, and missed the real IR site, which lives on a separate subdomain.

Rules find candidates; judgment is needed to say which page is the IR library.

**The run, per company:**
1. **Seed, no AI.**
   - Company website from the Capital IQ export or Yahoo (`info['website']`).
   - Try the common paths and hosts: `/investors`, `/investor-relations`, `/ir`, `ir.<domain>`, `investors.<domain>`.
   - Look for known IR-host patterns:
     - Q4 sites: `/news-events/press-releases`, and RSS under `/rss/`;
     - Nasdaq/Notified, GlobeNewswire and Business Wire issuer pages, EQS (Europe);
     - Japanese `/ir/library/`.
   - Collect `<link rel=alternate type=rss|atom>` feeds.
   - Run the existing link discoverer two levels deep.
2. **Classify, one Haiku call.** The model gets the company identity plus a compact list of candidate URLs, with titles, link text and the first lines of each page. It assigns each page a role:
   - `ir_home`, `news`, `results_library`, `presentations`;
   - `events_webcasts`, `rss_news`, `rss_filings`, `governance`, `irrelevant`.

   It cannot add URLs that aren't in the list.
3. **Fallback search, only when step 1 finds no IR page.** Claude web search (the existing `web_discovery` route) with "<company> investor relations". It may only return URLs that the search tool itself surfaced, then step 2 classifies them.
4. **Verify, no AI.** Fetch each accepted source:
   - the page must name the company or its ticker;
   - a feed must parse and have items from the last 18 months;
   - a library must link to PDFs or dated items.

   Store the role, confidence, check date and evidence in the existing source registry (`research_sources.save`).
5. **Poll, no AI.**
   - RSS feeds daily; library and news pages weekly.
   - New PDFs and releases go to the document store, deduplicated by hash. Anything new marks the company "changed", which feeds stage 9.
6. **Self-heal.** Source health is already recorded. Three failed checks in a row, or a page that stops showing new items for twice its usual gap, re-queue the company for steps 1–4. Every 90 days, re-verify all mapped companies.

**Cost.** Steps 1, 4, 5 and 6 are plain Python. Step 2 is one small Haiku call per company, about 3–5k tokens, run once and again only when sources break. Step 3 runs for a minority of companies. Mapping all ~5,000 post-rules companies is cheap enough to do for the whole universe, not only the triage survivors, so a company's sources are ready when it first scores well.

**Limits.**
- Some IR sites render with JavaScript or block bots. Static fetching then fails, and the company is marked *IR unreachable* with the regulator feed as its only source.
- Many micro-caps have no RSS feed, so their pages are diffed instead.
- Webcasts are recorded as links; transcription is a separate, optional step.

### Fact pack, not RAG, as the main input

The main input to valuation is one Markdown file per company, built by code:

- **Identity:** name, ticker, country, currency, business description and segments.
- **Ten years of annual figures:**
  - revenue, gross profit, EBIT, net income;
  - OCF, capex, FCF, SBC;
  - shares, net debt, dividends and buybacks.
- **Latest quarter.**
- **Price:** market cap, EV, and the main multiples.
- **Filings:** the latest MD&A, risk-factor and segment excerpts, kept short and dated.
- **Changes:** anything new since the last run, such as fresh filings and 8-K items.

A retriever can miss a number; a fact pack can't. The existing retrieval index stays, for drilling into questions during pass 2.

### Running Claude at scale on the subscription

`llm.py` already shells out to `claude -p --output-format json --tools ""` (**exists**). Changes:

- **`--bare`** skips hooks, skills, CLAUDE.md, MCP and plugins, so each call starts faster. The full rubric goes in the prompt.
- **Keep `--tools ""` for passes 3 and 7a.** The fact pack is piped on stdin, so a confused run can't touch files.
- **Model per pass:** Haiku for triage and pass 1, Opus for pass 2 and the short pass. This is the biggest lever on how many companies fit in a week.
- **Resumable:** `results/{pass}/{ticker}.json` exists → skip. Validate the JSON schema before saving.
- **Usage limits:** on a limit error, stop the queue and record the reset time; resume after it, so restarts are free. Run 3–5 processes in parallel; they share the same 5-hour and weekly budget.
- **Check that `ANTHROPIC_API_KEY` is unset** in the worker environment, or the CLI bills the API instead of the plan. It isn't set in this shell today.

Rough budget, to be measured on a 50-company pilot before committing:

| Pass | Companies | Tokens per company | Model |
|---|---|---|---|
| Triage | 5,000 | ~1k (batched) | Haiku |
| Pass 1 | ~1,500 | ~15–25k | Haiku |
| Pass 2 | ~200 | ~300–800k | Opus |

The first full build should be spread over 2–4 weeks of weekly limits. After that, only changed companies run.

## Lessons from v0–v3 that shape this

From `PORTFOLIO.md`:

- **Unstable valuations.** Replays of the same company and cutoff gave Bull values of $0–$38. Fixes:
  - sector priors for margins and multiples that the model must justify departing from;
  - pass 2 run twice, keeping the median and flagging a spread above X%.
- **Strict quotes cost retries.** Normalize whitespace and table formatting before matching, which still keeps exactness on the words.
- **Scope creep.** Three profiles, ~50 modules and 14 docs. This pipeline should **replace** entry points, not add a fourth profile:
  - one queue and one fact-pack builder;
  - pass 2 = agentic-v3;
  - archive the older profiles' UI.

## Decided: where the data comes from

Capital IQ is available **only for the initial screen**: one export of the universe with its screen fields. There's no bulk export of financial history, filings or transcripts. So:

- **Capital IQ:** the universe and the screen numbers (LTM revenue, EBIT, FCF, net debt, market cap, description). Used for stages 1–3 and as one cross-check figure. These figures are never sent to a model.
- **Financial history:** from the regulator, in order of preference:
  1. **Structured XBRL** where the regulator publishes it: US SEC, Japan EDINET, Korea DART, Europe ESEF. Plain Python, no AI.
  2. **PDF extraction** where it doesn't: Canada, Hong Kong, Australia, and US OTC non-SEC filers.
     - Code finds the primary-statement pages and pulls the tables with `pdfplumber`.
     - Haiku only maps line labels to a fixed schema, such as "Revenue from contracts with customers" to `revenue`.
     - Python then checks the result: the balance sheet must balance, cash flow subtotals must add up, the opening cash of one year must equal the closing cash of the year before, and figures must agree within 2% with Yahoo and the Capital IQ screen.
     - A company that fails the checks is marked *needs review* and is never valued on bad numbers.
  3. **Yahoo** (yfinance) only as a fallback and cross-check, never as the only source for a valuation.
- **Prices and FX:** from yfinance with exchange suffixes, and a daily FX table. Market cap is always converted into the **reporting currency** before any multiple (**exists** in `quotes.py`). Yahoo's own EV mixes currencies; see the Connexion example below.
- **Transcripts:** optional; no market publishes them as a regulator filing. Substitutes, in order:
  - the company's quarterly reports and investor presentations, which are filed (ASX quarterly activity reports, TDnet briefing decks);
  - downloading and transcribing the company's webcast locally with Whisper when it holds calls.

  A missing transcript never blocks a company.

### Coverage by market (first wave)

| Market | Yahoo suffix | Company IDs | Filings: where and how | Financials | Notes |
|---|---|---|---|---|---|
| **US (SEC filers)** | none | CIK (SEC ticker file) | EDGAR submissions API (**exists**) | XBRL companyfacts (**exists**) | 10 requests/s, User-Agent with contact |
| **US OTC (non-SEC)** | none | OTC Markets symbol | OTC Markets disclosure (backend JSON responds; unofficial) and company IR pages | PDF extraction | Many have stale or "Pink Limited" info; rules stage drops those with no financials in 18 months |
| **Canada** | .TO / .V / .CN | SEDAR+ profile number | SEDAR+ has no public API: IR pages first, SEDAR+ document pages second (**partly exists** for TVA) | PDF extraction (IFRS) | Many TSX-V names also file with the SEC (40-F/6-K): use EDGAR when present |
| **Japan** | .T | EDINET code; securities code | EDINET API v2 (free key) for annual and quarterly reports; TDnet for tanshin (7-day window, so poll daily) (**partly exists**) | EDINET XBRL / CSV | J-GAAP and IFRS; the multilingual embedding index (**exists**) handles Japanese |
| **Korea** | .KS / .KQ | DART corp code (free code list) | OpenDART API (free key, 20k calls/day) | OpenDART financial statements API (XBRL) | Korean text; same multilingual index |
| **Hong Kong** | .HK | HKEX stock code | HKEXnews title search (no official API; HTML and PDF) | PDF extraction (HKFRS/IFRS) | Many reports are bilingual; take the English one. Mainland groups: also check the A-share filing |
| **Europe** | .L .PA .DE .AS .MI .MC .ST .OL .CO .HE .WA … | LEI | filings.xbrl.org (free API, ESEF annual reports in iXBRL, all EU/EEA plus UK filers that tag); company IR pages for half-years and trading updates | ESEF iXBRL for annual reports; half-years by PDF extraction | ESEF covers **annual** reports only; UK AIM companies are not under ESEF, so PDF |
| **Australia** | .AX | ASX code | ASX announcements: yearly list per company, PDFs on announcements.asx.com.au (both tested and working, unofficial) | PDF extraction (AASB = IFRS) | Check reporting currency: some ASX companies report in US$. Also uses quarterly activity reports (Appendix 4C) and half-years (Appendix 4D) |

Build order by value for the work: US SEC, then Japan and Korea (structured, free keys), then Australia (tested), then Europe, then Canada and Hong Kong, then US OTC non-SEC.

### Worked example: Connexion Mobility (ASX: CXZ)

These figures were pulled on 2026-11-25 to see how the pipeline handles it. They are a test of the plumbing, not a view on the stock.

1. **Universe, rules and triage:** an ASX software company with revenue and profits, so no SPAC or shell flags. Triage: worth researching (improvement and cheap lanes).
2. **Identity:** ASX code CXZ maps to Yahoo `CXZ.AX`.
3. **Filings:** the ASX yearly list for 2026 has 45 announcements, including:
   - the FY26 annual report (Appendix 4E, 80 pages, 20 Aug 2026), the half-year report and four quarterly reports;
   - a Hyundai Motor America exclusive-supplier announcement (7 Oct 2026), a GM Canada agreement (10 Feb 2026) and the Hallam Road Automotive acquisition (22 May 2026);
   - buy-back notices.

   The annual report PDF downloaded and extracted cleanly: 23k words, with readable statement tables.
4. **Financials from the annual report:**
   - revenue US$12.30m (FY25 US$11.19m), profit after tax US$2.45m;
   - cash US$0.69m plus US$2.80m of financial assets at fair value; borrowings US$1.68m.
5. **The currency trap.** The report is in **US$**, but the shares trade in **A$**.
   - Yahoo reports `financialCurrency: USD` but market cap in AUD (A$18.4m), and its EV of 16.3m mixes the two.
   - Converted correctly: A$18.4m × 0.663 = US$12.2m market cap, and EV ≈ US$12.2m + 1.68 − 3.49 = **US$10.4m**.
   - On FY26 FCF of US$2.05m (Yahoo; to be checked against the cash flow statement), that's EV/FCF ≈ **5.1×**. The naive A$-over-US$ figure is 9.0×.

   The FX step is what makes these numbers right.
6. **Facts that need judgment, which pass 1 must surface:**
   - one customer was about 92% of FY26 revenue (99% in FY25), per the annual report;
   - the Hyundai and GM Canada deals are the diversification evidence to weigh;
   - the business is very small and illiquid;
   - an ongoing on-market buy-back.

   The exact-quote rule means each of these is cited from the PDF text.
7. **Pass 2:** the improvement case is new manufacturer customers changing the concentration and growth profile. The Bear/Base/Bull and no-improvement DCFs value existing GM-linked revenue separately from new customers.

## Implementation (2026-11-25)

```sh
.venv/bin/python -m equity_research.pipeline import screen.xlsx     # Capital IQ screen export (CSV or XLSX)
.venv/bin/python -m equity_research.pipeline run                    # everything below, resumable
.venv/bin/python -m equity_research.pipeline run --deep             # also queue agentic-v3 research for the top ~15%
.venv/bin/python -m equity_research.pipeline refresh                # re-score only companies that changed
.venv/bin/python -m equity_research.pipeline outcomes               # scores vs realized returns
.venv/bin/python -m equity_research.pipeline status
```

Order as built: rules, then identity (Yahoo profile, SEC CIK, LEI, EDINET and DART codes), then triage (it reads Yahoo's public business summary, not Capital IQ text), then the IR map and poll, then regulator filings, then financials (a PDF needs the stored annual report first), then score, then the short-seller pass, then rank and the Excel export.

| Module | Stage | Notes |
|---|---|---|
| `universe.py` | 1–2 | Header aliases for Capital IQ exports (title rows above the header are skipped). Exchange codes map to Yahoo symbols. Rules are conservative: unclear companies go on to triage. |
| `identity.py` | 3 | The SEC ticker file and EDINET code list are free. DART codes need `OPENDART_API_KEY`. The LEI comes from GLEIF by ISIN only (no name guessing). |
| `triage.py` | 4 | Haiku, 25 companies per call, JSON schema; unknown tickers are ignored. Capital IQ text is sent only with `EQUITY_RESEARCH_ALLOW_CIQ_TEXT=1`. |
| `ir_mapper.py` | 4b | See above; the daily launch agent covers everything that reaches filings. |
| `filings.py` | 6 | SEC (existing collector), ASX (4E/4D/4C/presentations), ESEF annual report, EDINET (key), OpenDART (key). Canada and Hong Kong rely on the IR map. |
| `financials.py` | 5 | SEC companyfacts (per-period tag fallback), ESEF xBRL-JSON, EDINET CSV (key), OpenDART (key), Yahoo, and PDF extraction (Haiku copies printed numbers; any number not found in the text is dropped). Checks cover balance-sheet balance and primary versus Yahoo within 2%. |
| `factpack.py` | 7a input | Identity, business, currency-aligned market block, up to 10 years of figures with sources, data checks, the latest documents and keyword excerpts. Its hash ignores the price block. |
| `score.py` | 7a/7b/7c | Pass 1 (Haiku): scores, thesis, quotes that must appear verbatim in the fact pack, and three cases (CAGR, year-5 FCF margin, exit EV/FCF, probability). Python computes value per share. The deep pass queues the existing worker. The short pass (Opus) can only veto with a verified quote. |
| `report.py` | 8–10 | Ranking, snapshots, the Excel export (a ranking sheet plus model sheets with live formulas and reported history), refresh triggers (new documents, new financials, a price move over 15%), and outcomes against SPY by priority quintile with rank correlation. |

Not done yet:
- EDINET and OpenDART need free keys (`EDINET_API_KEY`, `OPENDART_API_KEY`); without them Japan and Korea use Yahoo plus the IR map.
- Hong Kong (HKEXnews) and Canada (SEDAR+) have no adapter beyond the IR map.
- Webcast transcription is not built.
- The weekly `refresh` is not scheduled: recurring paid model use stays off until enabled.

## Build order

1. Pilot: rules, triage, fact packs and pass 1 on 50 US names. Measure tokens per company and how often a human agrees with the triage verdict.
2. Identity map and the IR source map (4b), started right away so sources accumulate while everything else is built; EDINET and DART adapters (free keys needed: EDINET API, OpenDART); ASX adapter and the PDF statement extractor with its checks.
3. Queue runner with resume, limit handling and per-pass models; pass 2 from the queue.
4. Ranked list and Excel export with live formulas.
5. Incremental weekly runs, and the outcomes table with a monthly calibration report.
6. Optional: publish the top ideas to Stakeprint as a clearly labelled AI research account. Its positions get a public, verifiable P&L, the accountability that Shortcut and the like can't show.

Sources: [shortcut.ai](https://shortcut.ai), [shortcut.ai/pricing](https://shortcut.ai/pricing), [shortcut.ai/docs](https://shortcut.ai/docs), [Shortcut launch post](https://shortcut.ai/blog/posts/shortcut-ai), [PYMNTS on Shortcut](https://www.pymnts.com/artificial-intelligence-2/2025/is-shortcut-the-new-excel-mit-startup-behind-viral-tool-thinks-so/), [CloudsPress pricing note](https://www.cloudspress.com/shortcut-ai-excel-agent-what-is-it-and-how-can-you-try-it/).
