import os

from argus_cortex import fs
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from werkzeug.utils import safe_join

app = FastAPI()
ROOT = "/srv/files"


# abspath() and normpath() collapse `..` in the text only: a symlink under ROOT still leads out.
@app.get("/abspath/{name}")
def via_abspath(name: str):
    p = f"{ROOT}/{name}"
    if ROOT != os.path.commonpath([ROOT, os.path.abspath(p)]):
        raise HTTPException(400)
    return FileResponse(p)


@app.get("/normpath/{name}")
def via_normpath(name: str):
    p = f"{ROOT}/{name}"
    if os.path.commonpath([ROOT, os.path.normpath(p)]) != ROOT:
        raise HTTPException(400)
    return FileResponse(p)


# safe_join() trusts its first argument, the base directory, and checks only the ones after it.
@app.get("/base/{name}")
def tainted_base(name: str):
    if safe_join(name, "index.html") is None:
        raise HTTPException(404)
    return FileResponse(name)


# Nor does argus_cortex.fs.safe_join() check its root.
@app.get("/root/{name}")
def tainted_root(name: str):
    fs.safe_join(name, "index.html")
    return FileResponse(name)
