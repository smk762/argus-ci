from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The guard is inside the loop, so every pass checks the value it reads before the assignment.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    out = []
    for nxt in more:
        if name not in ALLOWED:
            raise HTTPException(404)
        out.append(open(BASE / name).read())
        name = nxt
    return out


# A loop after the guard that reads but never assigns, with the assignment after the loop: every read
# saw the checked value.
@app.get("/docs/{name}")
def docs(name: str, more: list[str], other: str):
    if name not in ALLOWED:
        raise HTTPException(404)
    out = []
    for _ in more:
        out.append(open(BASE / name).read())
    name = other
    print(name)
    return out


# The guard sits in the outer loop; the inner loop assigns after the read, and the outer pass re-checks.
@app.get("/batches/{name}")
def batches(name: str, groups: list[list[str]]):
    out = []
    for group in groups:
        if name not in ALLOWED:
            raise HTTPException(404)
        out.append(open(BASE / name).read())
        for nxt in group:
            name = nxt
    return out
