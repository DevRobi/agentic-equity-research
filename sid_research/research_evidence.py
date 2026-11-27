"""Separate issuer evidence from recommendations and investment pitches."""
import re
from urllib.parse import urlsplit

EXCLUDED=('substack.com','seekingalpha.com','reddit.com','valueinvestorsclub.com',
          'tipranks.com','simplywall.st','marketbeat.com')


def eligible(title,url):
    host=(urlsplit(url or '').hostname or '').lower()
    if any(host==domain or host.endswith('.'+domain) for domain in EXCLUDED):return False
    markers=r'price[ _-]*targets?|analyst[ _-]*(?:ratings?|recommendations?)|stock[ _-]*forecasts?|stock[ _-]*pitches?|investment[ _-]*(?:thesis|memo)|write[ _-]*ups?'
    return not re.search(markers,str(title or '')+' '+str(url or ''),re.I)
