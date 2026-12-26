"""dockerfile-user-copy: flag a test that reimplements the Dockerfile USER / useradd parser.

Suite repos kept local copies of this parser (final stage, CRLF, comments, ``useradd``'s last
operand) and each copy missed a case the others had fixed. The shared check is
``scripts/check_dockerfile_user.py``, run by the suite-check ``dockerfile-user`` job. A test file
that walks Dockerfile instructions for ``USER`` or decides whether ``useradd`` / ``adduser`` created
the account is a copy of that parser.

Scanned files are tests: ``tests/`` and ``test/`` (any ``.py`` / ``.ts`` / ``.js``), ``test_*.py``,
``*_test.py`` and ``*.test.ts`` (and the same suffix for tsx, js, mjs, cjs). Production code is
not scanned. The catalogue's usual ``tests`` exclude does not apply here: the copies live in tests.

Dockerfile text inside a string is not a parser, and neither is a comment. Silence one function
with ``# nosemgrep: dockerfile-user-copy <reason>`` on its ``def`` line (``//`` in JS/TS), or on
the line that matches. The reason is required.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path, PurePosixPath

_SOURCE = {".py", ".ts", ".tsx", ".js", ".mjs", ".mts", ".cjs"}
_TEST_SUFFIX = (".test.ts", ".test.tsx", ".test.js", ".test.mjs", ".test.mts", ".test.cjs")
# Vendor and VCS directories. ``tests`` / ``fixtures`` are not here: this rule exists to read them.
_SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", ".argus-ci", "build", "dist", ".github"}
# The catalogue exclude lists ``tests`` so the other rules skip them. This rule does not.
_KEEP = {"tests", "test", "fixtures", "testdata"}

# ``USER`` is matched in that case. A lowercase ``"user"`` is a compose key
# (``services[name].get("user")``) and is not this parser.
_SIGNALS = (
    ("user-keyword", re.compile(r"""(?:===|==|!==|!=)\s*['\"]USER['\"]""")),
    ("user-startswith", re.compile(r"""\.startswith\(\s*['\"]USER\b""")),
    ("user-regex", re.compile(r"""(?i)USER\\+s""")),
    ("useradd-in", re.compile(
        r"""(?i)['\"][^'\"\n]*\b(?:useradd|adduser)\b[^'\"\n]*['\"]\s+in\b""")),
    ("useradd-contains", re.compile(
        r"""(?i)\bin\s+['\"][^'\"\n]*\b(?:useradd|adduser)\b""")),
    ("useradd-regex", re.compile(r"""(?i)\\b(?:useradd|adduser)\\b""")),
    ("useradd-call", re.compile(
        r"""(?i)(?:assertRegex|re\.(?:compile|search|match|findall|fullmatch|sub))\([^)\n]{0,400}\b(?:useradd|adduser)\b""")),
)


def _is_test(rel: str) -> bool:
    path = PurePosixPath(rel)
    name = path.name
    if name.startswith("test_") and name.endswith(".py"):
        return True
    if name.endswith("_test.py"):
        return True
    if name.endswith(_TEST_SUFFIX):
        return True
    if name.endswith((".py", ".ts", ".tsx", ".js", ".mjs", ".cjs")) and any(
            part in {"tests", "test"} for part in path.parts[:-1]):
        return True
    return False


def _skip_dir(name: str, exclude: tuple[str, ...]) -> bool:
    if name in _SKIP:
        return True
    return name in exclude and name not in _KEEP


def _fixture_string(content: str) -> bool:
    """A string of Dockerfile text (a real newline or an escaped one, and a FROM instruction)."""
    if "FROM" not in content.upper():
        return False
    return "\n" in content or "\\n" in content


def _mask(src: str, suffix: str) -> str:
    """Blank comments and Dockerfile string literals, keeping every other character and every newline."""
    chars = list(src)
    n = len(chars)
    i = 0
    py = suffix == ".py"
    while i < n:
        ch = chars[i]
        if py and ch == "#":
            while i < n and chars[i] not in ("\n", "\r"):
                chars[i] = " "
                i += 1
            continue
        if not py and ch == "/" and i + 1 < n and chars[i + 1] == "/":
            while i < n and chars[i] not in ("\n", "\r"):
                chars[i] = " "
                i += 1
            continue
        if not py and ch == "/" and i + 1 < n and chars[i + 1] == "*":
            chars[i] = chars[i + 1] = " "
            i += 2
            while i < n and not (chars[i] == "*" and i + 1 < n and chars[i + 1] == "/"):
                if chars[i] not in ("\n", "\r"):
                    chars[i] = " "
                i += 1
            if i < n:
                chars[i] = " "
            if i + 1 < n:
                chars[i + 1] = " "
                i += 2
            continue
        quotes = "\"'" if py else "\"'`"
        if ch in quotes or (py and ch in "rRbBfFuU" and _quote_at(chars, i)):
            i = _blank_string(chars, i, py)
            continue
        i += 1
    return "".join(chars)


def _quote_at(chars: list[str], i: int) -> bool:
    """True when a string-prefix letter at *i* is immediately followed by a quote."""
    j = i
    while j < len(chars) and chars[j] in "rRbBfFuU":
        j += 1
    return j < len(chars) and chars[j] in "\"'"


