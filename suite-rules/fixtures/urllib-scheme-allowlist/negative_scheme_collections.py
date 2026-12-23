import urllib.request
from urllib.parse import urlsplit


def a_list(url: str):
    if urlsplit(url).scheme not in ["https", "http"]:
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def a_frozenset(url: str):
    if urlsplit(url).scheme not in frozenset({"http", "https"}):
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def one_scheme(url: str):
    if urlsplit(url).scheme not in ("https",):
        raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)
