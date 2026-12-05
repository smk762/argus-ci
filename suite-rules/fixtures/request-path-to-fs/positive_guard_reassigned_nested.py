from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The guard checked the old value. The assignment inside the `if` gives `name` one it never saw, and that
# value reaches the open() after the `if`. Only the second open is a hit; the first is guarded.
@app.get("/files/{name}/{other}")
def download(name: str, other: str, swap: bool):
    if name not in ALLOWED:
        raise HTTPException(404)
    first = open(BASE / name).read()
    if swap:
        name = other
    return first + open(BASE / name).read()
