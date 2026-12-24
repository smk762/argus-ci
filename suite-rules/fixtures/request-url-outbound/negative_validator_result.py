import requests
from fastapi import FastAPI

app = FastAPI()


# The validator raises on a bad URL, so what it returns is checked.
@app.post("/preview")
def preview(url: str):
    target = validate_url(url)
    return requests.get(target, timeout=5).text


@app.get("/nodes/{node_id}")
def node(node_id: str):
    found = get_or_404(node_id)
    return requests.get(found.url, timeout=5).json()
