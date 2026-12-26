import urllib.request


def before_the_reassignment(user_url: str) -> str:
    url = "https://api.example.com/status"
    urllib.request.urlopen(url, timeout=10).read(1024)
    url = user_url
    return url


def literal_last(user_url: str) -> bytes:
    url = user_url
    url = "https://api.example.com/status"
    return urllib.request.urlopen(url, timeout=10).read(1024)
