import json
from pathlib import Path

from argus_cortex.fs import safe_join


# safe_join() checks the path it is given against the root, not the root itself.
def by_root(root: Path, text: str) -> str:
    folder = json.loads(text)["folder"]
    safe_join(folder, "index.json")
    return (root / folder / "index.json").read_text()
