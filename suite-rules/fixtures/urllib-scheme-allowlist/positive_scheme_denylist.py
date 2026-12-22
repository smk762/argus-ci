# `not in` a collection that isn't http and https only leaves file:, data: or ftp: open.
import urllib.request
from urllib.parse import urlsplit


def refuses_everything_but_ftp(url: str):
    if urlsplit(url).scheme not in ("ftp",):
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def lets_file_through(url: str):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https", "file"}:
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def _endpoint(url: str) -> str:
    if urlsplit(url).scheme not in ["http", "data"]:
        raise ValueError(url)
    return url


def through_a_helper(url: str):
    return urllib.request.urlopen(_endpoint(url), timeout=5)
