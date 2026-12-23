# A scheme check that does not stop the call: after it, in another branch, or only logged
# (pack-argus-ci-eff1b731dc).
import logging
import urllib.request
from urllib.parse import urlsplit

log = logging.getLogger(__name__)


def after(url: str):
    response = urllib.request.urlopen(url, timeout=5)
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(url)
    return response


def other_branch(url: str, strict: bool):
    if strict:
        if urlsplit(url).scheme not in ("http", "https"):
            raise ValueError(url)
    return urllib.request.urlopen(url, timeout=5)


def only_logs(url: str):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        log.warning("odd scheme: %s", url)
    return urllib.request.urlopen(url, timeout=5)


def prefix_after(url: str):
    request = urllib.request.Request(url)
    if not url.startswith(("http://", "https://")):
        raise ValueError(url)
    return request
