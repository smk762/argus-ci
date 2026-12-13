from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# Inside `if X in C:` with C an allow-list (a constant, an allow-named name, a literal), X is one of its values.
@app.get("/const/{name}")
def const(name: str):
    if name in ALLOWED:
        return FileResponse(BASE / name)
    return {}


@app.get("/named/{name}")
def named(name: str, permitted_names: frozenset[str] = frozenset()):
    if name in permitted_names:
        return FileResponse(BASE / name)
    return {}


@app.get("/inline/{name}")
def inline(name: str):
    if name in {"a.txt", "b.txt"}:
        return FileResponse(BASE / name)
    return {}
