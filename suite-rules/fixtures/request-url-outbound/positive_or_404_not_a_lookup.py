import requests
from fastapi import FastAPI

from .remote import fetch_or_404, load_or_404

app = FastAPI()


# A name ending in `_or_404` is no URL check unless it is a lookup: these fetch or load the URL they are given
# (pack-argus-ci-139abfd734), so it is as unchecked after the call as before.
@app.post("/preview")
def preview(url: str):
    fetch_or_404(url)
    return requests.get(url, timeout=5).text


@app.post("/mirror")
def mirror(url: str):
    load_or_404(url)
    return requests.get(url, timeout=5).text
