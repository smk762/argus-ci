from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The guard is in the outer loop, but the inner loop reads and assigns: its second pass reads a value the
# guard never saw. A guard in an enclosing loop doesn't re-check an inner one.
@app.get("/batches/{name}")
def batches(name: str, groups: list[list[str]]):
    out = []
    for group in groups:
        if name not in ALLOWED:
            raise HTTPException(404)
        for nxt in group:
            out.append(open(BASE / name).read())
            name = nxt
    return out
