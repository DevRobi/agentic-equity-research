# Retrieval-led business improvement research

The Streamlit default now uses persistent company libraries and notebooks rather than the old full-corpus recursive summarizer. Existing documents, excerpts, reports and checkpoints are retained.

## Free local work

Build/update the index after collecting documents. SQLite FTS5 supports keyword search immediately. `intfloat/multilingual-e5-small` runs locally through the existing Python 3.12 document runtime; weights download once into the app data folder. Vectors persist as float32 SQLite blobs, scoped by company. Only new or changed passages require embeddings. Search combines keyword and semantic ranks with reciprocal-rank fusion and a per-document diversity limit. This is deterministic reranking, not a trained cross-encoder. Passage retrieval expands within the original section to preserve nearby context. Full tables and unverified images may still need manual inspection.

Source permission, retirement, issuer and publication-date checks run again during retrieval. Index status explicitly reports keyword-only or partially embedded coverage. Related-company documents remain labelled with title and relationship. Search does not automatically cross into other company libraries.

Previously paid reading extractions are imported into the notebook as attributed, unverified interpretations. They are not automatically promoted to verified financial facts. Versioned notes retain original quotations; important memory entries are rechecked against permitted original text before being reused.

## Paid research actions

- **Discover opportunity cards:** broad mechanism questions, financial baseline, contrary evidence and an exploratory sample from recent documents. Default maximum four HTTP/API requests, including retries.
- **Investigate open questions:** targeted retrieval plus at most one adaptive follow-up if it finds additional passages. Default maximum six requests.
- **Write investment memos:** requires a saved opportunity card. Retrieves original evidence, writes nine sections, reviews and revises if needed. Default maximum six requests. This is selective evidence coverage, never exhaustive reading.
- **Check for new evidence:** retrieves unseen indexed passages and samples new material. Default maximum three requests. Collect and update the index first to include new online disclosures; this action is not a scheduled web monitor.

The allowance is persisted per durable job, counts every provider retry and is not reset by worker recovery. Each API body is also bounded to 160 KB. A request allowance is not a precise dollar budget. Provider payment errors stop pending paid jobs; local index work remains possible. No paid research was launched during this migration because the user reported exhausted credits.

Financial notes require issuer, fiscal period, unit, currency and source references. A Python FCF helper only subtracts explicitly positive cash capex from compatible operating cash flow. Unsupported or inconsistent inputs remain unresolved. This is not a complete forecasting/valuation engine.

## Runtime and limits

Background jobs persist in SQLite and survive browser refresh. Completed model outputs are cached. A worker crash can be resumed with the original request allowance. The worker is not an operating-system service; a computer restart requires resume. Source collection and document permissions remain governed by the existing source manager.

The UI shows opportunity cards, open questions, milestones, recent notebook entries and thesis-only memos. Detailed evidence search is optional. Legacy diagnostics remain opt-in.

Validation: unit tests cover exact source spans, company/date/permission isolation, incremental indexing, explicit keyword fallback, request caps across retries, payment-error propagation, notebook persistence, unchanged-evidence monitoring and currency/period arithmetic. A real local multilingual embedding smoke test passed. Paid-model behavior in the new agent is tested with mocked provider responses; new live paid research awaits credits. Use `scripts/evaluate_retrieval.py` with manually labelled cases before scaling.
