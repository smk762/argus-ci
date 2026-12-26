"""Positive fixture: relative_to() inside try/except that swallows ValueError does not sanitize."""
from pathlib import Path
from fastapi import FastAPI

app = FastAPI()
ROOT = Path("/srv/data")


@app.get("/swallow-resolve")
def swallow_resolve(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT.resolve())
    except ValueError:
        pass
    return open(p).read()


@app.get("/swallow-assigned")
def swallow_assigned(name: str):
    p = (ROOT / name).resolve()
    try:
        p.relative_to(ROOT.resolve())
    except Exception:
        pass
    return open(p).read()
