from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()
BASE = Path("/srv/files")
KNOWN = {"a.txt"}
CACHE: set[str] = set()


# An uppercase name that is not an allow-list does not check the value.
@app.get("/known/{name}")
def known(name: str):
    if name in KNOWN:
        return FileResponse(BASE / name)
    return {}


@app.get("/cache/{name}")
def cache(name: str):
    if name in CACHE:
        return FileResponse(BASE / name)
    CACHE.add(name)
    return {}
