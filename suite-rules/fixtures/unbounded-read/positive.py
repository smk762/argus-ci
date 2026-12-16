"""Positive fixture for unbounded-read (ai-code-auditor#771): every read lacks a byte cap."""
import tarfile
import urllib.request
import zipfile

from fastapi import FastAPI, Request, UploadFile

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
