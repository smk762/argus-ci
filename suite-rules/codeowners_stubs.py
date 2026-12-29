"""agent-instruction-owners: agent stubs need an owner in ``.github/CODEOWNERS``.

``AGENTS.md`` and ``.cursor/rules/agent-coding-packs.mdc`` can redirect an agent. When either
file is at the repo root, ``.github/CODEOWNERS`` must give it at least one owner. A repo with
neither file has nothing to check.

The last matching pattern wins, as on GitHub. A pattern with no owner tokens leaves the file
unowned, unless it sits in a section that names default owners. A ``#`` comment, including one
at the end of a line, is not an owner. A token counts as an owner when it is ``@user``,
``@org/team``, or an email address. ``!`` is not negation: CODEOWNERS does not use it to take
an owner away.

Silence the reported line with ``# nosemgrep: agent-instruction-owners <reason>`` (or ``noqa``):
the stub's first line when nothing matches it, or the pattern's line when that pattern names
no owner.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from silence import silenced

# (file at the repo root, path the pattern is matched against). The same string today.
STUBS = (
    ("AGENTS.md", "AGENTS.md"),
    (".cursor/rules/agent-coding-packs.mdc", ".cursor/rules/agent-coding-packs.mdc"),
)
CODEOWNERS = ".github/CODEOWNERS"

_OWNER = re.compile(r"^@[A-Za-z0-9][A-Za-z0-9-]{0,38}(?:/[A-Za-z0-9][A-Za-z0-9._-]*)?$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SECTION = re.compile(r"^\^?\[(?P<name>[^\]]+)\](?:\[\d+\])?(?P<rest>.*)$")


def _strip_inline_comment(line: str) -> str:
    """Drop a ``#`` comment. A hash after an unescaped space starts it; ``\\#`` and ``\\ #`` do not."""
    out: list[str] = []
    escaped = False
    prev_unescaped_space = False
    for i, ch in enumerate(line):
        if escaped:
            out.append(ch)
            escaped = False
            prev_unescaped_space = False
            continue
        if ch == "\\":
            escaped = True
            prev_unescaped_space = False
            out.append(ch)
            continue
        if ch == "#" and (i == 0 or prev_unescaped_space):
            break
        prev_unescaped_space = ch.isspace()
        out.append(ch)
    end = len(out)
    while end > 0 and out[end - 1].isspace():
        bs = 0
        j = end - 2
        while j >= 0 and out[j] == "\\":
            bs += 1
            j -= 1
        if bs % 2 == 1:
            break
        end -= 1
    return "".join(out[:end]).lstrip()


def _tokens(line: str) -> list[str]:
    """Whitespace-separated tokens. ``\\ `` is a space inside a token, not a break."""
    masked = _strip_inline_comment(line).replace("\\ ", "\0")
    return [token.replace("\0", " ") for token in masked.split()]


def _is_owner(token: str) -> bool:
    return _OWNER.match(token) is not None or _EMAIL.match(token) is not None


def pattern_regex(pattern: str) -> re.Pattern[str]:
    """A CODEOWNERS pattern, matched with ``search`` against a repo-relative path.

    A pattern that contains a slash anchors at the repo root, except a trailing slash, which
    still means "this directory". A pattern with no slash matches that name in any directory.
    ``*`` does not cross ``/``. ``**`` between slashes does. A trailing ``/*`` does not match
    another directory level. A trailing ``/`` matches the directory and everything under it.
    In ``[...]``, ``-`` between two characters is a range, a leading ``!`` or ``^`` negates, and
    ``*`` and ``?`` are plain characters. A class never matches ``/``.
    """
    if not pattern:
        raise ValueError("empty CODEOWNERS pattern")
    slash = pattern.find("/")
    anchored = slash > -1 and slash != len(pattern) - 1
    regex = r"\A" if anchored else r"(?:\A|/)"
    directory = pattern.endswith("/")
    one_level = pattern.endswith("/*")
    body = pattern.strip("/")
    in_class = False
    class_start = 0  # index of the class's first member: a `]` there is a plain character
    escaped = False
    chars = enumerate(body)
    for i, ch in chars:
        if escaped:
            regex += re.escape(ch)
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if in_class:
            if ch == "]" and i > class_start:
                in_class = False
                regex += "]"
            else:
                regex += ch if ch == "-" else re.escape(ch)
            continue
        if ch == "*":
            doubled = i + 1 < len(body) and body[i + 1] == "*"
            leading = i == 0 or body[i - 1] == "/"
            at_end = i + 2 == len(body)
            slash_after = i + 2 < len(body) and body[i + 2] == "/"
            if doubled and leading and (at_end or slash_after):
                regex += "(?:.*/)?" if slash_after else ".*"
                next(chars, None)  # the second star
                next(chars, None)  # the slash after **, when there is one
                continue
            regex += "[^/]*"
        elif ch == "?":
            regex += "[^/]"
        elif ch == "[":
            in_class = True
            negated = body[i + 1 : i + 2] in ("!", "^")
            if negated:
                next(chars, None)
            class_start = i + 2 if negated else i + 1
            regex += "(?!/)[^" if negated else "(?!/)["
        else:
            regex += re.escape(ch)
    if escaped or in_class:
        raise ValueError(f"CODEOWNERS pattern cannot be read: {pattern}")
    if directory and not body.endswith("/**"):
        regex += "/"
    elif one_level:
        regex += r"\Z"
    else:
        regex += r"(?:\Z|/)"
    try:
        return re.compile(regex)
    except re.error as exc:  # a range that runs backwards, `[z-a]`
        raise ValueError(f"CODEOWNERS pattern cannot be read: {pattern}") from exc


