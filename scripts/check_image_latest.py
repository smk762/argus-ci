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

# The expression argus-pkg-template's release workflow enables, whitespace aside.
_ACCEPTED = re.compile(r"^\$\{\{\s*needs\.release-tag\.outputs\.final\s*==\s*'true'\s*\}\}$")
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


def _strip_comment(line: str) -> str:
    """Drop a trailing YAML comment. A ``#`` inside quotes stays."""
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


def tag_triggered(text: str) -> bool:
    """True when the workflow's ``on:`` block pushes tags (``tags:`` under ``on``)."""
    in_on = False
    for raw in text.splitlines():
        code = _strip_comment(raw.expandtabs(2))
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip(" "))
        stripped = code.strip()
        if not in_on:
            match = _ON_KEY.match(stripped) if indent == 0 else None
            if match is None:
                continue
            in_on = True
            if _INLINE_TAGS_KEY.search(match.group(2)):
                return True
            continue
        if indent <= 0:
            break
        if _TAGS_KEY.match(stripped):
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
    match = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", enable.strip(), re.DOTALL)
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
    """``open``, ``dash`` or ``unsure`` when the line can move the tag, else None."""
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
