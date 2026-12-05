import requests
from fastapi import FastAPI

app = FastAPI()
BASE = "https://api.example.com"


@app.get("/search")
def search(q: str):
    # A literal starting with `?` closes the authority BASE chose; the request's value only fills the query.
    return requests.get(BASE + "?search=" + q, timeout=5).text


@app.get("/anchor")
def anchor(section: str):
    return requests.get(BASE + "#" + section, timeout=5).text
