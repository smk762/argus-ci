"""Negative fixture for inter-path-join (ai-code-auditor#791): none of these may be flagged."""
import os
import re
from pathlib import Path
from uuid import UUID

from argus_cortex.fs import is_within, safe_join, safe_name

_RUN_ID = re.compile(r"^[a-z0-9-]+$")
PINNED_FILES = {"a.json": "abc", "b.json": "def"}
ALLOWED = frozenset({"alpha", "beta"})


def read_pack_safe(packs_dir: Path, pack_id: str) -> str:
    p = packs_dir / f"{safe_name(pack_id)}.yaml"
    return p.read_text(encoding="utf-8")


def read_joined_safe(root: Path, file_path: str) -> str:
    path = safe_join(root, file_path)
    return path.read_text(encoding="utf-8")


def guarded_by_regex(root: Path, run_id: str) -> Path:
    if not _RUN_ID.fullmatch(run_id):
        raise ValueError("bad run_id")
    return root / f"{run_id}.json"


def guarded_by_allowlist(root: Path, name: str) -> str:
    if name not in ALLOWED:
        raise ValueError("unknown")
    return (root / f"{name}.txt").read_text(encoding="utf-8")


def guarded_by_slash_check(root: Path, name: str) -> str:
    if not name or "/" in name or "\\" in name or ".." in name:
        raise ValueError("bad name")
    return (root / f"{name}.txt").read_text(encoding="utf-8")


def basename_with_dotdot_guard(dest: Path, filename: str) -> bool:
    name = Path(filename).name
    if not name or name.startswith(".") or "/" in name or "\\" in name:
        return False
    return (dest / name).exists()


def literal_and_typed(root: Path, count: int, item_id: UUID) -> bool:
    cfg = root / "config.yaml"
    entry = root / f"item-{count}-{item_id}.json"
    return cfg.is_file() and entry.exists()


def constant_iterable_and_walk(root: Path) -> list[Path]:
    found = [root / name for name in PINNED_FILES if (root / name).is_file()]
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            p = Path(dirpath) / name
            if p.is_file() and is_within(root, p):
                found.append(p)
    return found


def intentional_waiver(root: Path, name: str) -> str:
    path = root / name  # nosemgrep: inter-path-join operator-owned config name
    return path.read_text(encoding="utf-8")


def resolved_then_checked(root: Path, rel: str) -> str:
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise ValueError("outside root")
    return path.read_text(encoding="utf-8")


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
