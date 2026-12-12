import re


def _creates(line: str, name: str) -> bool:
    created = re.compile(r"\buseradd\b.*(?:--uid[ =]|-u\s+)1000\b.*\s" + name + r"\s*$")
    return created.search(line) is not None
