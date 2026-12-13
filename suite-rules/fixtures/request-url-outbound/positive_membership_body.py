import requests
from fastapi import FastAPI

app = FastAPI()
seen: set[str] = set()


# Inside `if url in seen:` the value is one seen before, not one that was checked: seen holds what callers sent.
@app.get("/again")
def again(url: str):
    if url in seen:
        return requests.get(url, timeout=5).text
    seen.add(url)
    return ""


# A local list loaded at runtime is no allow-list either.
@app.get("/known")
def known(url: str, source: str):
    urls = open(source).read().split()
    if url in urls:
        return requests.get(url, timeout=5).text
    return ""


# A literal reassigned before the check no longer holds the literal.
@app.get("/swapped")
def swapped(url: str, source: str):
    hosts = ["https://a.example.com"]
    hosts = open(source).read().split()
    if url in hosts:
        return requests.get(url, timeout=5).text
    return ""
