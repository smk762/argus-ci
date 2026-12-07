#!/usr/bin/env python3
"""Fail when a Dependabot update entry has no ``cooldown:`` block.

A release that was published minutes ago can be broken or compromised. The fixes in
argus-mint#112, argus-handbook#62, argus-safelight#116, argus-survey#97 and argus-darkroom#105
each added a ``cooldown:`` block to every ``updates:`` entry so Dependabot waits before
proposing it. This check fails an entry that still has none. ``cooldown`` has to be a mapping
on the entry itself (a sibling of ``schedule``); a comment, a scalar, or a key nested under
``schedule`` does not count. A repo with no ``.github/dependabot.yml`` has nothing to check.

Usage: check_dependabot.py [ROOT | FILE]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_ECOSYSTEM = re.compile(r"package-ecosystem:\s*(\S+)")
_COOLDOWN = re.compile(r"cooldown\s*:(.*)$")
_ITEM = re.compile(r"-\s+(\S.*?):(.*)$")


def _code(line: str) -> str:
    """The line with a trailing comment removed. A ``#`` inside quotes stays."""
    out: list[str] = []
    quote: str | None = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _entries(text: str) -> list[tuple[int, list[tuple[int, int, str]]]]:
    """Each ``updates:`` item as (start line, [(line, indent, text), ...]). Lines are 1-based."""
    lines = text.splitlines()
    start: int | None = None
    base = 0
    for i, raw in enumerate(lines):
        code = _code(raw.expandtabs(2))
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip(" "))
        if code.strip() == "updates:" or code.strip().startswith("updates:"):
            start, base = i, indent
            break
    if start is None:
        return []
    body: list[tuple[int, int | None, str]] = []
    for i in range(start + 1, len(lines)):
        code = _code(lines[i].expandtabs(2))
        if not code.strip():
            body.append((i + 1, None, ""))
            continue
        indent = len(code) - len(code.lstrip(" "))
        if indent <= base:
            break
        body.append((i + 1, indent, code.strip()))
    item_indent = min((ind for _, ind, text in body if ind is not None and text.startswith("- ")), default=None)
    if item_indent is None:
        return []
    entries: list[tuple[int, list[tuple[int, int, str]]]] = []
    current: tuple[int, list[tuple[int, int, str]]] | None = None
    for lineno, indent, text in body:
        if indent is None:
            continue
        if indent == item_indent and text.startswith("- "):
            if current is not None:
                entries.append(current)
            current = (lineno, [])
        if current is not None:
            current[1].append((lineno, indent, text))
    if current is not None:
        entries.append(current)
    return entries


def _has_cooldown(entry: list[tuple[int, int, str]]) -> bool:
    """True when the entry has a ``cooldown:`` mapping at its own key indent."""
    first_indent, first = entry[0][1], entry[0][2]
    match = _ITEM.match(first)
    if match is None:
        return False
    key_col = first_indent + first.index(match.group(1))
    for index, (_lineno, indent, text) in enumerate(entry):
        found = _COOLDOWN.match(text) if indent == key_col else None
        if found is None:
            continue
        value = found.group(1).strip()
        if value.startswith("{"):
            return True
        if value:
            return False  # a scalar (`cooldown: 7`) is not the block Dependabot reads
        return any(later > key_col for _, later, later_text in entry[index + 1 :] if later_text)
    return False


def _ecosystem(entry: list[tuple[int, int, str]]) -> str:
    for _lineno, _indent, text in entry:
        match = _ECOSYSTEM.search(text)
        if match:
            return match.group(1)
    return "(no package-ecosystem)"


def problems(text: str, path: str = ".github/dependabot.yml") -> list[str]:
    """One message per update entry that has no ``cooldown:`` block."""
    out = []
    for lineno, entry in _entries(text):
        if not _has_cooldown(entry):
            out.append(f"{path}:{lineno}: update entry `{_ecosystem(entry)}` has no `cooldown:` block")
    return out


def main(argv: list[str]) -> int:
    target = Path(argv[1] if len(argv) > 1 else ".")
    if target.is_file():
        found = problems(target.read_text(encoding="utf-8"), target.as_posix())
    else:
        path = target / ".github" / "dependabot.yml"
        if not path.is_file():
            print(f"no {path.as_posix()}")
            return 0
        found = problems(path.read_text(encoding="utf-8"), path.as_posix())
    for message in found:
        print(f"::error::{message}")
    print(f"{len(found)} dependabot update(s) without a cooldown block")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
