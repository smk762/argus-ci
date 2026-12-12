import json
from pathlib import Path


# A page path listed in an index file is joined under the wiki directory and read.
def page_text(base: Path, slug: str) -> str:
    index = json.loads((base / "INDEX.json").read_text(encoding="utf-8"))
    for entry in index.get("pages", []):
        if entry.get("slug") == slug:
            return (base / entry["file"]).read_text(encoding="utf-8")
    return ""
