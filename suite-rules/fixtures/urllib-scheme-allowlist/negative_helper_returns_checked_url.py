# A same-file helper that checks the scheme of the URL it returns: the URL itself, something built from it, or the
# parsed URL put back together.
import urllib.request
from urllib.parse import urlsplit, urlunsplit


def _checked(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(url)
    return url


def _normalised(url: str, path: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise ValueError(url)
    return urlunsplit(parts._replace(path=path))


def _stripped(url: str) -> str:
    url = url.strip()
    if urlsplit(url).scheme not in {"https"}:
        raise ValueError(url)
    return url.rstrip("/")


def a(url: str):
    return urllib.request.urlopen(_checked(url), timeout=5)


def b(url: str):
    target = _normalised(url, "/v1")
    return urllib.request.Request(target)


def c(url: str):
    return urllib.request.Request(_stripped(url), method="HEAD")
