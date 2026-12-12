import urllib.request


def fetch():
    with urllib.request.urlopen("https://example.com/health", timeout=5) as response:
        return response.status
    urllib.request.Request("http://example.com/caption", data=b"", method="POST")
