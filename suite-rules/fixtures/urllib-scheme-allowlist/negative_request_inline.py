import urllib.request
from urllib.parse import urlsplit


# argus-ci .github/actions/indexnow/indexnow.py _get: the scheme check covers the URL of a Request built inline
# in the urlopen call. urlopen(Request(...)) is not a call to an unchecked helper named Request.
def get(url: str) -> str | None:
    if urlsplit(url).scheme not in ("http", "https"):
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "x"}), timeout=15) as r:
            return r.read().decode("utf-8", "replace")
    except OSError:
        return None
