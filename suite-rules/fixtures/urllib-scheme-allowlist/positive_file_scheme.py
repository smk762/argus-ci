import urllib.request


def leak():
    urllib.request.urlopen("file:///etc/passwd")
    urllib.request.Request("ftp://example.invalid/x")
