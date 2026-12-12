import json
from pathlib import Path


# A lexical check lets an absolute path through: root / "/etc/x" is "/etc/x".
def lexical(root: Path, text: str) -> str:
    rel = json.loads(text)["path"]
    if ".." in rel:
        raise ValueError(rel)
    return (root / rel).read_text()


# is_relative_to on the unresolved path passes root / "../x".
def unresolved(root: Path, text: str) -> None:
    for rel in json.loads(text)["files"]:
        path = root / rel
        if not path.is_relative_to(root):
            continue
        path.write_text("")


# The check is on another value.
def other_value(root: Path, text: str) -> str:
    data = json.loads(text)
    checked = (root / data["a"]).resolve()
    if not checked.is_relative_to(root.resolve()):
        raise ValueError("outside")
    return (root / data["b"]).read_text()
