"""Positive fixture for credential-plain-http: each function sends a credential to a URL nothing has judged."""
import os
import urllib.request

import httpx
import requests

BASE = os.environ.get("WIDGET_URL", "https://widget.example")


def inline(url: str, token: str) -> None:
    requests.post(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)


def added_when_set(base: str, key: str) -> None:
    headers = {"Accept": "application/json"}
    if key:
        headers["X-API-Key"] = key
    httpx.get(f"{base}/items", headers=headers, timeout=10)


def on_a_request(url: str, token: str) -> urllib.request.Request:
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {token}")
    return req


def default_is_https_but_the_operator_sets_it(token: str) -> None:
    httpx.get(f"{BASE}/items", headers={"Authorization": f"Bearer {token}"}, timeout=10)


def one_of_two_requests(url: str, token: str) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    httpx.get("https://api.github.com/user", headers=headers, timeout=10)
    httpx.get(url, headers=headers, timeout=10)


def either_url(url: str, token: str, local: bool) -> None:
    target = "http://127.0.0.1:8120" if local else url
    httpx.get(target, headers={"X-API-Token": token}, timeout=10)


def host_not_finished(suffix: str, token: str) -> None:
    httpx.get(f"http://localhost{suffix}", headers={"Authorization": f"Bearer {token}"}, timeout=10)


def scheme_check_lets_http_through(url: str, token: str) -> None:
    if not url.startswith(("http://", "https://")):
        raise ValueError(url)
    httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)


def merged(url: str, token: str, extra: dict[str, str]) -> None:
    httpx.get(url, headers={**extra, "PRIVATE-TOKEN": token}, timeout=10)


def by_keyword(url: str, token: str) -> None:
    httpx.get(url, headers=dict(Authorization=f"Bearer {token}"), timeout=10)


def client_for(base: str, token: str) -> httpx.Client:
    return httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"} if token else {})
