# Evidence sources for changes in business prospects

Capital IQ provides the financial starting point. The AI receives a separate, dated evidence packet. It does not browse autonomously or discover every global event in v0.

## Source hierarchy

| Source | What to gather | Changes it can reveal |
|---|---|---|
| Company IR and regulatory filings | Annual/interim reports, results, trading updates, presentations, press releases | Revenue mix, margins, capex, capacity, leverage, guidance, customer concentration, accounting changes |
| Earnings calls and Q&A | Company-published transcripts/audio or permitted licensed transcripts | Utilization, pricing, orders, implementation delays, management credibility |
| Competitor disclosures | The same reports for 3–5 meaningful competitors | Share gains/losses, price competition, supply additions, industry demand |
| Customer disclosures | Major customer results, capex budgets, procurement announcements | Demand visibility, qualification, cancellation or substitution risks |
| Supplier disclosures | Capacity, lead times, inventory and contract updates | Input-cost pressure, shortages, easing constraints |
| Regulators and authorities | Approvals, recalls, litigation, competition rulings, permits | Market access, compliance costs, product risks, barriers to entry |
| Industry bodies and trade publications | Industry-specific prices, orders, volumes, utilization and market structure | Evidence supporting or contradicting an industry upcycle |
| General financial news | Material event reporting with original links | Discovery and context; trace repeated stories to their original source |
| Reviews/job ads/social commentary | Optional, later | Hypothesis generation only; identity, bias and manipulation are difficult to control |

Examples of independent primary sources include [SEC submissions](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), [EDINET](https://disclosure2dl.edinet-fsa.go.jp/guide/static/disclosure/WEEK0060.html), [FCA NSM](https://www.fca.org.uk/markets/primary-markets/regulatory-disclosures/national-storage-mechanism), and issuer IR pages. Source access and automation differ by market. SEC connection is implemented; other regulator adapters are future work.

## Implemented intake

- **SEC adapter:** registers all returned forms, with optional historical submissions backfill. `collect` fetches primary documents and discovers HTML/PDF accession attachments for subsequent collection.
- **RSS/Atom adapter:** registers titles, dates, links and descriptions. `collect` fetches linked documents; feeds may omit older events or link to index pages rather than actual reports.
- **Historical documents:** text/HTML and optional text-based PDF imports, individually or through a manifest. Every extracted section gets a persisted research job. Scans and extraction gaps remain flagged.
- **Source health and coverage:** polling errors, uncollected records, failed documents and unread sections remain visible. Commands run on demand.

See [DISCLOSURE_WORKFLOW.md](DISCLOSURE_WORKFLOW.md) for setup, limitations and research commands.

No real portfolio sources are enabled before the company list arrives. The disabled registry template shows company and competitor mappings. A competitor item can be linked to the affected researched issuer; its relation must retain the competitor's identity.

## How important events are identified

1. Ingest and deduplicate evidence; retain source, publication date, first-seen time and full-text/snippet/metadata status.
2. Process every registered permitted document in dated sections, independently of numerical screens. Compare each section with selected earlier evidence and baseline facts. Metadata-only records cannot support AI analysis.
3. GPT-6 Luna classifies relevance to quality under panic or pre-improvement. It extracts exact quotations, a supported interpretation, questions and falsification conditions.
4. Validate the output and exact quotation membership. This catches invented citations but does not prove that a quotation logically supports the conclusion; human review remains necessary.
5. Review the brief alongside local financial trends. Financial imports are not sent to the model by default.

For panic: determine what triggered selling, whether customers/competitive economics changed, and whether the balance sheet can survive. For improvement: identify a causal chain from the event to an operating metric, margin/capital efficiency and eventually cash flow per share. A new factory without customer demand is not a completed investment thesis.

Example: a supplier announces a capacity ramp, the customer confirms qualification, and the company's next release reports rising utilization. These are three distinct links worth investigating. Ten articles repeating the capacity announcement are not ten confirmations.

The system flags **research relevance**, not a verified causal investment forecast. It can miss important developments when feeds, translations, source coverage or evidence retrieval are incomplete. A final company-specific registry requires the actual holdings/watchlist, competitors and relevant industries.
