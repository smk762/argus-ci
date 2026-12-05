from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# A while loop that re-checks only after reading: the second pass reads an unchecked value.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    if name not in ALLOWED:
        raise HTTPException(404)
    out = []
    while more:
        out.append(open(BASE / name).read())
        if name not in ALLOWED:
            raise HTTPException(404)
        name = more.pop()
    return out
