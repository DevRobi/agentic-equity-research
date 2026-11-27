"""Universe research pipeline (docs/UNIVERSE_PIPELINE.md).

Stages, each resumable and safe to re-run:
  1 universe   import the Capital IQ screen export          (no AI)
  2 rules      drop SPACs, shells, funds, illiquid names     (no AI)
  3 triage     cheap model: worth researching, lane, reason  (Haiku, batched)
  4 identity   Yahoo symbol, SEC CIK, LEI, EDINET/DART codes (no AI)
  4b IR map    equity_research.ir_mapper (daily launch agent)   (Haiku once per company)
  5 financials regulator XBRL, checked PDF extraction, Yahoo (AI only for PDF line mapping)
  6 filings    SEC, ASX, ESEF, EDINET, DART documents        (no AI)
  7a score     fact pack -> rubric + valuation assumptions   (Haiku)
  7b deep      existing agentic-v3 research for the top ~15% (existing worker)
  7c short     adversarial short-seller pass on top names    (strong model)
  8 rank       ranked list + Excel with live formulas        (no AI)
  9 refresh    re-score only changed companies               (no AI to decide)
  10 outcomes  dated snapshots vs realized returns           (no AI)

Run: python -m equity_research.pipeline --help
"""
