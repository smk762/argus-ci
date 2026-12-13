from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

app = FastAPI()
RECORDINGS = Path("/srv/recordings")


# A function named like a check is not argus_cortex.fs: the rule doesn't trust a name (ai-code-auditor#771).
def is_safe_name(value: str) -> bool:
    return value.isalnum()


@app.get("/pred/{name}")
def pred(name: str):
    if not is_safe_name(name):
        raise HTTPException(400)
    return FileResponse(RECORDINGS / name)


def validate_name(value: str) -> None:
    if not value.isalnum():
        raise HTTPException(400)


@app.get("/val/{name}")
def val(name: str):
    validate_name(name)
    return FileResponse(RECORDINGS / name)


def safe_name(value: str) -> str:
    return value


@app.get("/local/{name}")
def local(name: str):
    safe_name(name)
    return FileResponse(RECORDINGS / name)
