from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The guard comes before the loop, and the inner loop checks before it assigns. The outer loop's read after the inner
# loop sees the last item assigned, which no guard saw.
@app.get("/docs/{name}")
def docs(name: str, groups: list[list[str]]):
    if name not in ALLOWED:
        raise HTTPException(404)
    out = []
    for group in groups:
        for nxt in group:
            if name not in ALLOWED:
                raise HTTPException(404)
            name = nxt
        out.append(open(BASE / name).read())
    return out
