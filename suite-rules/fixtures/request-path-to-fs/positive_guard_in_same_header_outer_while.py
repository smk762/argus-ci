from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# Nested `while True:` loops: the guard is in the outer one. The inner loop reads, then assigns, so its second pass
# reads a value no guard saw. Equal header text must not let the outer loop's guard stand for the inner one's.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    out = []
    while True:
        if name not in ALLOWED:
            raise HTTPException(404)
        while True:
            out.append(open(BASE / name).read())
            for nxt in more:
                name = nxt
            if not more:
                return out
