import copy
import dataclasses
import hashlib
import hmac
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from argus_cortex.fs import write_atomic
from argus_cortex.hashing import sha256_hex
from argus_cortex.numeric import clamp01
from argus_cortex.timestamps import utc_now, utc_now_iso


# Wrappers that call cortex keep one implementation.
def _now() -> str:
    return utc_now_iso()


def now_iso() -> str:
    return utc_now().isoformat()


def _sha256(text: str) -> str:
    return sha256_hex(text.encode())


def _write_atomic(path: Path, data: dict) -> None:
    write_atomic(path, json.dumps(data))


def score(x: float) -> float:
    return clamp01(x)


# `_now` with a parameter computes something else (a window's local time), not the current UTC time.
def _now(cfg) -> datetime:
    return datetime.now(UTC) + timedelta(hours=cfg.offset)


# A clamp to another range is not clamp01.
def _clamp_temperature(t: float) -> float:
    return max(0.1, min(2.0, t))


# A keyed digest is not a plain sha256.
def _sign(key: bytes, body: bytes) -> str:
    return hmac.new(key, body, hashlib.sha256).hexdigest()


# A content id over canonical JSON under a non-hashing name is left to review.
def cache_key(obj: dict) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


# A write that isn't atomic, under a name that doesn't claim to be.
def save(path: Path, text: str) -> None:
    path.write_text(text)


# A str.replace with two arguments, not Path.replace.
def write_atomic_name(name: str) -> str:
    return name.replace("-", "_")


# An int setting, not a flag.
def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


# A flag with a default: cortex's env_flag takes none, so this isn't a drop-in copy.
def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes", "on"}


# Copying a record under a write_* name moves no file: dataclasses.replace / copy.replace, and a `replace(**changes)`
# method.
def write_atomic_config(cfg):
    return dataclasses.replace(cfg)


def atomic_save_state(state):
    return copy.replace(state)


def write_settings_atomic(settings, **changes):
    return settings.replace(**changes)
