"""`safetensors` is a file format, not a claim that a name is safe: membership in such a set clears nothing."""
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter()
BASE = Path("/srv/models")
safetensors_seen: set[str] = set()


@router.get("/models/{name}")
def model(name: str):
    if name in safetensors_seen:
        return FileResponse(BASE / name)
