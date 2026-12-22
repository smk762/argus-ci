from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from .store import load_models, load_names

app = FastAPI()
BASE = Path("/srv/files")


# A local literal is an allow-list only while it is still that literal (pack-argus-ci-8acbfcb9ec): not once it is
# added to, deleted, or assigned something else in a branch.
@app.get("/added/{name}")
def added(name: str, extra: list[str]):
    names = ["a.txt", "b.txt"]
    names += extra
    if name in names:
        return FileResponse(BASE / name)
    return {}


@app.get("/merged/{name}")
def merged(name: str):
    models = {"a.glb": 1}
    models |= load_models()
    if name in models:
        return FileResponse(BASE / name)
    return {}


@app.get("/deleted/{name}")
def deleted(name: str):
    names = ["a.txt", "b.txt"]
    del names
    if name in names:  # noqa: F821 the rule must not read a deleted name as the literal
        return FileResponse(BASE / name)
    return {}


@app.get("/branch/{name}")
def branch(name: str, refresh: bool):
    names = ["a.txt", "b.txt"]
    if refresh:
        names = load_names()
    if name in names:
        return FileResponse(BASE / name)
    return {}


@app.get("/loop/{name}")
def loop(name: str, extras: list[list[str]]):
    names = ["a.txt", "b.txt"]
    for extra in extras:
        names += extra
    if name in names:
        return FileResponse(BASE / name)
    return {}


# The value checked against a local dict is assigned again in the body: `other` was never checked.
@app.get("/rebound/{name}/{other}")
def rebound(name: str, other: str):
    models = {"a.glb": 1}
    if name in models:
        name = other
        return FileResponse(BASE / name)
    return {}
