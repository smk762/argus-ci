"""Negative fixture: relative_to() inside try/except that re-raises or returns still confines the path."""
from pathlib import Path
from fastapi import FastAPI, HTTPException

app = FastAPI()
ROOT = Path("/srv/data")


@app.get("/reraise-resolve")
def reraise_resolve(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="escape")
    return open(p).read()


@app.get("/return-assigned")
def return_assigned(name: str):
    p = (ROOT / name).resolve()
    try:
        p.relative_to(ROOT.resolve())
    except ValueError:
        return ""
    return open(p).read()
