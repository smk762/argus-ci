# A Request opened by anything but a listed safe opener is checked as before.
import urllib.request


def call(opener, base: str, path: str):
    req = urllib.request.Request(base + path)
    with opener.urlopen(req, timeout=30) as resp:
        return resp.read()


def default(base: str):
    req = urllib.request.Request(base)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()
