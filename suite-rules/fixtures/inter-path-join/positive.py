"""Positive fixture for inter-path-join (ai-code-auditor#791): every case must be flagged."""
from pathlib import Path


def read_pack(packs_dir: Path, pack_id: str) -> str:
    p = packs_dir / f"{pack_id}.yaml"
    return p.read_text(encoding="utf-8")


def _rel(root: Path, file_path: str) -> str:
    p = Path(file_path)
    if not p.is_absolute():
        return file_path
    return str(p.relative_to(root))


def read_symbol(root: Path, file_path: str) -> str:
    rel = _rel(root, file_path)
    path = root / rel
    return path.read_text(encoding="utf-8")


def _read_helper(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def read_decision_unit(root: Path, unit: dict) -> str:
    return _read_helper(root / str(unit["path"]))


def labels_path(directory: Path, name: str) -> Path:
    return directory / f"labels_{name}.jsonl"


def write_trace(output_dir: Path, session: str, payload: str) -> None:
    path = output_dir / "traces" / f"{session}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")


def collect_py(tree: Path, changed: list[str]) -> list[str]:
    return sorted({f for f in changed if f.endswith(".py") and (tree / f).is_file()})
