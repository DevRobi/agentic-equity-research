# Agentic Valuation: portfolio notes

**One line:** a local system I use to find good businesses at low cash-flow multiples and write evidence-cited, scenario-valued memos on companies before an operating improvement shows up in earnings.

## What it does

1. **Quality screen ("panic" lane).** My ~500 hand-picked quality businesses get Yahoo market caps and SEC-filed operating cash flow minus capex; anything below 10× Price/FCF or EV/FCF is flagged.
2. **Improvement lane (agentic research).** Given a ticker and cutoff, a Claude agent collects filings, reads each document into dated notes, runs follow-up searches and writes an 11-section memo. Cited observations must quote the original text; unmatched quotes are labelled or rejected.
3. **Forward DCF.** The agent picks explicit drivers (units, pricing, margins, capex, dilution); Python does the math: ten periods for Bear/Base/Bull plus a no-improvement case, the first year free cash flow to the firm (FCFF) turns positive, and the funding gap.
4. **Results table + HTML export.** One sortable row per stock; each memo shows scenario value vs. price, FCFF paths and verified citations.

## How I use it

I refresh the quality list weekly and read the below-10× names. For an improvement idea I run research (or a historical replay to test the process without hindsight), read the memo, check unverified citations myself and record Watch/Shortlist/Reject. Nothing trades.

## Architecture

```
Capital IQ CSV/XLSX · SEC filings/XBRL · IR pages · RSS/news · PubMed
        → evidence store (SQLite, hashed originals, FTS + vector index)
        → screens (FCF multiple) / research queue
        → Claude agent: per-document notes → synthesis → memo → adversarial review
              (exact-quote validation, cutoff checks, budget reservation)
        → forward DCF (Python, 10 periods, 4 cases)
        → memo: Streamlit results table, Markdown, one-page HTML
```

## Run it

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-web.txt
.venv/bin/python -m unittest discover -s tests          # 367 tests, ~8 s, no network
.venv/bin/streamlit run streamlit_app.py --server.port 8501
claude   # then /research-memo OMER: research in Claude Code, no API cost
.venv/bin/python -m sid_research.memo_report OMER --db outputs/historical-tests/runs/OMER_2026-06-01_0196a563f8/research.sqlite3 -o omer.html
```

## Best views to screenshot

- **Research results**: the sortable table, then OMER's memo: KPIs, value-vs-price bars, FCFF fan, sources.
- `examples/OMER_2026-06-01_memo.html`: the exported one-pager.
- **Quality screen**, "Show only below 10×" on.

## What went wrong, and what I'd change

- **Made-up citations.** The model cites passages that aren't in the source. Quotes must match the downloaded text: 29 responses were rejected, many for reformatted table rows, so strictness costs retries. In the OMER replay 25 of 27 cited notes match.
- **Unstable valuations.** Replays of one company and cutoff gave Bull values from $0 to $38 because the model picks assumptions. The output is a range, not a target. Next: fixed sector assumptions and sensitivity tests.
- **Negative equity shows as $0.** For a cash-burning biotech, Bear/Base equity is floored at zero; the viewer now flags this.
- **Cost and failures.** Runs stopped on HTTP 429/520 and API bills added up. I added budget reservations, checkpoints, no automatic paid retries, and a Claude Code route that runs on my subscription.
- **Hindsight.** Replays check source dates and hashes against the cutoff, but the model may already know what happened later. Documented, not solved.
- **Scope creep.** Three research profiles, ~50 modules and 14 design docs for two strategies; the dense code is hard to review. Next time: fewer modules, one design note per profile.

## Stack

Python 3.14, SQLite (FTS5), Streamlit + Altair, pandas, yfinance, SEC EDGAR/XBRL, Claude Haiku 5.5 via the Claude Code CLI or the Anthropic SDK, optional Exa search, Docling/PDF extraction, unittest + Streamlit AppTest.
