# The scheme is `not in` a named constant: one this file sets to a literal of only http and https, or one it imports
# (its value is not checked).
import urllib.request
from urllib.parse import urlparse, urlsplit

from .config import URL_SCHEMES

SCHEMES = ("http", "https")
_HTTP: frozenset[str] = frozenset({"http", "https"})


def own_check(url: str):
    if urlsplit(url).scheme not in SCHEMES:
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def own_check_annotated(url: str):
    parsed = urlsplit(url)
    if parsed.scheme not in _HTTP or not parsed.hostname:
        raise ValueError(url)
    return urllib.request.Request(url)


def imported(url: str):
    if urlsplit(url).scheme not in URL_SCHEMES:
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def _endpoint(base: str, path: str) -> str:
    if urlparse(base).scheme not in SCHEMES:
        raise ValueError(base)
    return base.rstrip("/") + path


def through_a_helper(base: str) -> int:
    with urllib.request.urlopen(_endpoint(base, "/health"), timeout=5) as response:
        return response.status
