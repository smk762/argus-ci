import requests
from fastapi import FastAPI

app = FastAPI()
cache: dict[str, str] = {}


# `if url not in cache: raise` is not an allow-list: the cache holds whatever was requested.
@app.post("/preview")
def preview(url: str):
    if url not in cache:
        raise ValueError("missing")
    return requests.get(url, timeout=5).text
