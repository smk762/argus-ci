from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The same in a while loop, with the assignment nested in an if: the next pass reads it.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    if name not in ALLOWED:
        raise HTTPException(404)
    out = []
    while more:
        out.append(open(BASE / name).read())
        if more[0]:
            name = more.pop()
    return out
