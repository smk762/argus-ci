from pathlib import Path

from argus_cortex.fs import is_within
from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()
ROOT = Path("/srv/files")


# The else and elif of a compound test run when the containment check may have failed.
@app.get("/else/{name}")
def compound_else(name: str):
    p = ROOT / name
    if is_within(ROOT, p) and name != "index":
        return {"cached": True}
    else:
        return FileResponse(p)


@app.get("/elif/{name}")
def compound_elif(name: str, raw: bool):
    p = ROOT / name
    if is_within(ROOT, p) and name != "index":
        return {"cached": True}
    elif raw:
        return FileResponse(p)
