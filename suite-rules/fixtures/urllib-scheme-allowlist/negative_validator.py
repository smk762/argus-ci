# A same-file validator called on the URL before it is opened (argus-atlas scripts/fetch_civitai_lora.py).
import urllib.parse
import urllib.request


def _require_http(url: str, what: str) -> None:
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise SystemExit(f"{what} is not http(s): {url!r}")


def fetch_json(url: str):
    _require_http(url, "metadata URL")
    return urllib.request.Request(url, headers={"Accept": "application/json"})


def download(url: str, token: str):
    _require_http(url, "download URL")
    url += "&token=" + urllib.parse.quote(token)
    return urllib.request.Request(url)
