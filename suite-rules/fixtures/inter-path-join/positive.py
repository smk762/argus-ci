"""Positive fixture for inter-path-join (ai-code-auditor#791): every case must be flagged."""
import re
import tempfile
from contextlib import suppress
from pathlib import Path

from argus_cortex.fs import safe_name

_RUN_ID = re.compile(r"^[a-z0-9-]+$")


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


# ── a check on only one path (argus-ci#142) ──


def checked_only_when_strict(root: Path, name: str, strict: bool) -> str:
    if strict:
        name = safe_name(name)
    return (root / name).read_text(encoding="utf-8")


def checked_in_a_try_that_goes_on(root: Path, name: str) -> str:
    try:
        safe_name(name)
    except ValueError:
        pass
    return (root / name).read_text(encoding="utf-8")


def keeps_what_fails_the_check(root: Path, files: list[str]) -> list[str]:
    return [(root / name).read_text(encoding="utf-8") for name in files if not _RUN_ID.fullmatch(name)]


def refuses_only_a_leading_dot_and_a_root(root: Path, name: str) -> str:
    if Path(name).is_absolute() or name.startswith("."):
        raise ValueError("bad name")
    return (root / name).read_text(encoding="utf-8")


def refuses_only_the_windows_separator(root: Path, name: str) -> str:
    if "\\" in name or name.startswith("."):
        raise ValueError("bad name")
    return (root / name).read_text(encoding="utf-8")


def contained_check_suppressed(root: Path, rel: str) -> str:
    path = (root / rel).resolve()
    with suppress(ValueError):
        path.relative_to(root)
    return path.read_text(encoding="utf-8")


def contained_check_only_in_an_else(root: Path, rel: str, trusted: bool) -> str:
    path = (root / rel).resolve()
    if trusted:
        print("trusted")
    else:
        path.relative_to(root)
    return path.read_text(encoding="utf-8")


def contained_check_in_a_loop_that_may_not_run(root: Path, rel: str, bases: list[Path]) -> str:
    path = (root / rel).resolve()
    for _ in bases:
        path.relative_to(root)
    return path.read_text(encoding="utf-8")


def handler_uses_the_refused_path(root: Path, rel: str) -> str:
    path = (root / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return path.read_text(encoding="utf-8")
    return ""


def reassigned_after_its_check(root: Path, rel: str, name: str) -> str:
    path = (root / rel).resolve()
    path.relative_to(root)
    try:
        path = (root / name).resolve()
        path.relative_to(root)
    except ValueError:
        pass
    return path.read_text(encoding="utf-8")


# ── join and call forms (argus-ci#143) ──


def inside_a_match(root: Path, name: str, kind: str) -> str:
    match kind:
        case "text":
            return (root / name).read_text(encoding="utf-8")
        case _:
            return ""


def passed_by_keyword(root: Path, name: str) -> str:
    return _read_helper(path=root / name)


def through_enumerate(root: Path, uploads: dict) -> list[str]:
    return [f"{i}: {(root / item).read_text(encoding='utf-8')}" for i, item in enumerate(uploads["file"])]


def built_in_an_fstring(root: Path, name: str) -> str:
    with open(f"{root}/packs/{name}.yaml", encoding="utf-8") as fh:
        return fh.read()


def then_with_suffix(root: Path, name: str) -> str:
    return (root / name).with_suffix(".json").read_text(encoding="utf-8")


def _write_beside(path: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir="/var/lib/app")
    tmp = Path(tmp_name)
    with open(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    tmp.replace(path)


def replaced_onto_by_a_helper(root: Path, name: str, text: str) -> None:
    _write_beside(root / name, text)


def string_replace_before_open(root: Path, name: str) -> str:
    path = str(root / name)
    path = path.replace("\\", "/")
    with open(path, encoding="utf-8") as fh:
        return fh.read()
