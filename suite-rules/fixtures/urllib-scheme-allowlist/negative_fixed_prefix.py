# #98 shape 1: the URL starts with a fixed http(s) prefix, as an f-string or a concatenation, given inline or
# assigned to the variable that is opened. Its scheme can't be anything else.
import urllib.request

OWNER = "example"


def rest(token: str, path: str):
    return urllib.request.Request(f"https://api.github.com{path}", headers={"Authorization": f"Bearer {token}"})


def health(port: str) -> int:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
        return resp.status


def icon(slug: str) -> bytes:
    url = f"https://cdn.example.net/icons/{slug}.svg"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "x"}), timeout=20) as r:
        return r.read()


def joined(path: str):
    url = "https://example.com/api/" + path
    return urllib.request.Request(url)


def repo(name: str):
    return urllib.request.Request("https://api.github.com/repos/" + OWNER + "/" + name)
