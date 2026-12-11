#!/usr/bin/env python3
"""Fail a Dockerfile whose final stage runs as root.

An external ``FROM`` starts as root: the base image's own USER is not in this file, so it cannot
be credited, except the official library images in ``_NONROOT_OFFICIAL``. ``postgres`` runs as
``postgres``; argus-realms ``db/Dockerfile`` is ``FROM postgres:16-bookworm`` with no USER of its
own. A same-named image on any other registry does not get that credit. ``FROM`` a stage built
earlier in the same file keeps the user that stage ended with (argus-forge's final stage is
``FROM runtime-base``, and runtime-base already did ``USER forge``).
The final stage fails when its user is unset, ``root`` or ``0``. A group after the colon does not
change that: ``1000:1000`` passes, ``0:0`` and ``root:root`` fail.

A shell ``from`` inside a continued ``RUN`` is not a stage. ``*.jinja`` is a template, not an
image (argus-pkg-template). Files under tests/, fixtures/ and other vendored trees are skipped
on a tree walk; a path given on the command line is always checked.

The before files are argus-assay#87 and argus-cull#157 (a final ``FROM node:22-alpine`` with no
USER). Both PRs added ``USER node``. argus-atlas#108, argus-safelight#109 and ai-code-auditor#419
are the same repair (``USER 1000:1000`` or ``USER node`` on the final stage).

Usage: check_dockerfile_user.py [ROOT | FILE ...]
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".argus-ci",
             "tests", "test", "fixtures", "testdata"}
_ROOT_USERS = {"root"}  # and any numeric form of uid 0 (runs_as_root)
# Official Docker Hub library images whose own Dockerfile sets a non-root USER. Keyed by the
# image name with the tag, digest, docker.io host and library/ prefix removed.
_NONROOT_OFFICIAL = {"postgres": "postgres"}


def _official_user(image: str) -> str | None:
    """The user an official library image already runs as, or None when this file must say USER."""
    ref = image.split("@", 1)[0]
    if ref.rfind(":") > ref.rfind("/"):  # a tag; a colon before the last `/` is a registry port (host:5000/app)
        ref = ref[: ref.rfind(":")]
    parts = ref.split("/")
    if parts and parts[0] == "docker.io":
        parts = parts[1:]
    if parts and parts[0] == "library":
        parts = parts[1:]
    if len(parts) != 1:
        return None
    return _NONROOT_OFFICIAL.get(parts[0])


def _code(line: str) -> str:
    """Drop a Dockerfile comment. A ``#`` inside quotes stays."""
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


def _logical(text: str) -> list[tuple[int, str]]:
    """Instructions with ``\\`` continuations joined, each with its first line number."""
    out: list[tuple[int, str]] = []
    buf, start = "", 0
    for n, raw in enumerate(text.splitlines(), 1):
        if not buf:
            start = n
        code = _code(raw)
        if buf and not code.strip():
            continue  # Docker drops comment and blank lines inside a continuation; the instruction goes on
        if code.endswith("\\"):
            buf += code[:-1] + " "
            continue
        out.append((start, (buf + code).strip()))
        buf = ""
    if buf:
        out.append((start, buf.strip()))
    return out


def final_user(text: str) -> tuple[str | None, int]:
    """The user the last stage runs as, and the line that set it (or the last FROM)."""
    stages: dict[str, str | None] = {}
    user: str | None = None
    current: str | None = None
    line_no = 1
    for n, line in _logical(text):
        parts = line.split()
        if not parts:
            continue
        op = parts[0].upper()
        if op == "FROM":
            if current:
                stages[current] = user
            rest = [w for w in parts[1:] if not w.startswith("--")]
            if not rest:
                user, current, line_no = None, None, n
                continue
            image, name = rest[0], None
            if len(rest) >= 3 and rest[1].upper() == "AS":
                name = rest[2].lower()  # stage names are case-insensitive: `AS Builder` is `FROM builder`
            user = stages[image.lower()] if image.lower() in stages else _official_user(image)
            current, line_no = name, n
        elif op == "USER" and len(parts) >= 2:
            user, line_no = parts[1], n
    return user, line_no


def runs_as_root(user: str | None) -> bool:
    if user is None:
        return True
    name = user.split(":", 1)[0].strip()
    if re.fullmatch(r"[+-]?[0-9]+", name):
        # Docker (Go's strconv.Atoi) parses a numeric USER as an integer: `00`, `+0` and `-0` are uid 0.
        # ASCII digits only, as Atoi: a Unicode digit is a user name to Docker.
        return int(name) == 0
    return name in _ROOT_USERS


def problems_text(text: str, path: str) -> list[str]:
    user, line = final_user(text)
    if not runs_as_root(user):
        return []
    if user is None:
        return [f"{path}:{line}: final stage runs as root (no USER after its FROM)"]
    return [f"{path}:{line}: final stage runs as root (USER {user})"]


def is_dockerfile(path: Path) -> bool:
    name = path.name
    if name.endswith(".jinja"):
        return False
    return name == "Dockerfile" or name.startswith("Dockerfile.") or name.endswith(".Dockerfile")


def problems_tree(root: Path) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if is_dockerfile(path):
                found += problems_text(path.read_text(encoding="utf-8", errors="replace"), path.as_posix())
    return found


def main(argv: list[str]) -> int:
    targets = [Path(a) for a in argv[1:]] or [Path(".")]
    found: list[str] = []
    for target in targets:
        if target.is_file():
            found += problems_text(target.read_text(encoding="utf-8", errors="replace"), target.as_posix())
        elif target.is_dir():
            found += problems_tree(target)
        else:
            print(f"::error::{target} does not exist")
            return 2
    for message in found:
        print(f"::error::{message}")
    print(f"{len(found)} Dockerfile(s) whose final stage runs as root")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
