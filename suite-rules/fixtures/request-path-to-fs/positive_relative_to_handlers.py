# Each handler catches relative_to()'s ValueError and goes on, or the path is used before the check.
from pathlib import Path
from fastapi import FastAPI
app = FastAPI()
ROOT = Path("/srv")


@app.get("/a5")
def mixed_handlers_bad(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    except KeyError:
        raise
    except ValueError:
        pass
    return open(p)


@app.get("/b")
def as_swallow(name: str, log):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    except ValueError as e:
        log(e)
    return open(p)


@app.get("/c")
def tuple_swallow(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    except (ValueError, OSError):
        pass
    return open(p)


@app.get("/c2")
def bare_swallow(name: str):
    p = (ROOT / name).resolve()
    try:
        p.relative_to(ROOT)
    except:
        pass
    return open(p)


@app.get("/e3")
def use_before(name: str, log):
    p = ROOT / name
    try:
        open(p)
        p.resolve().relative_to(ROOT)
    except ValueError:
        log("x")
