import json
from pathlib import Path


# A containment check on the resolved path confines it.
def guarded(root: Path, text: str) -> list[str]:
    out = []
    for rel in json.loads(text)["files"]:
        path = (root / rel).resolve()
        if not path.is_relative_to(root.resolve()):
            continue
        out.append(path.read_text())
    return out


def relative(root: Path, text: str) -> str:
    path = root / json.loads(text)["file"]
    path.resolve().relative_to(root.resolve())
    return path.read_text()


def short_circuit(root: Path, text: str) -> bool:
    candidate = root / json.loads(text)["dir"]
    if not candidate.resolve().is_relative_to(root.resolve()) or not candidate.is_dir():
        return False
    return True


ALLOWED = ("a.json", "b.json")


def allow_listed(root: Path, text: str) -> str:
    name = json.loads(text)["name"]
    if name not in ALLOWED:
        raise ValueError(name)
    return (root / name).read_text()
