from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The use comes before the assignment in the loop body, but from the second pass on it reads the value
# the loop assigned, which the guard never saw.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    if name not in ALLOWED:
        raise HTTPException(404)
    out = []
    for nxt in more:
        out.append(open(BASE / name).read())
        name = nxt
    return out
