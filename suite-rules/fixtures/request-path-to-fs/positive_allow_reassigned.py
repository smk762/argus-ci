from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# Inside `if name in ALLOWED:` the check covers `name` only until it is assigned again: `other` was never checked.
@app.get("/files/{name}/{other}")
def download(name: str, other: str):
    if name in ALLOWED:
        name = other
        return FileResponse(BASE / name)
    return {}
