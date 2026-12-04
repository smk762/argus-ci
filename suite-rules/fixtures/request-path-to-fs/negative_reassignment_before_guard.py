from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
BASE = Path("/srv/files")
ALLOWED = {"a.txt", "b.txt"}


# The same assignment before the guard and after it. The guard saw the value the open() uses; the later
# assignment must not reach back past the guard to the earlier one.
@app.get("/files/{name}/{other}")
def download(name: str, other: str):
    name = other
    if name not in ALLOWED:
        raise HTTPException(404)
    data = open(BASE / name).read()
    name = other
    print(name)
    return data
