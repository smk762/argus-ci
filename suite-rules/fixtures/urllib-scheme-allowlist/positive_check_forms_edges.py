# Checks that do not allow only http(s): a denylist, a prefix that is not http(s), and an http(s) check on
# another URL through a validator.
import urllib.request
from urllib.parse import urlsplit


def denylist(url: str):
    if urlsplit(url).scheme == "file":
        raise ValueError(url)
    return urllib.request.Request(url)


def not_ftp(url: str):
    if urlsplit(url).scheme != "ftp":
        return urllib.request.Request(url)
    return None


def wrong_prefix(url: str):
    if not url.startswith(("file://", "https://")):
        return None
    return urllib.request.Request(url)


def _require_http(url: str) -> None:
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(url)


def validated_other(base: str, callback: str):
    _require_http(base)
    return urllib.request.Request(callback)
