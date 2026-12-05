from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The use comes after the guard and before the assignment, so the guard saw this value.
# Only the code after `name = other` loses the guard (positive_guard_reassigned.py).
@app.get("/files/{name}/{other}")
def download(name: str, other: str):
    if name not in ALLOWED:
        raise HTTPException(404)
    response = FileResponse(BASE / name)
    name = other.strip()
    print(name)
    return response
