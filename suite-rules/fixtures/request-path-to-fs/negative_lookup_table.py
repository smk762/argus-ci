from pathlib import Path

from argus_cortex.fs import is_within
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse

app = FastAPI()
ROOT = Path("/srv/files")
PATHS = {"a": ROOT / "a.txt", "b": ROOT / "b.txt"}


# The request picks an entry of a fixed table: it cannot name a path (taint_assume_safe_indexes).
@app.get("/table/{key}")
def table(key: str):
    return FileResponse(PATHS[key])


@app.get("/table")
def table_by_query(request: Request):
    return FileResponse(PATHS[request.query_params["key"]])


@app.get("/within/{name}")
def compound_body(name: str):
    p = ROOT / name
    if is_within(ROOT, p) and name != "index":
        return FileResponse(p)
