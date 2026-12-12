import re
from pathlib import Path

IMPORT = re.compile(r"^@(\S+)\s*$", re.MULTILINE)


# A reference in a file's text is joined under the repo and probed.
def imported(repo: Path) -> list[Path]:
    found = []
    for ref in IMPORT.findall((repo / "CLAUDE.md").read_text()):
        target = repo / ref
        if target.is_file():
            found.append(target)
    return found
