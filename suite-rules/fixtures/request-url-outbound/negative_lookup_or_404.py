import requests
from fastapi import FastAPI

from .models import Webhook, get_object_or_404, get_or_404

app = FastAPI()


# A lookup that raises 404 for a value it does not hold: the URL is one the app stored.
@app.post("/ping")
def ping(url: str):
    get_object_or_404(Webhook, url)
    return requests.get(url, timeout=5).status_code


@app.post("/ping-first")
def ping_first(url: str):
    get_or_404(url)
    return requests.get(url, timeout=5).status_code
