import os
from pathlib import Path


# Local copies of argus_cortex.fs.safe_join: each resolves a path, checks it is under a root, and hands it back.
def resolve_under_root(root: Path, candidate: str) -> Path:
    full = (root.resolve() / candidate).resolve()
    if full != root.resolve() and root.resolve() not in full.parents:
        raise ValueError(candidate)
    return full


def _resolve_within(root: Path, rel: str) -> Path:
    try:
        candidate = (root / rel).resolve()
    except OSError as exc:
        raise ValueError(rel) from exc
    if not candidate.is_relative_to(root.resolve()):
        raise ValueError(rel)
    return candidate


def _inside(root: Path, path: str) -> Path | None:
    full = root / path
    try:
        full.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return full


def _confined(root: Path, path: str):
    f = (root / path).resolve()
    return f if root.resolve() in f.parents else None


def contained(root: str, rel: str) -> str:
    target = os.path.realpath(os.path.join(root, rel))
    if os.path.commonpath([root, target]) != root:
        raise ValueError(rel)
    return target


async def _within(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    if not p.is_relative_to(root):
        raise ValueError(rel)
    return p
