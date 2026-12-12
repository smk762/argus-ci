import json
from pathlib import Path

import argus_cortex.fs as cfs
from argus_cortex import fs
from argus_cortex.fs import is_within, safe_basename, safe_join, safe_name


# argus_cortex.fs, imported in each of the ways a repo does it.
def joined(root: Path, text: str) -> str:
    entry = json.loads(text)
    return safe_join(root, entry["file"]).read_text()


def by_module(root: Path, text: str) -> str:
    return fs.safe_join(root, json.loads(text)["file"]).read_text()


def by_alias(root: Path, text: str) -> str:
    rel = json.loads(text)["file"]
    cfs.safe_join(root, rel)
    return (root / rel).read_text()


def named(root: Path, text: str) -> str:
    pack_id = json.loads(text)["id"]
    safe_name(pack_id)
    return (root / f"{pack_id}.yaml").read_text()


def upload(root: Path, text: str) -> None:
    name = json.loads(text)["filename"]
    safe_basename(name)
    (root / name).write_bytes(b"")


def filtered(root: Path, text: str) -> list[str]:
    out = []
    for rel in json.loads(text)["files"]:
        path = root / rel
        if not is_within(root, path):
            continue
        out.append(path.read_text())
    return out


def inside(root: Path, text: str) -> None:
    for rel in json.loads(text)["files"]:
        path = root / rel
        if is_within(root, path):
            path.unlink()
