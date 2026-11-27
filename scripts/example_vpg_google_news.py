"""Fetch VPG news via free Google News RSS; standard library only.

Run: python3 scripts/example_vpg_google_news.py --days 90 --limit 10
Results contain feed metadata, not full article text. Links may be Google redirects.
"""
import argparse
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


def fetch_vpg_news(days=90, limit=10):
    if not 1 <= days <= 365 or not 1 <= limit <= 100:
        raise ValueError('Days must be 1–365 and limit must be 1–100.')
    # Full company name avoids unrelated uses of the short ticker "VPG".
    query = f'"Vishay Precision" when:{days}d'
    url = 'https://news.google.com/rss/search?' + urlencode({
        'q': query, 'hl': 'en-US', 'gl': 'US', 'ceid': 'US:en',
    })
    request = Request(url, headers={
        'User-Agent': 'EquityResearch-RSS-Example/1.0',
        'Accept': 'application/rss+xml, application/xml, text/xml',
    })
    with urlopen(request, timeout=30) as response:
        raw = response.read(5_000_001)
    if len(raw) > 5_000_000:
        raise ValueError('Feed exceeds the 5 MB example limit.')
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('Unexpected XML entity declaration.')
    root = ET.fromstring(raw)
    if root.tag != 'rss' or root.find('channel') is None:
        raise ValueError('Google returned an unexpected response instead of RSS.')
    articles, seen = [], set()
    for item in root.findall('./channel/item'):
        link = item.findtext('link', '').strip()
        if not link or link in seen:
            continue
        seen.add(link)
        source = item.find('source')
        articles.append({
            'title': item.findtext('title', '').strip(),
            'published': item.findtext('pubDate', '').strip(),
            'publisher': item.findtext('source', '').strip(),
            'publisher_url': source.get('url', '') if source is not None else '',
            'url': link,
        })
        if len(articles) >= limit:
            break
    return {'query': query, 'feed_url': url, 'articles': articles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=90)
    parser.add_argument('--limit', type=int, default=10)
    args = parser.parse_args()
    try:
        print(json.dumps(fetch_vpg_news(args.days, args.limit), indent=2, ensure_ascii=False))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, ET.ParseError) as exc:
        print(f'Could not fetch Google News RSS: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
