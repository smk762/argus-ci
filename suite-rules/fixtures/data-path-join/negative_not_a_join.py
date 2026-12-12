import json
import os
import subprocess
from pathlib import Path

import yaml


# A root read from config, joined with a literal: the data chooses the root, not a name under it.
def configured(text: str) -> str:
    cfg = yaml.safe_load(text)
    return (Path(cfg["root"]) / "INDEX.json").read_text()


# A whole path from config, used as it is, is not a join under a root.
def whole_path(text: str) -> str:
    cfg = json.loads(text)
    with open(cfg["model_path"]) as fh:
        return fh.read()


# A number from data, joined.
def numbered(root: Path, text: str) -> str:
    n = int(json.loads(text)["page"])
    return (root / f"{n}.md").read_text()


# A path read from data and only named, never opened.
def named_only(root: Path, text: str) -> set[Path]:
    return {Path(root / row["rel"]).resolve() for row in json.loads(text)["rows"]}


# A helper's result: whatever it checks, its value is its own.
def through_helper(root: Path, text: str) -> str:
    rel = json.loads(text)["path"]
    return locate(root, rel).read_text()


def locate(root: Path, rel: str) -> Path:
    return root


# Process output used as data but not as a path.
def head(tree: str) -> str:
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tree, text=True).strip()
    return os.path.join(tree, "HEAD") + sha
