"""Positive fixture for credential-plain-http: the header is built in one place and sent from another."""
import httpx
from argus_cortex.net import plaintext_credential_host


class Client:
    def __init__(self, base: str, token: str) -> None:
        self.base, self.token = base, token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def items(self) -> httpx.Response:
        return httpx.get(f"{self.base}/items", headers=self._headers(), timeout=10)


class KeptOnTheClient:
    def __init__(self, base: str, token: str) -> None:
        self.base = base
        self.headers = {"X-API-Key": token}


class CheckIsNotUsed:
    def send(self, url: str, token: str) -> None:
        plaintext_credential_host(url)
        httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)
