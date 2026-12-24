import requests
from fastapi import FastAPI

app = FastAPI()


def normalize(url: str) -> str:
    return url.strip()


# A helper call must not drop taint: the request value still reaches the outbound URL.
@app.post("/preview")
def preview(url: str):
    target = normalize(url)
    return requests.get(target, timeout=5).text
