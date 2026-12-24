import os
from pathlib import Path

from fastapi import FastAPI

app = FastAPI()
BASE = Path("/srv/files")


@app.get("/exists/{name}")
def exists(name: str):
    return {"exists": os.stat(BASE / name).st_size}


@app.get("/listdir/{name}")
def listdir(name: str):
    return os.listdir(BASE / name)
