from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The guard covers every read before `name` is assigned again; the later assignment doesn't undo it for them.
@app.get("/files/{name}")
def download(name: str):
    if name not in ALLOWED:
        raise HTTPException(404)
    data = (BASE / name).read_bytes()
    name = "default.txt"
    return {"size": len(data), "next": name}
