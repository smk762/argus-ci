# #98 shape 2: other ways of writing the check that allows only http(s) on the URL that is opened.
import urllib.parse
import urllib.request
from urllib.parse import urlparse, urlsplit

SCHEMES = ("http", "https")


def only_https(url: str):
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError(url)
    return urllib.request.Request(url)


def only_https_parsed(url: str):
    parts = urlparse(url)
    if parts.scheme != "https":
        raise ValueError(url)
    return urllib.request.Request(url)


def constant(url: str):
    if urlsplit(url).scheme.lower() not in SCHEMES:
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def a_set(url: str):
    if urlsplit(url).scheme not in {"http", "https"}:
        raise ValueError(url)
    return urllib.request.Request(url, method="POST")


def with_host(url: str):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(url)
    return urllib.request.Request(url, data=b"")


def prefixed(url: str):
    if not url.startswith(("http://", "https://")):
        return None
    return urllib.request.Request(url, method="HEAD")
