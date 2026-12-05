from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The guard is in the outer loop. The inner loop has the same header, reads and assigns: its second pass
# reads a value no guard saw. Equal header text must not make the outer loop's guard count for the inner one.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    out = []
    for nxt in more:
        if name not in ALLOWED:
            raise HTTPException(404)
        for nxt in more:
            out.append(open(BASE / name).read())
            name = nxt
    return out
