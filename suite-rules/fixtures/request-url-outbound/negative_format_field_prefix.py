import requests
from fastapi import FastAPI

app = FastAPI()
PEERS = {"host_url": "inference:8000"}


# The field is `host_url`, filled by the constant dict. `host=` names a different field (one the template doesn't
# have), so the request's value never reaches the authority: a shorter prefix of the field's name is not a match.
@app.get("/x/{h}")
def prefix(h: str):
    return requests.get("https://{host_url}/x".format(host=h, **PEERS), timeout=5).text
