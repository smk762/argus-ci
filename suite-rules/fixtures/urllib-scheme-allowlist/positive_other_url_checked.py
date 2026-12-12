# The function checks one URL's scheme and opens another (pack-argus-ci-8b549c5435): the check
# has to be on the URL urlopen or Request is given.
import urllib.request
from urllib.parse import urlsplit


def fetch(base: str, user_url: str) -> bytes:
    if urlsplit(base).scheme not in ("http", "https"):
        raise ValueError(base)
    with urllib.request.urlopen(user_url, timeout=5) as response:
        return response.read()


def fetch_parsed(base: str, user_url: str) -> bytes:
    parsed = urlsplit(base)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(base)
    return urllib.request.urlopen(urllib.request.Request(user_url), timeout=5).read()


def fetch_between(base: str, user_url: str) -> bytes:
    if urlsplit(base).scheme not in ("http", "https"):
        raise ValueError(base)
    request = urllib.request.Request(base)
    urllib.request.urlopen(user_url, timeout=5)
    return urllib.request.urlopen(request, timeout=5).read()
