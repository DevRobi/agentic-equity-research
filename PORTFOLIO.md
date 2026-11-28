# Agentic Equity Research: portfolio notes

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
.venv/bin/python -m equity_research.memo_report OMER --db outputs/historical-tests/runs/OMER_2026-06-01_0196a563f8/research.sqlite3 -o omer.html
```

## Best views to screenshot

- **Research results**: the sortable table, then AMRZ's memo: KPIs, value-vs-price bars, FCFF fan, sources.
- `examples/AMRZ_2026-11-25_memo.html`: the exported one-pager.
- **Quality screen**, "Show only below 10×" on.

## Stack

Python 3.14, SQLite (FTS5), Streamlit + Altair, pandas, yfinance, SEC EDGAR/XBRL, Claude Haiku 5.5 via the Claude Code CLI or the Anthropic SDK, optional Exa search, Docling/PDF extraction, unittest + Streamlit AppTest.
