# A same-file helper checks the URL it is given, but the caller opens a different one
# (pack-argus-ci-8b549c5435): only the helper's result is a checked URL.
import urllib.request
from urllib.parse import urlparse


def _endpoint(base: str, path: str) -> str:
    if urlparse(base).scheme not in ("http", "https"):
        raise ValueError(base)
    return base.rstrip("/") + path


def health(base: str, callback: str) -> int:
    _endpoint(base, "/health")
    with urllib.request.urlopen(callback, timeout=5) as response:
        return response.status
