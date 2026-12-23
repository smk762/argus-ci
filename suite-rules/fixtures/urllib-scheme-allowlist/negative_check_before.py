# The check leaves before the call, which comes later in the same block or in one nested in it.
import sys
import urllib.request
from urllib.parse import urlsplit


def nested_call(url: str):
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(url)
    for _ in range(3):
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                return response.read(1024)
        except OSError:
            continue
    return b""


def each(urls: list[str]):
    out = []
    for url in urls:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            print("skipped", url)
            continue
        out.append(urllib.request.Request(url))
    return out


def cli(url: str):
    if not url.startswith("https://"):
        print("https only")
        sys.exit(2)
    return urllib.request.urlopen(url, timeout=5)


def bare_return(url: str):
    if urlsplit(url).scheme != "https":
        return
    urllib.request.urlopen(url, timeout=5)
