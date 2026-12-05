from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# Nested `while True:` loops with the guard in the inner one, ahead of the read: every inner pass checks the value
# it reads, whatever the previous pass assigned.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    out = []
    while True:
        while True:
            if name not in ALLOWED:
                raise HTTPException(404)
            out.append(open(BASE / name).read())
            for nxt in more:
                name = nxt
            if not more:
                return out


# A value assigned only from constants after the guard is not request input.
@app.get("/docs/{name}")
def docs(name: str, more: list[str]):
    if name not in ALLOWED:
        raise HTTPException(404)
    out = []
    for _ in more:
        out.append(open(BASE / name).read())
        name = "index.txt"
    return out
