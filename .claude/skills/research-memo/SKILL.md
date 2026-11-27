---
name: research-memo
description: Research a stock and write an Agentic Equity Research investment memo inside Claude Code (no API cost). Use when the user says "research TICKER", "write a memo on TICKER", or /research-memo TICKER [as-of YYYY-MM-DD]. Gathers SEC filings with the project CLI, reads them, writes the memo JSON with exact quotes and Bear/Base/Bull DCF drivers, then imports it through the same validation as the API path.
---

# Research memo in Claude Code

You do the agent's job: read the filings, write the memo, and choose the valuation drivers.
The project's Python code does every check and all the arithmetic. **Never compute values per share yourself.**
Run every command from the project root with `.venv/bin/python`.

Arguments: `TICKER` (required) and an optional information cutoff `as-of` (default: today).
For a historical cutoff, use only documents published on or before it, and do not use anything you know about later events.

## 1. Gather the evidence

```sh
.venv/bin/python -m equity_research gather TICKER --contact "$SEC_USER_AGENT" [--as-of YYYY-MM-DD]
```

If `SEC_USER_AGENT` is not set, ask the user for a contact email (the SEC requires one in the User-Agent). Do not invent one.
The command saves the filings into the normal data dir and writes `research/TICKER/`:

- `sources.json`: one entry per document (`id`, `title`, `url`, `published_at`, `relation`, `file`)
- `sources/*.txt`: the extracted text of each document
- `market_quote.json`: the dated closing price (if Yahoo answered)

If fewer than 3 documents come back, or the issuer has no SEC filings (non-US listing), say so.
You can add a document the user provides: save its text as `research/TICKER/sources/NN_name.txt` and add a matching entry to `sources.json` with its real URL and publication date.

## 2. Read and take notes

Read the latest 10-K, the latest 10-Q, recent 8-K earnings exhibits and any proxy statement. Use Grep on `research/TICKER/sources/` to find the passages you need.
Each note is one observation: `{"id": "N1", "source": "S3", "kind": "reported|management|third_party|inference|contradiction", "statement": "...", "quote": "...", "page": null}`.

- `quote` must be copied **character for character** from the source text: at least 15 characters, and short (one sentence or one table row). The import normalizes only whitespace, curly quotes and dashes. Anything else that differs is rejected.
- Never quote numbers you computed. A number belongs in a note only if the filing prints it.

## 3. Write `research/TICKER/memo.json`

```json
{
  "ticker": "TICKER", "as_of": "YYYY-MM-DD", "title": "Company (TICKER): one-line thesis",
  "opportunity": {"opportunity_type": "material_improvement|extreme_cheapness|both|neither",
                  "rationale": "...", "realization_path": "...", "capital_allocation": "...",
                  "no_improvement_judgment": "...", "downside_protection": "supported|partly supported|unsupported",
                  "note_ids": ["N1"]},
  "sources": [ ...copy the entries you cite from sources.json... ],
  "notes": [ ...your notes... ],
  "sections": [{"heading": "...", "body": "...", "note_ids": ["N1", "N4"]}],
  "market": {"price": 0, "price_date": "YYYY-MM-DD", "currency": "USD",
             "shares_outstanding": 0, "shares_date": "YYYY-MM-DD", "shares_source": "S1",
             "debt": 0, "cash": 0, "balance_date": "YYYY-MM-DD", "balance_source": "S1"},
  "valuation_spec": { ...see step 4... },
  "review": {"unresolved": ["what you could not verify"]}
}
```

`sections` must be exactly these 11 headings, in this order: Investment thesis; Business and competitive position; Why the business can improve; Answers to key diligence questions; Segment and earnings bridge; What drives valuation; Valuation and base/bull cases; Thesis-failure downside; Catalysts and milestones; What would change our mind; Investment judgment.
Write plain, specific prose. Separate reported facts from your assumptions. Cite notes through `note_ids`, not inline markers.

For `market`: `price` comes from `market_quote.json`. Take shares outstanding from the 10-Q or 10-K cover page. Take `debt` (total borrowings including notes, in currency units) and `cash` (cash plus short-term investments) from the latest balance sheet, citing those filings as `shares_source` and `balance_source`.

## 4. The valuation spec (Bear / Base / Bull + No improvement, 10 periods)

Copy the structure of `.claude/skills/research-memo/example_valuation_spec.json`, which is a real OMER spec that the validator accepted. Replace every number and every piece of prose with your own analysis for this company. The required parts are:

- `cases.Bear|Base|Bull`, each with:
  - `money_unit`, `discount_rate`, `terminal_growth`, `tax_rate`, `opening_working_capital`, `share_count_multiplier` (≥1, for dilution), `net_claims_adjustment`, `nonoperating_value`
  - ten-value arrays: `cogs_ratio`, `annual_fixed_opex`, `annual_depreciation`, `annual_capex`, `working_capital_ratio`
  - `drivers`: each driver has `name`, `unit_type`, `population_stage` (upstream|incident|eligible|served), `unit_definition`, `price_unit`, and ten-value arrays `annual_market_units`, `incidence`, `eligible_share`, `penetration`, `net_revenue_per_unit`, `approval_probability`, `economic_share`. Fractions that the stage already counts must be 1.
  - `forward_path`: `mechanism`, `adoption_and_scale`, `margin_and_reinvestment`, `funding_and_dilution`, `competitive_and_duration`, `terminal_basis`, plus `no_positive_cash_flow_reason` if FCFF never turns positive.
- `assumptions`: at least 8 entries. Each has `parameter`, `paths` (e.g. `drivers/0/penetration`), `units`, `rationale`, `uncertainty`, `falsifier` and `source_note_ids`.
- `failure_case` (one case in the same shape), `failure_assumptions` and `failure_basis`: the No-improvement counterfactual.
- `return_assumptions`: `exit_year` 2–3 years after the cutoff, plus `cases` for Bear/Base/Bull/No improvement, each with `money_unit`, `dividend_unit`, `metric` (revenue|ebit|fcff), `exit_multiple`, `exit_net_claims`, `exit_nonoperating_value`, `exit_share_multiplier`, `dividends_per_share` (10 values), `basis` and `uncertainty`.
- `model_basis`: one paragraph.

For a non-drug business, model revenue as customers or units × price. Use population_stage `served` with `incidence`/`eligible_share`/`penetration` set to 1 and `approval_probability` set to 1.

## 5. Import, fix, repeat

```sh
.venv/bin/python -m equity_research import-memo TICKER research/TICKER/memo.json
```

- `"status": "rejected"` lists every problem: quotes not found verbatim, sources after the cutoff, missing sections, unknown note ids, and valuation errors (including the calculator's diagnostics when the cash-flow path contradicts your `forward_path`). Fix them all, then run the import again. Do not soften a quote by paraphrasing it. Find the exact text, or drop the note.
- `"status": "imported"` prints the Bear/Base/Bull/No-improvement values per share and where the memo was saved.

## 6. Report back

Tell the user:
- the values per share against the price
- how many notes were verified
- the main unresolved questions
- that the memo is now first in the **Research results** table (`.venv/bin/streamlit run streamlit_app.py`) and exports as one-page HTML with `.venv/bin/python -m equity_research.memo_report TICKER -o TICKER_memo.html`

The values come from assumptions. Present them as scenarios, not price targets.