class _Rule:
    def __init__(self, pattern: str, owners: tuple[str, ...], line: int) -> None:
        self.pattern = pattern
        self.regex = pattern_regex(pattern)
        self.owners = owners
        self.line = line

    def matches(self, path: str) -> bool:
        return self.regex.search(path) is not None


def parse_codeowners(text: str) -> list[_Rule]:
    """Patterns in file order. The last one that matches a path is the one GitHub uses."""
    rules: list[_Rule] = []
    defaults: tuple[str, ...] = ()
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        section = _SECTION.match(stripped)
        if section is not None:
            rest = section.group("rest") or ""
            defaults = tuple(token for token in _tokens(rest) if _is_owner(token))
            continue
        tokens = _tokens(stripped)
        if not tokens:
            continue
        pattern, tail = tokens[0], tokens[1:]
        # A line that names something inherits nothing: `somebody` is not an owner, and it
        # does not fall back to the section default. A line with no tokens after the pattern does.
        owners = tuple(token for token in tail if _is_owner(token)) if tail else defaults
        rules.append(_Rule(pattern, owners, number))
    return rules


def _read(path: Path) -> tuple[str, list[str]] | None:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None
    return text, text.splitlines()


def _selected(rel: str, paths: list[str]) -> bool:
    if not paths or all(p.strip() in ("", ".") for p in paths):
        return True
    rel = PurePosixPath(rel).as_posix()
    for raw in paths:
        wanted = raw.strip().replace("\\", "/").removeprefix("./")
        if wanted in ("", "."):
            return True
        if rel == wanted or rel.startswith(wanted.rstrip("/") + "/"):
            return True
    return False


def _present(root: Path) -> list[tuple[str, str]]:
    return [(rel, match) for rel, match in STUBS if (root / rel).is_file()]


def scan(root: Path, paths: list[str], exclude: tuple[str, ...], rule_id: str) -> list[tuple[str, int, str]]:
    """Hits as ``(relative path, line, detail)`` for unprotected agent instruction stubs.

    ``exclude`` does not apply: only the two repo-root stubs are checked, not a copy under
    ``tests/`` or ``fixtures/``.
    """
    del exclude
    present = _present(root)
    if not present:
        return []
    resolved_root = root.resolve()
    owners_path = root / CODEOWNERS
    parsed: list[_Rule] | None = None
    owner_lines: list[str] = []
    unreadable = False
    owners_exists = False
    if owners_path.is_symlink() or owners_path.exists():
        resolved_owners = owners_path.resolve()
        if not resolved_owners.is_relative_to(resolved_root):
            unreadable = True
        elif resolved_owners.is_file():
            owners_exists = True
            got = _read(resolved_owners)
            if got is None:
                unreadable = True
            else:
                try:
                    parsed = parse_codeowners(got[0])
                    owner_lines = got[1]
                except ValueError:
                    unreadable = True
        else:
            parsed = []
    else:
        parsed = []
    hits: list[tuple[str, int, str]] = []
    reported_patterns: set[int] = set()  # CODEOWNERS lines already reported: several stubs can share one
    for rel, match in present:
        target = (resolved_root / rel).resolve()
        if target.is_relative_to(resolved_root):
            stub = _read(target)
        else:
            stub = None
        stub_lines = stub[1] if stub else []
        if unreadable:
            detail = f"cannot read {CODEOWNERS}, so /{match} has no owner"
            if _selected(rel, paths):
                if not silenced(stub_lines, rule_id, 1):
                    hits.append((rel, 1, detail))
            elif _selected(CODEOWNERS, paths) and not silenced(owner_lines, rule_id, 1):
                hits.append((CODEOWNERS, 1, detail))
            continue
        assert parsed is not None
        winner = next((rule for rule in reversed(parsed) if rule.matches(match)), None)
        if winner is not None and winner.owners:
            continue
        if winner is None:
            if owners_exists:
                detail = f"no pattern in {CODEOWNERS} matches /{match} with an owner"
            else:
                detail = f"{CODEOWNERS} does not exist, so /{match} has no owner"
            if _selected(rel, paths):
                if not silenced(stub_lines, rule_id, 1):
                    hits.append((rel, 1, detail))
            elif _selected(CODEOWNERS, paths) and not silenced(owner_lines, rule_id, 1):
                hits.append((CODEOWNERS, 1, detail))
            continue
        # The last match names no owner. Report that pattern when this scan can see it.
        detail = f"{winner.pattern!r} matches /{match} but names no owner (@user, @org/team, or an email)"
        if _selected(CODEOWNERS, paths):
            # Silencing the pattern line settles it. Don't also report the stub.
            if winner.line not in reported_patterns and not silenced(owner_lines, rule_id, winner.line):
                reported_patterns.add(winner.line)
                hits.append((CODEOWNERS, winner.line, detail))
        elif _selected(rel, paths) and not silenced(stub_lines, rule_id, 1):
            hits.append((rel, 1, detail))
    return hits
