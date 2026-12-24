from pathlib import Path

from fastapi import FastAPI

app = FastAPI()
BASE = Path("/srv/files")
SEEN: set[str] = set()


@app.get("/files/{name}")
def download(name: str):
    if name not in SEEN:
        raise ValueError("missing")
    return open(BASE / name).read()
