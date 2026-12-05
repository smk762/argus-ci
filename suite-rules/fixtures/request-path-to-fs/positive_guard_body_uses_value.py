from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()
BASE = Path("/srv/files")
cache: dict = {}


# The guard clears the value from its check on, and its body runs only when the check failed. A body that does more
# with the value than reject or log (here, builds a path and serves it) is not a guard.
@app.get("/files/{name}")
def download(name: str):
    if name not in cache:
        path = BASE / name
        return FileResponse(path)
    return cache[name]
