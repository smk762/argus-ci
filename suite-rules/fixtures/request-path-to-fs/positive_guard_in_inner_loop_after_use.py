from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The re-check sits in an inner loop that comes after the read, so the outer loop's second pass reads
# the value it assigned before anything checked it.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    if name not in ALLOWED:
        raise HTTPException(404)
    out = []
    for nxt in more:
        out.append(open(BASE / name).read())
        for nxt in more:
            if name not in ALLOWED:
                raise HTTPException(404)
        name = nxt
    return out