def _blank_string(chars: list[str], i: int, py: bool) -> int:
    """Blank a fixture string's contents. Returns the index just after the string."""
    start = i
    if py:
        while i < len(chars) and chars[i] in "rRbBfFuU":
            i += 1
    if i >= len(chars) or chars[i] not in "\"'`":
        return start + 1
    quote = chars[i]
    triple = i + 2 < len(chars) and chars[i + 1] == quote and chars[i + 2] == quote
    content_at = i + (3 if triple else 1)
    i = content_at
    while i < len(chars):
        if chars[i] == "\\" and i + 1 < len(chars):
            i += 2
            continue
        if triple and chars[i] == quote and i + 2 < len(chars) and chars[i + 1] == quote and chars[i + 2] == quote:
            content = "".join(chars[content_at:i])
            if _fixture_string(content):
                for k in range(content_at, i):
                    if chars[k] not in ("\n", "\r"):
                        chars[k] = " "
            return i + 3
        if not triple and chars[i] == quote:
            content = "".join(chars[content_at:i])
            if _fixture_string(content):
                for k in range(content_at, i):
                    if chars[k] not in ("\n", "\r"):
                        chars[k] = " "
            return i + 1
        if not triple and quote != "`" and chars[i] == "\n":
            # A single-line string ends at the newline even when the quote never closed, so one
            # unmatched quote cannot swallow the rest of the file. A JS template literal spans lines.
            return i + 1
        i += 1
    return i


def _signal(line: str) -> str:
    for name, pattern in _SIGNALS:
        if pattern.search(line):
            return name
    return ""


def _marked(line: str, rule_id: str) -> bool:
    return re.search(rf"nosemgrep:\s*{re.escape(rule_id)}\s+\S", line) is not None


def _silenced(lines: list[str], line: int, def_line: int, rule_id: str) -> bool:
    for n in (line, line - 1, def_line, def_line - 1):
        if 1 <= n <= len(lines) and _marked(lines[n - 1], rule_id):
            return True
    return False


def _def_line(lines: list[str], start: int, end: int) -> int:
    last = min(end, start + 6)
    for n in range(start, last + 1):
        if 1 <= n <= len(lines) and re.match(r"\s*(?:async\s+)?def\b", lines[n - 1]):
            return n
    return start


_LINE_BREAK = re.compile(r"\r\n|\r|\n")


def _split_lines(text: str) -> list[str]:
    """Split on the line endings Python's AST uses (``\\r\\n``, ``\\r``, ``\\n``), never ``\\f``/``\\v``."""
    if not text:
        return []
    lines = _LINE_BREAK.split(text)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _spans(text: str, suffix: str) -> list[tuple[int, int, int]]:
    """``(first line, last line, def line)`` to search. A syntax error scans the whole file."""
    lines = _split_lines(text)
    total = len(lines) or 1
    if suffix != ".py":
        return [(1, total, 1)]
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [(1, total, 1)]
    spans: list[tuple[int, int, int]] = []
    covered: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        start = node.lineno
        end = node.end_lineno or start
        spans.append((start, end, _def_line(lines, start, end)))
        covered.update(range(start, end + 1))
    for n in range(1, total + 1):
        if n not in covered:
            spans.append((n, n, n))
    return spans


def _line_hits(text: str, suffix: str, rule_id: str) -> list[tuple[int, str]]:
    masked = _split_lines(_mask(text, suffix))
    lines = _split_lines(text)
    found: list[tuple[int, str]] = []
    seen: set[int] = set()
    for start, end, def_line in _spans(text, suffix):
        for n in range(start, end + 1):
            if n in seen or n < 1 or n > len(masked):
                continue
            signal = _signal(masked[n - 1])
            if not signal:
                continue
            seen.add(n)
            if _silenced(lines, n, def_line, rule_id):
                continue
            found.append((n, signal))
    return found


def _files(root: Path, paths: list[str], exclude: tuple[str, ...]) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    root_res = root.resolve()

    def inside(path: Path) -> bool:
        """Whether *path* is in the repo once `..` and symlinks are followed: `relative_to` alone is lexical."""
        try:
            return path.resolve().is_relative_to(root_res)
        except OSError:
            return False

    def add_file(path: Path) -> None:
        if not path.is_file() or path.suffix not in _SOURCE or not inside(path):
            return
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            return
        if rel not in seen:
            seen.add(rel)
            found.append(path)

    starts = [p for p in (root / p for p in paths) if inside(p)] if paths else [root]
    explicit = [p for p in starts if p.is_file() or (not p.exists() and p.suffix in _SOURCE)]
    dirs = [p for p in starts if p.is_dir()]
    if not paths:
        dirs = [root]
        explicit = []
    for path in explicit:
        # Fixture mode hands this rule its own positive/negative files, test-named or not.
        add_file(path)
    for start in dirs:
        for dirpath, dirnames, filenames in os.walk(start):
            dirnames[:] = [d for d in dirnames if not _skip_dir(d, exclude)]
            for name in filenames:
                path = Path(dirpath) / name
                try:
                    rel = path.relative_to(root).as_posix()
                except ValueError:
                    continue
                if _is_test(rel):
                    add_file(path)
    return found


def scan(root: Path, paths: list[str], exclude: tuple[str, ...], rule_id: str) -> list[tuple[str, int, str]]:
    """Hits as ``(relative path, line, signal)``."""
    hits: list[tuple[str, int, str]] = []
    for path in _files(root, paths, exclude):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line, signal in _line_hits(text, path.suffix, rule_id):
            hits.append((rel, line, signal))
    return hits
