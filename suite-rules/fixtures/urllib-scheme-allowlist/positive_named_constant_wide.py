# The scheme is `not in` a named constant that this file sets to more than http and https, or to something that is
# not a literal (pack-argus-ci-3ada14b900): file:, ftp: and data: pass the check.
import urllib.request
from urllib.parse import urlparse, urlsplit

ALLOWED = ("http", "https", "file")
FETCHABLE = frozenset({"https", "ftp"})
SCHEMES = tuple(sorted(urllib.request.build_opener().handlers))


def own_check(url: str):
    if urlsplit(url).scheme not in ALLOWED:
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def own_check_parsed(url: str):
    parsed = urlsplit(url)
    if parsed.scheme not in FETCHABLE or not parsed.hostname:
        raise ValueError(url)
    return urllib.request.Request(url)


def not_a_literal(url: str):
    if urlsplit(url).scheme not in SCHEMES:
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def _endpoint(base: str, path: str) -> str:
    if urlparse(base).scheme not in ALLOWED:
        raise ValueError(base)
    return base.rstrip("/") + path


def through_a_helper(base: str) -> int:
    with urllib.request.urlopen(_endpoint(base, "/health"), timeout=5) as response:
        return response.status


def through_a_variable(base: str) -> int:
    health = _endpoint(base, "/health")
    with urllib.request.urlopen(health, timeout=5) as response:
        return response.status


def _require(url: str) -> None:
    if urlsplit(url).scheme not in FETCHABLE:
        raise ValueError(url)


def through_a_validator(url: str):
    _require(url)
    return urllib.request.Request(url)
