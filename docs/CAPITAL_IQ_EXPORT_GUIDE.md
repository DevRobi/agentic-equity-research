# What to export from Capital IQ

For the first working dataset, export **50–100 companies**, including holdings, watchlist names and their competitors. Once mappings are verified, scale the same exports to the eligible global universe. Keep weak or missing financials visible; do not pre-screen only profitable businesses, because that would exclude some improvement candidates.

Use your available Capital IQ screener/Excel export workflow. Exact field labels and entitlement differ; this guide specifies economic definitions rather than inventing Excel formula mnemonics. Export values, keep original labels and record the export date. No Capital IQ API entitlement is required. The app currently accepts UTF-8 CSV saved from Excel, not native XLSX. Do not include portfolio account numbers or credentials.

## First export: company and dated market snapshot

One row per primary listing. The v0 importer currently supports one selected primary listing per issuer per snapshot; retain other listings separately for a later security-master expansion.

| Canonical column | Request from Capital IQ / preparation | Needed now? |
|---|---|---|
| issuer_id | Stable Capital IQ company ID, as text | Yes |
| name, ticker, exchange | Company name and primary listing identifiers | Yes |
| country, industry | Country and industry classification | Yes |
| snapshot_date | Date of price/valuation observations, YYYY-MM-DD; not merely download date | Yes |
| price_currency | ISO trading currency; normalize pence to pounds explicitly | Yes |
| financial_currency | Reporting currency used in financial export | Yes |
| price | Closing price as of snapshot | Column required; missing value allowed |
| high_52w | 52-week high on the same share-adjustment and currency basis | Column required; missing value allowed |
| price_basis | Set split_adjusted only after verifying price and high are comparable | Yes |
| market_cap_usd | Current market cap in USD, full units | Recommended for size comparison |
| market_cap | Market cap in price currency, full units | Optional, stored only |
| enterprise_value | EV, full units; add valuation_currency column to identify currency | Optional, stored only |
| net_debt_ebitda | Vendor-defined net debt/EBITDA; preserve definition | Optional, stored only |
| specialist_sector | yes for banks, insurers, REITs, pre-revenue biotech and other cases requiring specialist models | Recommended |
| website, ir_url, cik, isin | Website, investor relations, SEC CIK if applicable, ISIN | Recommended, stored for source setup |
| business_description | Short business description | Recommended |

Refresh prices/drawdowns daily or weekly as feasible; stale snapshots are flagged after seven days. This remains manual until a permitted price feed is added. Broad company master refresh: monthly.

Header contract:

```
issuer_id,name,ticker,exchange,country,industry,snapshot_date,price_currency,financial_currency,price,high_52w,price_basis,market_cap_usd,specialist_sector
```

The app can map canonical headers to your actual headers using `--mapping`. It does not yet reshape wide multi-year Capital IQ tables. Keep the original export: we can add its exact reshape mapping once a sample is available. Unknown columns are preserved locally; they are never automatically sent to GPT-6 Luna.

## Second export: five annual periods

Request **five completed fiscal years**, then optionally 8–12 interim quarters and LTM data. Each row of the importer format is one issuer and reporting period. Additional periods are stored, but v0 numerical triggers use comparable annual periods only; it never adds YTD/half-year/LTM figures together.

Required identifier/definition columns: `issuer_id,period_end,period_type,currency,unit_scale`.

- `period_end`: YYYY-MM-DD.
- `period_type`: FY, Q, HY, YTD or LTM; use FY for initial import.
- `currency`: reporting currency. Prefer original reporting currency; don't blend changing spot-FX translations into growth calculations.
- `unit_scale`: 1, 1000, 1000000 or 1000000000. Applies to all financial numbers and shares in that row; convert shares separately first if their export scale differs.
- Use consistent consolidated accounts, accounting periods and reported/adjusted definitions. Add `filing_date`, `export_date`, `accounting_basis` and `source_definition` when available. The application preserves these columns. Present-day export histories are not point-in-time histories.

| Column | Definition | Priority |
|---|---|---|
| revenue | Consolidated revenue | Required column |
| operating_income | EBIT/operating profit, consistently defined | Required column |
| operating_cash_flow | Cash from operations | Required column |
| capex | Cash capital expenditure, **positive outflow** | Required column |
| gross_profit | Revenue minus cost of sales | Recommended |
| net_income | Net income attributable to ordinary shareholders | Recommended |
| cash, debt | Cash/equivalents and interest-bearing debt; retain lease treatment | Recommended |
| equity | Common shareholders' equity, consistent definition | Recommended |
| diluted_shares | Weighted average diluted shares, not current shares | Recommended |
| stock_compensation | Share-based compensation expense | Recommended |
| receivables, inventory | Working-capital components | Recommended |

Header contract:

```
issuer_id,period_end,period_type,currency,unit_scale,revenue,gross_profit,operating_income,net_income,operating_cash_flow,capex,cash,debt,equity,diluted_shares,stock_compensation,receivables,inventory
```

Blank cells remain unknown, never zero. Use decimal points; strip currency symbols and Excel error strings. Capex sign must be explicitly normalized. The app rejects invalid files atomically, reports the row, and retains original files for successful imports.

Refresh financials after each result. Operating cash flow minus capex is a screening proxy, not fully normalized owner earnings. Software capitalization, leases, maintenance capex and dilution require deeper work.

## Useful second-wave exports, not blockers

- Daily adjusted price history for 2–5 years, volume, splits, dividends, and relevant sector/local benchmark returns. Enables event drawdowns and relative performance beyond the 52-week-high trigger.
- Consensus revenue/EPS/EBITDA for the next two fiscal years; analyst counts, estimate dates and revisions, if entitled. Label sparse coverage; do not replace missing consensus with AI guesses.
- Segment revenue/profit, geographic mix, ROIC/ROCE and invested-capital definitions.
- Debt maturities, interest expense, customer concentration, insider ownership and share issuance/buybacks.
- Event calendar, company developments, transcripts and presentations if downloadable and licensed for the intended storage/model use.

These require additional importer mappings before automatic calculation. Core v0 does not depend on them.

## What the first screens actually calculate

1. Drawdown from comparable 52-week high; a 25% decline creates a panic-review lead.
2. Operating-margin history, annual revenue growth and margin change, using at least three consecutive annual periods with consistent currency.
3. Three-year positive OCF-minus-capex and operating margins of at least 10% as a **financial quality proxy**, not proof of a moat.
4. Positive revenue growth plus at least two percentage points of margin improvement as an **already-observed improvement lead**, not an early prediction.
5. A separate evidence path for prospects that improve before earnings do. Any imported evidence can enter this review path; AI/human review determines significance.

Thresholds are transparent initial heuristics, not validated alpha signals. The tool does not calculate a buy score or claim that a drawdown means undervaluation. Valuation and specialist-sector models follow after export validation.
