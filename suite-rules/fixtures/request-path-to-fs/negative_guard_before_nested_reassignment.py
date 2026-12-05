from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The use comes after the guard and before an assignment inside a later `if`, so the guard saw this value.
@app.get("/files/{name}/{other}")
def download(name: str, other: str, swap: bool):
    if name not in ALLOWED:
        raise HTTPException(404)
    data = open(BASE / name).read()
    if swap:
        name = other
        print(name)
    return data
