import os
from pathlib import Path

from fastapi import HTTPException, UploadFile

DEFAULT_EXPOSED_LABELS = ("FEMALE_BREAST_EXPOSED",)
LOCAL_LABELS: tuple[str, ...] = ()
DEFAULT_EXPOSED_LABELS: tuple[str, ...] = LOCAL_LABELS


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in ("1", "true", "yes")


def safe_join(root: Path, name: str) -> Path:
    return root / name


async def safe_name(value: str) -> str:
    return value


class WriteGuard:
    def __init__(self) -> None:
        self.allowed = True


async def read_upload(upload: UploadFile, field: str, limit: int) -> bytes:
    chunks, size = [], 0
    while chunk := await upload.read(1024 * 1024):
        size += len(chunk)
        if size > limit:
            raise HTTPException(413, f"{field} is too large")
        chunks.append(chunk)
    return b"".join(chunks)


async def _read_image_upload(upload, limit):
    body = bytearray()
    while True:
        part = await upload.read(65536)
        if not part:
            return bytes(body)
        body += part
        if len(body) > limit:
            raise ValueError("too large")


async def read_upload_capped(limit: int, file: UploadFile | None = None) -> bytes:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("too large")
    return data


def read_upload_bytes(upload: UploadFile, limit: int) -> bytes:
    return upload.file.read(limit + 1)[:limit]
