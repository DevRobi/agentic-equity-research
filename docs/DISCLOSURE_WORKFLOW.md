# Universe-wide disclosure research in v0

Financial screening and disclosure research are parallel paths. Import the full eligible Capital IQ company universe, not just companies passing the two numerical screens. The research worker processes every permitted registered document, including issuers with no financial signal. It does not discover the world's listed companies or all their disclosure websites automatically.

## 1. Establish sources and historical coverage

Import company and financial CSVs as described in CAPITAL_IQ_EXPORT_GUIDE.md. Configure verified SEC identifiers and RSS/Atom URLs in your source registry. Include company, competitor, customer and supplier sources, retaining the relationship and source company's name. All supplied source examples remain disabled.

For each issuer, gather its latest annual report and roughly two years of interim reports, results, presentations and available permitted transcripts. Older reports can be necessary to assess a long investment cycle. Use original publication dates. A feed usually does not contain this entire history.

SEC sources accept `backfill_since: "2024-01-01"` and `max_history_files: 100`. Polling registers all forms returned, including amendments; it no longer filters forms. Collection enumerates HTML/PDF documents in each accession directory. XML/XBRL data and images are not independently interpreted. Other global regulators require manual document imports or registered feeds for now.

```sh
python3 -m equity_research poll /absolute/path/sources.json
python3 -m equity_research collect --limit 20
python3 -m equity_research coverage
```

Repeat collection to drain the inbox, including newly discovered SEC attachments. Use `collect --retry-failed` for download/extraction failures. Set `SEC_USER_AGENT` with your application name and email. Failed exhibit inventories are visible warnings; currently those require manual attachment import or re-registration rather than an automatic inventory retry.

## 2. Import historical documents

UTF-8 text and HTML work without extra dependencies. For text-based PDFs, install `python3 -m pip install -r requirements-documents.txt` in your Python environment. Scanned pages need manual OCR; low-text pages are flagged. Text extraction can distort tables, so verify material numbers against originals.

```sh
python3 -m equity_research ingest-document COMPANY_ID /absolute/path/annual.pdf --title 'Annual report 2024' --url 'https://issuer.example/annual.pdf' --published 2025-03-20 --doc-type annual --allow-ai
python3 -m equity_research ingest-manifest /absolute/path/documents.json
```

Manifest structure:

```json
{"documents":[{"issuer_id":"COMPANY_ID","file":"annual.txt","title":"Annual report 2024","url":"https://issuer.example/annual","published_at":"2025-03-20","doc_type":"annual","relation":"company","scope":"full_text","allow_ai":true}]}
```

File paths are relative to the manifest. Use `excerpt` or `snippet` when the input is incomplete. `allow_ai` records that you permit sending the document to GPT-6 Luna. It does not grant rights to licensed content. Capital IQ financial exports stay outside these model requests.

Original bytes are archived by hash; revisions remain separate documents. Every extracted nonblank section is queued, including the end of long reports. This measures extracted-text coverage, not guaranteed understanding of every table, image or footnote.

## 3. Read the universe incrementally

```sh
python3 -m equity_research research --all --max-jobs 10 --dry-run
# Set OPENAI_API_KEY locally before a paid run.
python3 -m equity_research research --all --max-jobs 10
python3 -m equity_research baseline COMPANY_ID
python3 -m equity_research mechanisms --issuer COMPANY_ID
```

Each job reads one section, classifies it as relevant/routine/uncertain, extracts baseline facts, and proposes business-change mechanisms. Jobs run in publication-date order. Successful sections are not billed again on subsequent runs. Failed jobs require `--retry-failed`; interrupted jobs have expiring leases. Repeat bounded batches to drain the queue. The shared local model allowance defaults to $10/month; it is a conservative reservation ledger, not the provider invoice. A global initial backfill may take many months under that cap; inspect the backlog and dry-run payloads before increasing it.

For a staged baseline, run with `--through YYYY-MM-DD`, then inspect `baseline COMPANY_ID --as-of YYYY-MM-DD`. The baseline is an evidence history grouped by business model, segments, customers/suppliers, costs, capacity, capital requirements, competitive position, plans, KPIs and risks. It retains conflicting facts; it is not an automatically reconciled current company profile.

Each section receives up to three selected earlier source sections and limited prior facts/mechanisms. Selection uses document type and lexical overlap. Every current section is eventually processed, but the historical comparison is bounded, not exhaustive semantic retrieval. Same-day and future documents are excluded from prior-state citations. Unknown-date documents cannot establish historical novelty. These safeguards do not make the system a point-in-time backtesting engine: acquisition times and later revisions still require separate historical controls.

## 4. Review mechanisms and update the thesis

Each proposed mechanism records:

- The change, cited prior state where available, and exact source quotations.
- Operating KPI → conditional earnings impact → capital needs → per-share implications.
- Proposed/funded/building/commissioned/qualified/shipping/realized/delayed/cancelled stage.
- Positive development, negative development or setback; novelty remains unknown without earlier cited evidence.
- Materiality, timing, dependencies, counterevidence, falsifiers and next check.

New observations append to a mechanism history rather than overwriting earlier promises. Existing IDs can be reused by the model; differing titles can create duplicate mechanisms and need human reconciliation. A quotation check prevents fabricated quotes but does not prove causal reasoning or accurate arithmetic. No unsourced profit projection is a verified forecast.

```sh
python3 -m equity_research review-mechanism MECHANISM_ID investigate --reason 'Verify customer orders and remaining capex'
python3 -m equity_research review-mechanism MECHANISM_ID monitor --reason 'Await utilization evidence'
python3 -m equity_research review-mechanism MECHANISM_ID reject --reason 'Incremental capacity is immaterial'
python3 -m equity_research screen
python3 -m equity_research report research_report.html
```

A new observation reopens review. Document leads enter the shared research queue even if the issuer failed the financial screens. Competitor/customer evidence can be ingested against the researched issuer, but automatic open-web corroboration and autonomous source discovery are not implemented.

## 5. Read coverage before trusting absence of findings

`coverage` reports registered sources and their health, uncollected links, document failures, extraction warnings, missing dates, blocked permissions, sections read and baseline availability. `documents` lists the underlying records. “All registered sections read” means exactly that; it does not assert that every filing issued by the company was found.

This is an on-demand CLI worker. No scheduler, portfolio synchronization, push alerts or real-company source registry has been activated. Live GPT-6 Luna/provider integration and real PDF extraction still require a local smoke test; automated tests use mocked responses and local text/HTML fixtures.
