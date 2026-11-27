"""Search for valuation inputs; results are leads, never historical evidence.

Historical research accepts only separately dated, hashed documents in a frozen
manifest. Web search cannot itself enforce an information cutoff.
"""
import argparse
from datetime import date
import json
from pathlib import Path

from . import llm


def discover(ticker, as_of, output, *, fetcher=None, independent=False):
    """`fetcher` is a test seam with llm.web_search's signature: (prompt, **options) -> (text, urls)."""
    date.fromisoformat(as_of)
    if fetcher is None:
        if not llm.available():
            raise ValueError('Configure a research model: log in to Claude Code, or set ANTHROPIC_API_KEY')
        fetcher = llm.web_search
    prompt = (f'Find original, dated sources available on or before {as_of} for {ticker}. '
              'Focus on specific drivers of a bottom-up valuation: addressable annual units '
              '(patients, procedures or customers), published price or reimbursement, gross-to-net '
              'realization if disclosed, competition, operating cost, capital needs, funding and dilution. '
              'For a disease or drug thesis, search the most recent pre-cutoff prospective multicenter '
              'incidence study, diagnostic and severity definitions, treatment-eligible share, standard-of-care '
              'alternatives, published label, dose and course duration, and payer evidence. Compare older '
              'pooled incidence estimates against newer active-screening studies rather than silently '
              'choosing one. Search dated management launch calls and independent procedure or patient '
              'registries for each geography. Separate gross list price from realized net revenue and '
              'pending approvals from granted approvals. '
              'Report each candidate URL, publisher, stated publication date, exact relevant number '
              'and any reason the source might have changed. Never use later events as evidence. '
              'Search findings are leads; a separate process must inspect, date and freeze the original '
              'document before it can enter the historical research packet.')
    if independent:
        prompt = (f'Investigate {ticker} as of {as_of}, starting with its business and latest '
                  'available regulatory filings. Find original, dated public sources for the '
                  'main products, customer demand, commercial economics, competition, regulation, '
                  'cash generation and financing. Follow material questions raised by those '
                  'sources to independent industry data or original research. Include evidence '
                  'that could strengthen or weaken an investment case. Do not consult investor '
                  'pitches, newsletters, Substack, stock recommendations or price targets. '
                  'Do not use events or publications after the cutoff. Return candidate URLs, '
                  'titles, publishers, publication dates, relevant passages and unresolved gaps. '
                  'Search results are leads only and will be checked against original documents.')
    text, consulted = fetcher(prompt, max_uses=8)
    leads = {'ticker': ticker, 'as_of': as_of, 'status': 'unverified_search_leads',
             'research_profile': 'independent-v1' if independent else 'standard', 'prompt': prompt,
             'warning': 'Search cannot guarantee a historical cutoff. Do not ingest until source date and content are verified and frozen.',
             'model': llm.describe(), 'answer': text, 'consulted_urls': sorted(consulted)}
    destination = Path(output).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(leads, indent=2), encoding='utf-8')
    return destination


def main():
    parser = argparse.ArgumentParser(description='Find source leads for point-in-time valuation research')
    parser.add_argument('ticker')
    parser.add_argument('--as-of', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--independent', action='store_true')
    args = parser.parse_args()
    print(discover(args.ticker, args.as_of, args.output, independent=args.independent))


if __name__ == '__main__':
    main()
