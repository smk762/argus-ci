import tarfile
from pathlib import Path, PurePosixPath

from argus_cortex import fs
from argus_cortex.fs import safe_join


# A predicate: its caller decides whether inside means allowed or refused, and cortex's is_within answers False for
# a path it can't resolve, so a "must be outside" check can't use it.
def _inside(path: Path, root: Path) -> bool:
    p, r = path.resolve(), root.resolve()
    return p == r or p.is_relative_to(r)


# Lexical: a path in a git tree, with no disk root to resolve against.
def confine(path: str) -> str:
    parts = [x for x in PurePosixPath(path).parts if x not in ("", ".")]
    if path.startswith("/") or ".." in parts:
        raise ValueError(path)
    return "/".join(parts)


def normalize_rel(path: str) -> str:
    return str(PurePosixPath(path))


# A storage key, not a path on disk.
def _confine(rel_path: str) -> str | None:
    parts = rel_path.split("/")
    return None if any(p in ("", ".", "..") for p in parts) else rel_path


# A wrapper that calls cortex keeps one implementation.
def _resolve_within(root: Path, requested: str) -> Path:
    target = safe_join(root, requested, allow_absolute=True)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError(requested)
    return target


def resolve_under_root(root: Path, candidate: str) -> Path:
    full = fs.safe_join(root, candidate)
    return full.resolve()


# Archive extraction: stricter than anything cortex has.
def _contained(tar: tarfile.TarFile, dest: Path) -> list[str]:
    tar.extractall(dest, filter="data")
    return [str(p) for p in dest.rglob("*") if not p.resolve().is_relative_to(dest.resolve())]


# A helper of another kind with a path-like name.
def inside(at: float, start: float, end: float) -> bool:
    return start <= at < end


def contained_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.resolve().is_relative_to(root.resolve())]
