import requests
from fastapi import FastAPI

app = FastAPI()
A, B, C, D = "a", "b", "c", "d"


@app.get("/many")
def many(host: str):
    # The fifth placeholder in the authority: past the ones the rule tells apart, so the whole call is the sink.
    # format() hands the argument's taint to its result, so the call carries it.
    return requests.get("https://{}{}{}{}{}/x".format(A, B, C, D, host), timeout=5).text
