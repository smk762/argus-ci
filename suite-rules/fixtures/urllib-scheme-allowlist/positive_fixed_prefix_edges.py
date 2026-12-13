# Not a fixed http(s) prefix: the scheme still comes from a variable.
import urllib.request


def from_base(base: str, path: str):
    return urllib.request.Request(f"{base}/api/{path}")


def either(url: str, use_default: bool):
    return urllib.request.urlopen("https://example.com/x" if use_default else url, timeout=5)


def assigned(base: str):
    url = f"{base}/health"
    return urllib.request.Request(url)
