from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()
BASE = Path("/srv/files")


# A function's own non-empty literal, assigned ahead of the check and still a literal there.
@app.get("/models/{name}")
def models(name: str):
    known = {"a.glb": 1, "b.glb": 2}
    if name in known:
        return FileResponse(BASE / name)
    return {}


@app.get("/files/{name}")
def files(name: str, wide: bool):
    names = ["a.txt"]
    if wide:
        names = ["a.txt", "b.txt"]
    if name in names:
        return FileResponse(BASE / name)
    return {}
