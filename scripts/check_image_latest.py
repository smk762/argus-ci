#!/usr/bin/env python3
"""Fail when a tag-triggered workflow can move a Docker image's ``latest`` tag on a pre-release.

``docker/metadata-action`` publishes ``type=raw,value=latest`` on every run unless ``enable`` is
false. The old guard ``enable=${{ !contains(github.ref_name, '-') }}`` (and the same check on
``needs.release-tag.outputs.tag``) stops ``v0.2.0-rc1`` but lets a PEP 440 pre-release such as
``v0.2.0rc1`` through. Some workflows have no ``enable`` at all, so any ``v*`` push moves
``latest``.

The accepted form is the one argus-pkg-template#38 (and argus-echo#114, argus-herald#83) landed:

    type=raw,value=latest,enable=${{ needs.release-tag.outputs.final == 'true' }}

``release-tag`` sets ``final`` with ``grep -Eqx 'v[0-9]+\\.[0-9]+\\.[0-9]+'``, so only a final
``vX.Y.Z`` is true. A cortex dispatch sets ``final=true`` because it already picked a final tag.
``needs.release-tag.outputs.latest == 'true'`` passes too: argus-darkroom, argus-mask and argus-proof set it only for
the newest final tag, so a patch to an older release doesn't move ``latest`` back. The check goes by the output's
name in both forms and does not read how the job computes it.

This check flags three cases on a ``type=raw,value=latest`` line:

* no ``enable`` (or ``enable`` constantly true) on a workflow whose ``on:`` block pushes tags;
* a dash-only guard (``!contains(..., '-')`` or ``contains(..., '-') == false``), on any workflow;
* any other ``enable``, on a tag-triggered workflow. The message says the check is not sure, and
  names the template expression. ``enable=false`` never moves the tag, so it passes. A workflow
  that does not run on tags is left alone unless it uses the dash-only guard.

A per-tag ``suffix`` (``latest-score``, ``latest-train``) is still judged: a pre-release would
move that floating tag too. ``flavor: latest=auto`` is metadata-action's own latest, not this
line, and is not checked.

The fixtures are real ``dev`` workflows: argus-retina and argus-puppet (the dash guard),
argus-darkroom (no guard), and the fixed files from argus-pkg-template, argus-echo and
argus-herald. The script stays strict (exit 1, ``::error::``). ``suite-check.yml`` rewrites that
to a warning until the fleet catches up.

Usage: check_image_latest.py [ROOT | FILE ...]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

# The expression argus-pkg-template's release workflow enables, whitespace aside, or the stricter `latest`.
_ACCEPTED = re.compile(r"^\$\{\{\s*needs\.release-tag\.outputs\.(?:final|latest)\s*==\s*'true'\s*\}\}$")
_ON_KEY = re.compile(r"""^(['"]?)on\1\s*:(.*)$""")
_INLINE_TAGS_KEY = re.compile(r"""[{,]\s*(['"]?)tags\1\s*:""")
_TAGS_KEY = re.compile(r"^tags\s*:")
_TYPE_RAW = re.compile(r"\btype\s*=\s*raw\b", re.IGNORECASE)
_FIX = (
    "Use the argus-pkg-template#38 form: "
    "`type=raw,value=latest,enable=${{ needs.release-tag.outputs.final == 'true' }}`, "
    "where the release-tag job sets final with `grep -Eqx 'v[0-9]+\\.[0-9]+\\.[0-9]+'` "
    "(true only for a final vX.Y.Z)."
)


_KEY_LINE = re.compile(r"""^(['"]?)([A-Za-z0-9_-]+)\1\s*:(.*)$""")
_BLOCK_SCALAR = re.compile(r"""[|>](?:[+-]?[1-9]?|[1-9][+-]?)\s*(?:#.*)?$""")


def _opens_scalar(s: str, i: int, in_flow: bool = True) -> bool:
    """Whether a quote or flow bracket at s[i] starts a YAML value (not a mid-word apostrophe)."""
    while True:
        before = s[:i].rstrip()
        if not before:
            return True
        if before.rpartition("\n")[2] == "---" and i > len(before):  # `--- "x"`: the value of a document
            return True
        if before[-1] in "[{":
            i = len(before) - 1
            continue
        if before[-1] == "-" and i > len(before):
            prefix = before[:-1].rstrip()
            if not prefix or (prefix.endswith("---") and (len(prefix) == 3 or prefix[-4].isspace())):
                return True
            if prefix[-1] == "-" and len(before) - 1 > len(prefix):
                i = len(before) - 1
                continue
            if prefix[-1] in ":,[{":
                if prefix[-1] == "," and not in_flow:
                    return False
                i = len(before) - 1
                continue
            return False
        if before[-1] == ":":
            # Without a space, `:` still ends a key inside a flow collection when the key is quoted or a bracket
            # follows (`{"a":"b"}`, `{a:[b]}`). `{a:'b'}` is one plain scalar.
            return i > len(before) or (in_flow and (s[i] in "[{" or before[:-1].endswith(('"', "'"))))
        return before[-1] == "," and in_flow


def _strip_comment(line: str) -> str:
    """Drop a trailing YAML comment. A ``#`` inside quotes stays; apostrophes in plain scalars do not open one."""
    out: list[str] = []
    quote: str | None = None
    depth = 0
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
    return "".join(out).rstrip()


_INLINE_PUSH_KEY = re.compile(r"""(['"]?)push\1\s*:\s*(?=\{)""")


def _flow_end(text: str, start: int) -> int:
    """The index just past the flow collection that opens at ``text[start]``, or ``len(text)`` when it stays open.

    Every unquoted bracket counts, with or without a space before it (``branches:[dev]``, ``&a {...}``): inside a flow
    collection a plain scalar can't hold one.
    """
    depth = 0
    quote: str | None = None
    i = start
    while i < len(text):
        ch = text[i]
        if quote == '"' and ch == "\\":
            i += 2
            continue
        if quote == "'" and ch == "'" and text[i + 1 : i + 2] == "'":
            i += 2
            continue
        if quote:
            if ch == quote:
                quote = None
        elif ch == "#" and (i == start or text[i - 1].isspace()):
            nl = text.find("\n", i)
            if nl == -1:
                return len(text)
            i = nl + 1
            continue
        elif ch in "\"'" and _opens_scalar(text, i, True):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def _quoted_end(text: str, start: int) -> int:
    """The index just past the quoted scalar that opens at ``text[start]``."""
    quote = text[start]
    i = start + 1
    while i < len(text):
        if quote == '"' and text[i] == "\\":
            i += 2
            continue
        if text[i] == quote:
            if quote == "'" and text[i + 1 : i + 2] == "'":
                i += 2
                continue
            return i + 1
        i += 1
    return len(text)


def _inline_push_has_tags(rest: str) -> bool:
    """True if an inline ``on:`` flow mapping defines ``tags:`` directly under its own ``push:``.

    Only a ``push`` key of the ``on:`` mapping itself counts: not one nested under another event
    (``workflow_dispatch: {inputs: {push: {...}}}``) and not the text of a quoted string.
    """
    i = 1  # past the mapping's own `{`
    at_key = True
    while i < len(rest):
        ch = rest[i]
        if at_key and not ch.isspace():
            at_key = False
            m = _INLINE_PUSH_KEY.match(rest, i)
            if m is not None:
                end = _flow_end(rest, m.end())
                if _INLINE_TAGS_KEY.search(rest[m.end() : end]):
                    return True
                i = end
                continue
        if ch in "[{":
            i = _flow_end(rest, i)
            continue
        if ch in "\"'" and _opens_scalar(rest, i, True):
            i = _quoted_end(rest, i)
            continue
        if ch == "}":
            return False
        at_key = at_key or ch == ","
        i += 1
    return False


def tag_triggered(text: str) -> bool:
    """True when the workflow's ``on:`` block pushes tags (``tags:`` directly under ``on.push``)."""
    in_on = False
    event_indent: int | None = None
    current_event: str | None = None
    push_child_indent: int | None = None
    block_indent: int | None = None
    for raw in text.splitlines():
        expanded = raw.expandtabs(2)
        if block_indent is not None:
            if not expanded.strip():
                continue
            raw_indent = len(expanded) - len(expanded.lstrip(" "))
            if raw_indent > block_indent:
                continue
            block_indent = None
        code = _strip_comment(expanded)
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip(" "))
        stripped = code.strip()
        if not in_on:
            match = _ON_KEY.match(stripped) if indent == 0 else None
            if match is None:
                if _BLOCK_SCALAR.search(stripped):
                    block_indent = indent
                continue
            in_on = True
            rest = match.group(2).strip()
            if rest.startswith("{") and _inline_push_has_tags(rest):
                return True
            if rest and _BLOCK_SCALAR.search(rest):
                block_indent = indent
            continue
        if indent <= 0:
            break
        if _BLOCK_SCALAR.search(stripped):
            block_indent = indent
        if event_indent is None or indent <= event_indent:
            event_indent = indent
            km = _KEY_LINE.match(stripped)
            current_event = km.group(2) if km else None
            push_child_indent = None
            if current_event == "push" and km and _INLINE_TAGS_KEY.search(km.group(3)):
                return True
            continue
        if current_event == "push":
            if push_child_indent is None:
                push_child_indent = indent
            if indent == push_child_indent and _TAGS_KEY.match(stripped):
                return True
    return False


def _fields(spec: str) -> dict[str, str]:
    """Comma-separated ``key=value`` fields. A comma inside ``${{ }}`` stays in the value."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in spec:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf).strip())
    attrs: dict[str, str] = {}
    for part in parts:
        if not part or "=" not in part:
            continue
        key, value = part.split("=", 1)
        attrs[key.strip().lower()] = value.strip()
    return attrs


def _raw_latest(line: str) -> dict[str, str] | None:
    """The attributes of a ``type=raw,value=latest`` tag spec, or None."""
    code = _strip_comment(line)
    match = _TYPE_RAW.search(code)
    if match is None:
        return None
    spec = code[match.start():]
    quote = code[match.start() - 1:match.start()]
    if quote in ("'", '"') and len(spec) > 1 and spec.endswith(quote):
        # A YAML-quoted scalar (`tags: "type=raw,..."`): its closing quote is not part of the last field.
        spec = spec[:-1].replace("''", "'") if quote == "'" else spec[:-1]
    attrs = _fields(spec)
    if attrs.get("type", "").lower() != "raw" or attrs.get("value") != "latest":
        return None
    return attrs


def _inner(enable: str) -> str:
    # One interpolation only: `${{ a }} && ${{ b }}` is not the expression `a }} && ${{ b`.
    match = re.fullmatch(r"\$\{\{((?:(?!\}\}).)*)\}\}", enable.strip(), re.DOTALL)
    return match.group(1).strip() if match else enable.strip()


def _accepted(enable: str) -> bool:
    return _ACCEPTED.fullmatch(enable.strip()) is not None


def _constant(enable: str) -> bool | None:
    body = _inner(enable).strip("\"'")
    if body.lower() == "true":
        return True
    if body.lower() == "false":
        return False
    return None


def _dash_only(enable: str) -> bool:
    """True when the only predicate is "the tag contains a ``-``"."""
    body = _inner(enable)
    if "&&" in body or "||" in body:
        return False
    compact = re.sub(r"\s+", "", body)
    contains = r"""contains\([^(),]+,['"]-['"]\)"""
    # A bare `contains(...)` enables latest only when the tag HAS a dash: that is the
    # opposite of the old guard, so it stays "not sure" rather than this match.
    patterns = (
        rf"^!{contains}$",
        rf"^{contains}(?:==false|!=true)$",
        rf"^(?:false==|true!=){contains}$",
        rf"^!\({contains}\)$",
    )
    return any(re.fullmatch(pattern, compact) for pattern in patterns)


def _tag_name(attrs: dict[str, str]) -> str:
    return "latest" + attrs.get("suffix", "")


def _judge(enable: str | None, on_tags: bool) -> str | None:
    """``open`` or ``unsure`` when the line can move the tag, ``dash`` for a dash-only guard on any
    workflow (the known hole wherever it is written), else None."""
    if enable is None or enable == "":
        return "open" if on_tags else None
    if _accepted(enable):
        return None
    if _dash_only(enable):
        return "dash"
    constant = _constant(enable)
    if constant is True:
        return "open" if on_tags else None
    if constant is False:
        return None
    return "unsure" if on_tags else None


def _message(kind: str, name: str, enable: str | None) -> str:
    if kind == "dash":
        why = (
            f"`{name}` is gated only by a dash check (`!contains(..., '-')`), which blocks "
            f"v0.2.0-rc1 but lets a PEP 440 pre-release such as v0.2.0rc1 through."
        )
    elif kind == "unsure":
        why = (
            f"`{name}` enable `{enable}` is not the accepted final-release check, and this "
            f"check is not sure it keeps a pre-release off `{name}`."
        )
    elif enable:
        why = (
            f"`{name}` is enabled unconditionally (`{enable}`) on a tag-triggered workflow, "
            f"so a pre-release tag (v0.2.0-rc1 or PEP 440 v0.2.0rc1) would move it."
        )
    else:
        why = (
            f"`{name}` has no enable condition on a tag-triggered workflow, so a pre-release "
            f"tag (v0.2.0-rc1 or PEP 440 v0.2.0rc1) would move it."
        )
    return f"{why} {_FIX}"


def problems(text: str, path: str = ".github/workflows/release.yml") -> list[str]:
    """One message per ``latest`` tag a pre-release can move."""
    on_tags = tag_triggered(text)
    found: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        attrs = _raw_latest(line)
        if attrs is None:
            continue
        enable = attrs.get("enable")
        kind = _judge(enable, on_tags)
        if kind is None:
            continue
        found.append(f"{path}:{lineno}: {_message(kind, _tag_name(attrs), enable)}")
    return found


def workflow_files(root: Path) -> list[Path]:
    workflows = root / ".github" / "workflows"
    if not workflows.is_dir():
        return []
    files: list[Path] = []
    for pattern in ("*.yml", "*.yaml"):
        files.extend(workflows.glob(pattern))
    return sorted(files)


def main(argv: list[str]) -> int:
    targets = [Path(a) for a in argv[1:]] or [Path(".")]
    found: list[str] = []
    for target in targets:
        if target.is_file():
            found += problems(target.read_text(encoding="utf-8"), target.as_posix())
        elif target.is_dir():
            for path in workflow_files(target):
                rel = path.relative_to(target).as_posix()
                found += problems(path.read_text(encoding="utf-8"), rel)
        else:
            print(f"::error::{target} does not exist")
            return 2
    for message in found:
        print(f"::error::{message}")
    print(f"{len(found)} image latest tag(s) a pre-release can move")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
