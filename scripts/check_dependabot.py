#!/usr/bin/env python3
"""Fail when a Dependabot update entry has no ``cooldown:`` block.

A release that was published minutes ago can be broken or compromised. The fixes in
argus-mint#112, argus-handbook#62, argus-safelight#116, argus-survey#97 and argus-darkroom#105
each added a ``cooldown:`` block to every ``updates:`` entry so Dependabot waits before
proposing it. This check fails an entry that still has none. ``cooldown`` has to be a mapping
on the entry itself (a sibling of ``schedule``); a comment, a scalar, or a key nested under
``schedule`` does not count. An ``updates:`` list in flow style (``[{...}]``) fails too: the check reads
block style only, and must not pass entries it did not read. A repo with no ``.github/dependabot.yml`` (or ``.yaml``) has nothing to check;
a path that does not exist is an error.

Usage: check_dependabot.py [ROOT | FILE]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_ECOSYSTEM = re.compile(r"package-ecosystem:\s*(\S+)")
_COOLDOWN = re.compile(r"cooldown\s*:(.*)$")


def _opens_scalar(line: str, i: int, in_flow: bool = False) -> bool:
    """True when a quote (or a ``[`` / ``{``) at ``line[i]`` starts a node: first on the line, or after ``: `` or ``- ``,
    and inside a flow collection also after ``[``, ``{`` or ``,``. A space or a tab separates.

    A quote anywhere else (``prefix: don't bump``, or ``prefix: chore,'deps`` outside a flow collection) is part of a
    plain scalar and opens nothing.
    """
    before = line[:i]
    prev = before.rstrip(" \t")
    if not prev:
        return True
    if prev == "---" and len(prev) != len(before):  # `--- "x"`: the value of a document
        return True
    if in_flow and prev[-1] in "[{,:":
        return True
    if len(prev) == len(before):
        return False  # `a:'b'` and `x-'y'`: no space after the indicator, so the quote is plain text
    return prev[-1] == ":" or re.fullmatch(r"(?:[ \t]*|.*:[ \t]+|[ \t]*---[ \t]+)(?:-[ \t]+)*-", prev) is not None


def _code(line: str) -> str:
    """The line with a trailing comment removed. A ``#`` inside a quoted scalar stays.

    In double quotes a backslash escapes the next character; in single quotes ``''`` is a literal quote.
    """
    return _scan(line, 0)[0]


def _scan(line: str, depth: int) -> tuple[str, int]:
    """``_code`` for a line that starts ``depth`` flow collections deep, and the depth it ends at.

    Only inside a flow collection (a ``[`` or ``{`` where a node starts) do ``[``, ``{`` and ``,`` open a quote.
    """
    code, depth, _ = _scan_state(line, depth)
    return code, depth


def _scan_state(line: str, depth: int, quote: str | None = None) -> tuple[str, int, str | None]:
    """Like ``_scan``, also carrying an open single/double quote across lines."""
    out: list[str] = []
    i = 0
    while i < len(line):
        ch = line[i]
        if quote == '"' and ch == "\\":
            out.append(line[i : i + 2])
            i += 2
            continue
        if quote == "'" and ch == "'" and line[i + 1 : i + 2] == "'":
            out.append("''")
            i += 2
            continue
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'" and _opens_scalar(line, i, depth > 0):
            quote = ch
        elif ch in "[{" and _opens_scalar(line, i, depth > 0):
            depth += 1
        elif ch in "]}" and depth:
            depth -= 1
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            break
        out.append(ch)
        i += 1
    return "".join(out).rstrip(), depth, quote


_FLOW_UPDATES = re.compile(r"""^(['"]?)updates\1\s*:\s*(?:[&!]\S*\s+)*(\[.*)$""")


def _flow_updates(text: str) -> int | None:
    """The 1-based line of a top-level ``updates: [...]`` in flow style that holds an entry, or None.

    ``_entries`` reads block style only, so its empty answer for such a list means "not read", not "no entries".
    """
    lines = text.splitlines()
    depth, quote = 0, None
    for i, raw in enumerate(lines):
        nested = depth > 0 or quote is not None
        code, depth, quote = _scan_state(raw.expandtabs(2), depth, quote)
        found = None if nested else _FLOW_UPDATES.match(code)
        if found is None:
            continue
        held = found.group(2)[1:]
        for more in lines[i + 1 :]:
            if depth == 0 and quote is None:
                break
            code, depth, quote = _scan_state(more.expandtabs(2), depth, quote)
            held += code
        return None if held.strip().startswith("]") else i + 1
    return None


def _is_item(text: str) -> bool:
    """A sequence item: ``- value`` or a bare ``-`` whose mapping starts on the next line."""
    return text == "-" or text.startswith("- ")


def _entries(text: str) -> list[tuple[int, list[tuple[int, int, str]]]]:
    """Each ``updates:`` item as (start line, [(line, indent, text), ...]). Lines are 1-based."""
    lines = text.splitlines()
    start: int | None = None
    base = 0
    depth = 0  # a flow collection can go on over several lines
    quote: str | None = None
    for i, raw in enumerate(lines):
        prev_quote, prev_depth = quote, depth
        code, depth, quote = _scan_state(raw.expandtabs(2), depth, quote)
        if prev_quote is not None or prev_depth > 0 or not code.strip():
            continue
        indent = len(code) - len(code.lstrip(" "))
        if indent == 0 and (code.strip() == "updates:" or code.strip().startswith("updates:")):
            start, base = i, indent
            break
    if start is None:
        return []
    body: list[tuple[int, int | None, str]] = []
    for i in range(start + 1, len(lines)):
        prev_quote, prev_depth = quote, depth
        code, depth, quote = _scan_state(lines[i].expandtabs(2), depth, quote)
        if prev_quote is not None or prev_depth > 0:
            body.append((i + 1, None, ""))
            continue
        if not code.strip():
            body.append((i + 1, None, ""))
            continue
        indent = len(code) - len(code.lstrip(" "))
        # YAML lets the items sit at the key's own indent (`updates:` then `- package-ecosystem: pip`).
        if indent < base or (indent == base and not _is_item(code.strip())):
            break
        body.append((i + 1, indent, code.strip()))
    item_indent = min((ind for _, ind, text in body if ind is not None and _is_item(text)), default=None)
    if item_indent is None:
        return []
    entries: list[tuple[int, list[tuple[int, int, str]]]] = []
    current: tuple[int, list[tuple[int, int, str]]] | None = None
    for lineno, indent, text in body:
        if indent is None:
            continue
        if indent == item_indent and _is_item(text):
            if current is not None:
                entries.append(current)
            current = (lineno, [])
        if current is not None:
            current[1].append((lineno, indent, text))
    if current is not None:
        entries.append(current)
    return entries


def _keys(entry: list[tuple[int, int, str]]) -> list[tuple[int, str]]:
    """The entry's lines as (indent, text), with the item's ``-`` turned into indent so its first key lines up."""
    _lineno, indent, text = entry[0]
    rest = text[1:]
    first = rest.lstrip(" ")
    lines = [(indent + 1 + len(rest) - len(first), first)] if first else []  # a bare `-` has no key on its line
    return lines + [(ind, txt) for _lineno, ind, txt in entry[1:] if txt]


_COOLDOWN_FLOW_KEY = re.compile(
    r"""(?:^|[{,\s])(['"]?)(?:default-days|semver-(?:major|minor|patch)-days)\1\s*:\s*[^\s,}]"""
)


def _has_cooldown(entry: list[tuple[int, int, str]]) -> bool:
    """True when the entry has a ``cooldown:`` mapping at its own key indent."""
    lines = _keys(entry)
    if not lines:
        return False
    key_col = lines[0][0]
    for index, (indent, text) in enumerate(lines):
        found = _COOLDOWN.match(text) if indent == key_col else None
        if found is None:
            continue
        value = found.group(1).strip()
        if value.startswith("{"):
            return _COOLDOWN_FLOW_KEY.search(value) is not None
        if value:
            return False  # a scalar (`cooldown: 7`) is not the block Dependabot reads
        # An empty `cooldown:` is a mapping only when the next line is indented under it; `cooldown:` then a
        # sibling key (`schedule:`) is null, whatever is nested under that sibling.
        return index + 1 < len(lines) and lines[index + 1][0] > key_col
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
    flow = _flow_updates(text)
    if flow is not None:
        out.append(f"{path}:{flow}: `updates:` is a flow list (`[...]`), which this check cannot read; "
                   "write each entry in block style (`- package-ecosystem: ...`)")
    for lineno, entry in _entries(text):
        if not _has_cooldown(entry):
            out.append(f"{path}:{lineno}: update entry `{_ecosystem(entry)}` has no `cooldown:` block")
    return out


def main(argv: list[str]) -> int:
    target = Path(argv[1] if len(argv) > 1 else ".")
    if target.is_file():
        path = target
    elif target.is_dir():
        # Dependabot reads either extension; a repo with both has an ambiguous config.
        configs = [p for p in (target / ".github" / f"dependabot.{ext}" for ext in ("yml", "yaml")) if p.is_file()]
        if len(configs) > 1:
            print(f"::error::{configs[0].as_posix()} and {configs[1].as_posix()} both exist; keep one")
            return 1
        if not configs:
            print(f"no {(target / '.github' / 'dependabot.yml').as_posix()} or .yaml")
            return 0
        path = configs[0]
    else:
        print(f"::error::{target} does not exist")
        return 2
    found = problems(path.read_text(encoding="utf-8"), path.as_posix())
    for message in found:
        print(f"::error::{message}")
    print(f"{len(found)} dependabot update(s) without a cooldown block")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
