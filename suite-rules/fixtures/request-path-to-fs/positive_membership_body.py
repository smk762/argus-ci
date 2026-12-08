from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()
BASE = Path("/srv/files")
cache: dict[str, bytes] = {}


# Inside `if name in cache:` the name is one requested before, not one that was checked.
@app.get("/files/{name}")
def download(name: str):
    if name in cache:
        return FileResponse(BASE / name)
    cache[name] = b""
    return {}
