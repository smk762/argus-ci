# #98 shape 3: a Request opened by a known safe opener in another module (ai-code-auditor auditor/http_open.py
# refuses any scheme but http(s) before it opens anything).
import json
import urllib.request

from auditor import http_open


class Client:
    def __init__(self, base: str) -> None:
        self.base = base

    def call(self, path: str):
        req = urllib.request.Request(self.base + path, method="GET")
        try:
            with http_open.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read())
        except OSError:
            return None

    def post(self, path: str, body: dict):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST")
        return http_open.urlopen(req, timeout=30)

    def head(self, path: str):
        req = urllib.request.Request(self.base + path, method="HEAD")
        resp = http_open.urlopen(req, timeout=30)
        return resp.status

    def inline(self, path: str):
        return http_open.urlopen(urllib.request.Request(self.base + path), timeout=30)
