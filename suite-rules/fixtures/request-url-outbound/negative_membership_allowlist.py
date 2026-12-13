import requests
from fastapi import FastAPI

app = FastAPI()
ALLOWED_URLS = {"https://a.example.com/x"}


class Settings:
    ALLOWED_URLS = ("https://a.example.com/x",)


settings = Settings()


# Inside `if X in C:` with C an allow-list (a constant, an allow-named name, a literal), X is one of its values.
@app.get("/const")
def const(url: str):
    if url in ALLOWED_URLS:
        return requests.get(url, timeout=5).text
    return ""


@app.get("/attr")
def attr(url: str):
    if url in settings.ALLOWED_URLS:
        return requests.get(url, timeout=5).text
    return ""


@app.get("/named")
def named(url: str, allowed_urls: frozenset[str] = frozenset()):
    if url in allowed_urls:
        return requests.get(url, timeout=5).text
    return ""


@app.get("/inline")
def inline(url: str):
    if url in ("https://a.example.com/x", "https://b.example.com/y"):
        return requests.get(url, timeout=5).text
    return ""


@app.get("/local")
def local(url: str):
    urls = ["https://a.example.com/x"]
    if url in urls:
        return requests.get(url, timeout=5).text
    return ""
