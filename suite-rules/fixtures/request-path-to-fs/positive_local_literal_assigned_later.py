from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from .store import load_names

app = FastAPI()
BASE = Path("/srv/files")


# The literal is assigned after the check (pack-argus-ci-8acbfcb9ec): at the check, `names` is whatever was loaded.
@app.get("/files/{name}")
def download(name: str):
    names = load_names()
    if name in names:
        response = FileResponse(BASE / name)
    names = ["a.txt", "b.txt"]
    return response
