import requests
from fastapi import FastAPI

app = FastAPI()


# The fetch runs before the validator sees anything, so capturing the validator's result does not check the URL.
@app.get("/preview")
def preview(url: str):
    body = validate_response(requests.get(url, timeout=5))
    return body
