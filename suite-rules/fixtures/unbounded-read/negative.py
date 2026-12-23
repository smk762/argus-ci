"""Negative fixture for unbounded-read (ai-code-auditor#771): every read is bounded."""
import tarfile
import urllib.request
import zipfile

from argus_cortex.limits import read_body, read_member, read_response, read_upload
from fastapi import FastAPI, Request, UploadFile

app = FastAPI()


@app.post("/webhook")
async def webhook_capped(request: Request) -> int:
    raw = await read_body(request, max_bytes=1 << 20)
    return len(raw)


@app.post("/webhook-middleware")
async def webhook_behind_body_cap(request: Request) -> int:
    raw = await request.body()  # nosemgrep: unbounded-read enforced by argus_cortex.server.BodyCap
    return len(raw)


@app.post("/upload")
async def upload_capped(file: UploadFile) -> int:
    data = await read_upload(file, max_bytes=10 << 20)
    return len(data)


def fetch_remote_capped(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as resp:
        return read_response(resp, max_bytes=1 << 20)


def fetch_remote_bounded_read(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as resp:
        return resp.read(65536)


def read_zip_capped(archive_path: str, name: str) -> bytes:
    with zipfile.ZipFile(archive_path) as zf:
        return read_member(zf, name, max_bytes=1 << 20)


def read_tar_capped(archive_path: str, name: str) -> bytes:
    with tarfile.open(archive_path) as tf:
        return read_member(tf, name, max_bytes=1 << 20)


async def optional_capped(file: UploadFile | None = None) -> bytes:
    return await file.read(65536) if file else b""


def fetch_assigned_bounded(url: str) -> bytes:
    resp = urllib.request.urlopen(url, timeout=10)
    return resp.read(65536)


@app.post("/stream-capped")
async def stream_capped(request: Request) -> int:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 1 << 20:
            raise ValueError("too large")
        data += chunk
    return len(data)


@app.post("/stream-to-disk")
async def stream_to_disk(request: Request) -> int:
    n = 0
    with open("/srv/upload.bin", "wb") as f:
        async for chunk in request.stream():
            n = max(n, f.write(chunk))
    return n


async def upstream_json(client, r) -> dict:
    return await r.json()  # a client's response, not a route's request
