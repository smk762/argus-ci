import dataclasses
import hashlib
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path


# Local copies of argus_cortex.timestamps.
def utc_now() -> datetime:
    return datetime.now(UTC)


def _utcnow_str() -> str:
    return datetime.now(UTC).isoformat()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


async def now_iso() -> str:
    return datetime.now(UTC).isoformat()


# A local copy of argus_cortex.numeric.clamp01 (NaN comes back as 1.0).
def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def unit(value):
    return min(1, max(0, value))


# Local copies of argus_cortex.hashing.
def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def text_sha256(text: str) -> str:
    return hashlib.new("sha256", text.encode()).hexdigest()


# Local copies of argus_cortex.fs.write_atomic / fsync_dir.
def atomic_write_text(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


# The rename is still the copy when the function also copies a record on the way.
def write_atomic_record(path: Path, record, **changes) -> None:
    record = dataclasses.replace(record).replace(**changes)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(record.text)
    tmp.replace(path)


def fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# A local copy of argus_cortex.server.env_flag under another name.
def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in ("1", "true", "yes", "on")
