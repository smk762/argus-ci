"""Positive fixture: an http(s) literal assigned to a variable does not exempt a later untrusted reassignment."""
import urllib.request


def fetch_reassigned(user_url: str) -> bytes:
    url = "https://api.example.com/status"
    url = user_url
    with urllib.request.urlopen(url, timeout=10) as resp:
        return resp.read(1024)
