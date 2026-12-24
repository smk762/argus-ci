from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")


# is_file() runs before the containment check, so it still says whether any path exists.
@app.get("/files/{name}")
def probe(name: str):
    p = (BASE / name).resolve()
    if not p.is_file() or not p.is_relative_to(BASE):
        raise HTTPException(404)
    return {}
