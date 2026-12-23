"""Positive fixture for unbounded-read (ai-code-auditor#771): every read lacks a byte cap."""
import tarfile
import urllib.request
import zipfile
from typing import Annotated

from fastapi import FastAPI, File, Request, UploadFile

app = FastAPI()


@app.post("/webhook")
async def webhook(request: Request) -> int:
    raw = await request.body()
    return len(raw)


@app.post("/upload")
async def upload_file(file: UploadFile) -> int:
    data = await file.read()
    return len(data)


def fetch_remote(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as resp:
        return resp.read()


def read_zip_member(archive_path: str, name: str) -> bytes:
    with zipfile.ZipFile(archive_path) as zf:
        return zf.read(name)


def read_tar_member(archive_path: str, name: str) -> bytes:
    with tarfile.open(archive_path) as tf:
        with tf.extractfile(name) as fh:
            return fh.read()


@app.post("/optional")
async def optional_upload(file: UploadFile | None = None) -> int:
    return len(await file.read()) if file else 0


@app.post("/annotated")
async def annotated_upload(file: Annotated[UploadFile, File()]) -> int:
    return len(await file.read())


def fetch_assigned(url: str) -> bytes:
    resp = urllib.request.urlopen(url, timeout=10)
    return resp.read()


def zip_assigned(archive_path: str, name: str) -> bytes:
    zf = zipfile.ZipFile(archive_path)
    return zf.read(name)


def tar_assigned(tf: tarfile.TarFile, name: str) -> bytes:
    member = tf.extractfile(name)
    return member.read()


@app.post("/json")
async def json_body(request: Request) -> int:
    return len(await request.json())


@app.post("/form")
async def form_body(request: Request) -> int:
    return len(await request.form())


@app.post("/named")
async def another_name(http_request: Request) -> int:
    return len(await http_request.body())


@app.post("/joined")
async def joined_stream(r: Request) -> int:
    return len(b"".join([chunk async for chunk in r.stream()]))


@app.post("/looped")
async def looped_stream(request: Request) -> int:
    data = b""
    async for chunk in request.stream():
        data += chunk
    return len(data)
