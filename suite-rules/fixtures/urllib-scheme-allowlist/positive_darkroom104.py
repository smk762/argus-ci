# argus-darkroom#104 before. demo/smoke.py post() at 61b8ba570c777b8b6d70ad75d2d4646e193cffeb.
# Request(base + path) and urlopen, with no scheme allowlist.
import urllib.error
import urllib.request


def post(base: str, path: str, body: dict) -> tuple[int, str]:
    request = urllib.request.Request(
        base + path, b"{}", {"Content-Type": "application/json", "Origin": base}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()
