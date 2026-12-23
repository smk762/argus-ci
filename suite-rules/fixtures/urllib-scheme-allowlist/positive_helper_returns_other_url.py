# A same-file helper checks the scheme of one URL and returns another (pack-argus-ci-262c9616a2): what the caller
# opens was never checked, whether the helper's result is passed straight in or through a variable.
import urllib.request
from urllib.parse import urlparse, urlsplit


def _callback(base: str, callback: str) -> str:
    if urlparse(base).scheme not in ("http", "https"):
        raise ValueError(base)
    return callback


def _mirror(base: str, mirror: str) -> str:
    parsed = urlsplit(base)
    if parsed.scheme != "https":
        raise ValueError(base)
    return mirror


def notify(base: str, callback: str) -> int:
    with urllib.request.urlopen(_callback(base, callback), timeout=5) as response:
        return response.status


def fetch(base: str, mirror: str) -> bytes:
    url = _mirror(base, mirror)
    return urllib.request.urlopen(url, timeout=5).read()


def post(base: str, callback: str):
    return urllib.request.Request(_later(base, callback), method="POST")


def _later(base: str, callback: str) -> str:
    if urlparse(base).scheme not in ("http", "https"):
        raise ValueError(base)
    return callback
