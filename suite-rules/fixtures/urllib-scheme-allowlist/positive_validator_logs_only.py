"""Positive fixture: validator that only logs on bad scheme does not guard urlopen."""
import logging
import urllib.request
from urllib.parse import urlsplit

log = logging.getLogger(__name__)


def _check_log_only(u: str) -> None:
    if urlsplit(u).scheme not in ("http", "https"):
        log.warning("unexpected scheme: %s", u)


def fetch(user_url: str) -> bytes:
    _check_log_only(user_url)
    with urllib.request.urlopen(user_url, timeout=10) as resp:
        return resp.read(1024)
