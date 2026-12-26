"""Positive fixture: stream loop with non-cap if, and tar extractfile read(None) / read(-1)."""
import tarfile
from fastapi import FastAPI, Request

app = FastAPI()


@app.post("/stream-skip-empty")
async def stream_skip_empty(request: Request) -> int:
    data = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        data += chunk
    return len(data)


def read_tar_none(archive_path: str, name: str) -> bytes:
    with tarfile.open(archive_path) as tf:
        with tf.extractfile(name) as fh:
            return fh.read(None)


def read_tar_negative(archive_path: str, name: str) -> bytes:
    with tarfile.open(archive_path) as tf:
        fh = tf.extractfile(name)
        return fh.read(-1)
