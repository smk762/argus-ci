"""Negative fixture for credential-plain-http: the URL is fixed or judged, or no credential is written."""
import urllib.request

import httpx
import requests
from argus_cortex.net import plaintext_credential_host as _plaintext_host
from argus_cortex.peers import peer_auth_headers

API = "https://api.github.com"
ENDPOINTS = {"a": "https://a.example/v1", "b": "https://b.example/v1"}


def through_cortex(url: str) -> None:
    httpx.get(url, headers=peer_auth_headers("widget", url), timeout=10)


def judged(url: str, token: str) -> None:
    headers = {}
    if _plaintext_host(url) is None:
        headers["Authorization"] = f"Bearer {token}"
    httpx.get(url, headers=headers, timeout=10)


def _refuse_plain(url: str) -> None:
    if host := _plaintext_host(url):
        raise ValueError(f"no token over plain http to {host}")


def judged_by_a_helper(url: str, token: str) -> None:
    _refuse_plain(url)
    httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)


def https_only(url: str, token: str) -> None:
    if not url.startswith("https://"):
        raise ValueError("https only")
    httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)


def fixed_host(path: str, token: str) -> None:
    url = f"{API}/{path}"
    requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)


def fixed_request(token: str) -> urllib.request.Request:
    req = urllib.request.Request(API + "/user", headers={"Accept": "application/json"})
    req.add_header("Authorization", f"Bearer {token}")
    return req


def from_a_table(provider: str, key: str) -> None:
    requests.post(ENDPOINTS[provider], headers={"X-API-Key": key}, timeout=10)


def _target(model: str) -> tuple[str, dict[str, str]]:
    return f"{API}/models/{model}", {}


def from_a_helper(model: str, key: str) -> None:
    url, extra = _target(model)
    requests.post(url, data=extra, headers={"Authorization": f"Bearer {key}"}, timeout=10)


def this_machine(port: int, token: str) -> None:
    httpx.get(f"http://127.0.0.1:{port}/x", headers={"Authorization": f"Bearer {token}"}, timeout=10)


def in_process(app: object, token: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://broker",
                             headers={"Authorization": f"Bearer {token}"})


def _github_headers(token: str) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def built_for_a_fixed_host(token: str) -> None:
    requests.get(f"{API}/user", headers=_github_headers(token), timeout=10)


def reads_one(request: requests.Request) -> str:
    return request.headers.get("Authorization") or request.headers["X-API-Key"]


def waived(sidecar: str, token: str) -> None:
    httpx.get(sidecar, headers={"Authorization": token}, timeout=10)  # nosemgrep: credential-plain-http the compose network only


FIELDS = {"token": "name of a field", "authorization_url": "https://example.test/authorize"}
