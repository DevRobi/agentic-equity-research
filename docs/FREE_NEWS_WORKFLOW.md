# Free news and industry context

Implemented 2026-10-22. No paid API or LLM calls required for collection.

In Businesses before improvement → Source management:

1. Choose the company. Review company aliases and industry/product searches (one per line).
2. Save free discovery sources. Searches are editable and managed queries are replaced idempotently; manually registered sources remain untouched.
3. Select Selected company or All active companies, then Collect free news and industry context.
4. Build/update the local search index. Run Discover opportunity cards or Investigate open questions when model credits are available.

The normal Collect saved sources action also includes these registered connectors. Collection remains on demand, not a scheduled background monitor. Only the selected active companies are touched by UI collection. A command-line equivalent requires explicit --tickers:

    .venv/bin/python scripts/collect_free_news.py --tickers CCLD ACNT PESI VPG 6479.T

Sources:
- Existing SEC, exchange and issuer IR sources retain full original documents as the foundation.
- GDELT DOC API searches issuer names and industry terms over a bounded recent window. Original publisher URLs and metadata are discovery leads; full articles are not downloaded by this connector. Provider observation dates are not represented as publication dates.
- Google News RSS supplies a complementary discovery path for the same queries. It is not a licensed full-text service. Regional search settings are English/US by default; original-language company aliases can be added.
- GlobeNewswire public-company RSS is filtered against company aliases before ingestion. Feed summaries are labeled management press-release leads. Its recent feed is not a comprehensive historical company archive.
- Existing official IR RSS/index collectors continue retrieving linked public issuer documents. New editorial domains are not bulk scraped automatically.

GDELT outages/throttling and feed failures appear in source health and collection results. Other sources continue. Empty results mean no matches in that bounded response, not no relevant news. Canonical URLs remove common tracking parameters; GDELT duplicates within a response are suppressed. Cross-provider syndication is not fully resolved; the research prompt explicitly prohibits counting repeated releases as independent corroboration.

The agent retrieves industry context alongside issuer evidence and follows adoption → demand → bottleneck → issuer advantage → investment → per-share economics. Search snippets are limited to four of a maximum twenty selected passages so discovery cannot displace the filing evidence. Snippets must generate verification questions, not confirmed investment claims.

Seeded research topics exist for the five active names and MU as a reusable example. These are hypotheses to explore, not established exposures. Unconfigured companies require a company name and user-selected topics. No automatic commercial relationship is inferred from a topic match.

Marketaux is deferred because it requires an API key and largely duplicates the discovery function. No Exa, paid news subscription or paywall bypass is connected. We can compare missing events and original-text availability before buying another service.

References:
- https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/
- https://www.globenewswire.com/rss/list

## Live validation — 23 October 2026

All 128 distinct saved discovery documents are indexed for local hybrid retrieval: CCLD 25, ACNT 24, PESI 23, VPG 23, MinebeaMitsumi 33. Existing filings remain in the same library. Google News RSS supplied most discovery results; GDELT returned repeated HTTP 429 responses and GlobeNewswire returned HTTP 403. These connectors are implemented but cannot be treated as reliable coverage in this environment. GDELT now has a persisted ten-minute cooldown after rate limiting. No access-control bypass was attempted.

129 tests passed; the Streamlit application rendered without exceptions and exposed the new controls. Local embedding/index updates completed for all five companies. No paid model calls were made. This validates collection/index plumbing, not investment-thesis quality or exhaustive news recall.

## Publisher article extraction — 23 October 2026

News collection now follows discovery with a bounded article extraction pass. There is also a **Fetch article text from saved news leads** button, which processes existing leads without re-running discovery. It prioritizes company-specific leads, then industry context. Each call attempts at most 8 articles by default (10 from the manual UI button), with a 120-second admission budget; an in-flight HTTP operation can finish after that budget.

Google News links are resolved with the open-source googlenewsdecoder package. This relies on Google's current link format and can break or be throttled; resolution failures are recorded without losing the lead. Publisher pages use public HTTPS validation, redirect validation, robots checks, pacing, a 5 MB response limit and network timeouts. No proxies, CAPTCHA bypass, authentication bypass or paid services are used.

Trafilatura extracts readable article text, excluding comments. Access challenges, explicit paywall flags, suspiciously short extracts and headline mismatches are rejected. These checks are conservative heuristics, not guarantees of completeness or accuracy. Accepted text is saved as **excerpt**, retaining publisher URL, discovery URL, original HTML archive hash, extraction method and publication-date basis. The original lead remains saved. Images and embeds are not interpreted.

Successful lead extractions are cached; failed leads are skipped for 24 hours. Different syndicated URLs may still duplicate the same claim, so the agent must not count them as independent confirmation. Source health displays extraction failures from normal collection; the manual extraction button shows per-article outcomes. Update the search index after collection to make new text available for research.

CLI:

    .venv/bin/python scripts/fetch_news_articles.py --tickers VPG --limit 8
    .venv/bin/python scripts/fetch_news_articles.py --tickers VPG --contains Robo --limit 3

Live test successfully extracted 5,933 characters from the VPG Robot Report announcement and 3,064 characters from the Yahoo robotics article. A Kalkine article returned HTTP 403 and remained a discovery lead. No investment conclusion is implied by successful extraction.
