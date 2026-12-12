# argus-safelight#116 after. scripts/record_tape.py http(): the scheme check is in this function,
# and the opener (not urlopen) is what performs the GET. Request still takes the checked URL.
import json
import urllib.parse
import urllib.request


def _http_only_opener():
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.HTTPHandler())
    opener.add_handler(urllib.request.HTTPSHandler())
    opener.add_handler(urllib.request.UnknownHandler())
    return opener


HTTP_ONLY = _http_only_opener()


def http(method: str, url: str, body=None, timeout: float = 900):
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(f"refusing a non-http(s) URL: {url!r}")
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"} if data else {})
    return HTTP_ONLY.open(request, timeout=timeout)
