from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The loop checks name again, but only after reading it: from the second pass on the read sees the value
# the loop assigned, before any guard has checked it.
@app.get("/files/{name}")
def download(name: str, more: list[str]):
    if name not in ALLOWED:
        raise HTTPException(404)
    out = []
    for nxt in more:
        out.append(open(BASE / name).read())
        if name not in ALLOWED:
            raise HTTPException(404)
        name = nxt
    return out
