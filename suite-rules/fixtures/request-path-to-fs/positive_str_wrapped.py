import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()
ROOT = Path("/srv/uploads")


# str() of a joined path is still the path the caller chose.
@app.get("/files/{name}")
def download(name: str):
    return open(str(ROOT / name)).read()
