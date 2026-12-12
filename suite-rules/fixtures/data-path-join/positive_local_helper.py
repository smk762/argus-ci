import json
from pathlib import Path

from mylib.paths import safe_join


def safe_name(value: str) -> str:
    return value


# A local function named like cortex's is not cortex's: it clears nothing.
def by_local_name(root: Path, text: str) -> str:
    record = json.loads(text)
    name = record["id"]
    safe_name(name)
    return (root / name).read_text()


# Neither is another package's safe_join.
def by_other_package(root: Path, text: str) -> str:
    rel = json.loads(text)["path"]
    safe_join(root, rel)
    return (root / rel).read_text()
