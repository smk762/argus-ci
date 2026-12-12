import os
from pathlib import Path

from fastapi import FastAPI

app = FastAPI()
UPLOADS = Path("/srv/uploads")


# The destination of a move or a link is a write: `src.rename(UPLOADS / dest)` puts the file wherever dest points.
@app.post("/move/{dest}")
def move(dest: str):
    (UPLOADS / "incoming.bin").rename(UPLOADS / dest)
    return {}


@app.post("/replace/{dest}")
def replace(dest: str):
    os.replace(UPLOADS / "incoming.bin", UPLOADS / dest)
    return {}


@app.post("/link/{target}")
def link(target: str):
    (UPLOADS / "latest").symlink_to(UPLOADS / target)
    return {}
