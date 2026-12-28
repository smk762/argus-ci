#!/usr/bin/env python3
"""Fail a Dockerfile whose final stage runs as root, or as a named user it never creates.

An external ``FROM`` starts as root: the base image's own USER is not in this file, so it cannot
be credited, except the official library images in ``_NONROOT_OFFICIAL``. The official ``postgres``
image starts as root and its entrypoint drops to ``postgres``; that drop is the allowlist, not a
claim that the container's first process is unprivileged. argus-realms ``db/Dockerfile`` is
``FROM postgres:16-bookworm`` with no USER of its own. A same-named image on any other registry
does not get that credit. ``FROM`` a stage built
earlier in the same file keeps the user that stage ended with (argus-forge's final stage is
``FROM runtime-base``, and runtime-base already did ``USER forge``).

The final stage fails when its user is unset, ``root`` or ``0``. A group after the colon does not
change that: ``1000:1000`` passes, ``0:0`` and ``root:root`` fail. ``FROM`` and ``USER`` are
case-insensitive, and a ``USER`` in an earlier stage does not cross an external ``FROM``
(argus-atlas#127, argus-echo#155).

A named user (``USER proof``, not a numeric uid) must be created by ``useradd`` or ``adduser`` in
the final stage or a stage it ``FROM``s. The command line is read as getopt_long reads it: the
username is the only operand, and options count on either side of it, so
``useradd --uid 1000 proof --shell /bin/sh`` creates ``proof`` (#132). ``--uid 1000``,
``--uid=1000``, ``-u 1000`` and ``--ui 1000`` (a unique prefix of a long option) all set the uid;
any uid other than 0 counts, and a uid or a username given as ``$VAR`` is expanded as ``USER`` is (#148),
though one with no default counts: the build fails unless something sets it. And
``--system`` with no uid counts (the suite uses 1000, 1001, 8120 and 10001). A comment, a
``LABEL`` and a builder stage that the final stage does not ``FROM`` do not count. Official
library users that already exist in the base image (``node`` on ``node``, ``postgres`` on
``postgres``) need no ``useradd``. A numeric ``USER`` needs none either.

Instructions are joined across ``\\`` continuations on both LF and CRLF (argus-echo#157). Comment
and blank lines are dropped before the instruction is matched, including inside a continuation.

``USER``'s value is read as Docker reads it (#108): quotes are removed (``USER "0"`` is uid 0), and
``$VAR`` / ``${VAR}`` (also ``${VAR:-word}`` and ``${VAR:+word}``) are expanded from the ``ARG`` and
``ENV`` defaults set before it in that stage, an ``ENV`` of a stage it ``FROM``s, and a global
``ARG`` (before the first ``FROM``) that the stage declares again. A variable with no default fails:
a build arg can be anything, so the check cannot say the user is not root.

A shell ``from`` inside a continued ``RUN`` is not a stage. ``*.jinja`` is a template, not an
image (argus-pkg-template). Files under tests/, fixtures/ and other vendored trees are skipped
on a tree walk; a path given on the command line is always checked.

The before files are argus-assay#87 and argus-cull#157 (a final ``FROM node:22-alpine`` with no
USER). Both PRs added ``USER node``. argus-atlas#108, argus-safelight#109 and ai-code-auditor#419
are the same repair (``USER 1000:1000`` or ``USER node`` on the final stage).

Usage: check_dockerfile_user.py [ROOT | FILE ...]
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path, PurePosixPath

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".argus-ci",
             "tests", "test", "fixtures", "testdata"}
_ROOT_USERS = {"root"}  # and any numeric form of uid 0 (runs_as_root)
# Official Docker Hub library images whose own Dockerfile sets a non-root USER. Keyed by the
# image name with the tag, digest, docker.io host and library/ prefix removed. Only ``postgres``
# is credited when the file itself has no USER: ``node``'s image does run as ``node``, but every
# consumer that ships on it says ``USER node`` (argus-assay#87). A file that omits it still fails.
_NONROOT_OFFICIAL = {"postgres": "postgres"}
# Users that already exist in that official image, so an explicit USER of that name needs no
# useradd in this file. ``FROM node`` / ``USER node`` is the assay and cull repair.
_IMAGE_USERS = {"node": frozenset({"node"}), "postgres": frozenset({"postgres"})}
# Options that take a value. Anything else starting with ``-`` is a flag and does not consume the
# username. ``-h`` is help on useradd and the home directory on adduser.
_TAKES_ARG = {
    "useradd": {
        "-b", "--base-dir", "-c", "--comment", "-d", "--home", "--home-dir", "-e", "--expiredate",
        "-f", "--inactive", "-g", "--gid", "-G", "--groups", "-k", "--skel", "-K", "--key",
        "-p", "--password", "-R", "--root", "-P", "--prefix", "-s", "--shell", "-u", "--uid",
        "-Z", "--selinux-user", "--selinux-range",
    },
    "adduser": {
        "-h", "--home", "-g", "--gecos", "-s", "--shell", "-G", "--ingroup", "-u", "--uid",
        "-k", "--skel", "--conf", "--gid", "--firstuid", "--lastuid", "--firstgid", "--lastgid", "--comment",
    },
}
# Long options that take no value, needed only to tell whether a shortened option is unique
# (``useradd --u`` could be ``--uid`` or ``--user-group``, and useradd refuses it).
_LONG_FLAGS = {
    "useradd": {
        "--add-subids-for-system", "--badname", "--btrfs-subvolume-home", "--create-home", "--defaults",
        "--help", "--no-create-home", "--no-log-init", "--no-user-group", "--non-unique", "--system",
        "--user-group",
    },
    "adduser": {
        "--add-extra-groups", "--allow-all-names", "--allow-bad-names", "--debug", "--disabled-login",
        "--disabled-password", "--empty-password", "--encrypt-home", "--group", "--help",
        "--no-create-home", "--quiet", "--system", "--verbose", "--version",
    },
}
_UID_OPT = {"useradd": {"-u", "--uid"}, "adduser": {"-u", "--uid"}}


class _Stage:
    def __init__(self, name: str | None, image: str, user: str | None, line: int, parent: int | None):
        self.name = name
        self.image = image
        self.user = user
        self.line = line
        self.parent = parent
        self.runs: list[tuple[str, dict[str, str | None]]] = []  # each RUN, with the ARG and ENV it sees
        self.env: dict[str, str | None] = {}  # ENV: inherited by a stage that FROMs this one
        self.vars: dict[str, str | None] = {}  # ARG and ENV in scope; None is a variable with no value
        self.unresolved: str | None = None  # the USER variable that has no value (#108)


_VAR = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-+?])([^}]*))?\}|([A-Za-z_][A-Za-z0-9_]*))")
_OTHER_VAR = re.compile(r"\$(\{[^}]*\})")  # any other `${...}`: `${VAR:=x}`, which Docker refuses, or `${VAR%x}`


def _expand(word: str, scope: dict[str, str | None]) -> tuple[str, str | None]:
    """*word* as Docker reads it: quotes removed, ``$VAR`` / ``${VAR}`` expanded outside single quotes.

    Returns ``(value, unresolved)``, where *unresolved* names a variable that is unset or has no
    value. ``${VAR:-word}`` uses *word* then, and ``${VAR:+word}`` is empty, as in Docker. Without the
    colon, a variable set to an empty value counts as set. ``${VAR:?message}`` needs a value. Any other
    ``${...}`` is unresolved.
    """
    out: list[str] = []
    unresolved: str | None = None
    quote: str | None = None
    i = 0
    while i < len(word):
        ch = word[i]
        if quote == "'":
            if ch == "'":
                quote = None
            else:
                out.append(ch)
            i += 1
            continue
        if ch in "\"'" and (quote is None or quote == ch):
            quote = None if quote else ch
            i += 1
            continue
        if ch == "\\" and i + 1 < len(word):
            out.append(word[i + 1])
            i += 2
            continue
        m = _VAR.match(word, i) if ch == "$" else None
        if m is None:
            other = _OTHER_VAR.match(word, i) if ch == "$" else None
            if other is not None:
                unresolved = unresolved or other.group(1)
                i = other.end()
                continue
            out.append(ch)
            i += 1
            continue
        name = m.group(1) or m.group(4)
        value = scope.get(name)
        modifier, alt = m.group(2) or "", m.group(3) or ""
        present = bool(value) if modifier.startswith(":") else value is not None
        if modifier.endswith("-"):
            if present:
                out.append(value or "")
            else:
                alt_val, alt_missing = _expand(alt, scope)
                out.append(alt_val)
                unresolved = unresolved or alt_missing
        elif modifier.endswith("+"):
            if present:
                alt_val, alt_missing = _expand(alt, scope)
                out.append(alt_val)
                unresolved = unresolved or alt_missing
        elif not present:
            unresolved = unresolved or name
        else:
            out.append(value or "")
        i = m.end()
    return "".join(out), unresolved


def _split_words(rest: str) -> list[str]:
    """Split *rest* on whitespace outside quotes, keeping quotes intact."""
    words: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(rest):
        ch = rest[i]
        if quote == "'":
            buf.append(ch)
            if ch == "'":
                quote = None
            i += 1
            continue
        if ch == "\\" and i + 1 < len(rest):
            buf.append(rest[i : i + 2])
            i += 2
            continue
        if quote == '"':
            buf.append(ch)
            if ch == '"':
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch.isspace():
            if buf:
                words.append("".join(buf))
                buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if buf:
        words.append("".join(buf))
    return words


def _assignments(rest: str, *, legacy: bool = False) -> list[tuple[str, str | None]]:
    """``ARG``/``ENV`` operands as ``(name, raw value or None)``: ``A=1 B="x y"``, ``A``, or ``ENV A 1``."""
    words = _split_words(rest)
    if legacy and words and "=" not in words[0] and len(words) > 1:
        return [(words[0], " ".join(words[1:]))]  # the legacy `ENV NAME value` form
    out: list[tuple[str, str | None]] = []
    for w in words:
        name, eq, value = w.partition("=")
        out.append((name, value if eq else None))
    return out


def _library_name(image: str) -> str | None:
    """The Docker Hub library name (``node``, ``postgres``), or None for any other reference."""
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
    return parts[0]


def _official_user(image: str) -> str | None:
    """The user an official library image already runs as, or None when this file must say USER."""
    return _NONROOT_OFFICIAL.get(_library_name(image) or "")


def _code(line: str) -> str:
    """Drop a Dockerfile comment. A ``#`` inside quotes stays."""
    out: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote == "'":
            out.append(ch)
            if ch == "'":
                quote = None
            i += 1
            continue
        if ch == "\\" and i + 1 < len(line):
            out.append(ch)
            out.append(line[i + 1])
            i += 2
            continue
        if quote == '"':
            out.append(ch)
            if ch == '"':
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            break
        out.append(ch)
        i += 1
    return "".join(out).rstrip()


_HEREDOC_QUOTED = re.compile(r"""\s*(?:'([^'\s]+)'|"([^"\s]+)")""")
_HEREDOC_WORD = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_<])")


_DIRECTIVE = re.compile(r"^\s*#\s*([A-Za-z]+)\s*=\s*(.*)$")


def _escape_char(lines: list[str]) -> str:
    """The Dockerfile escape character from leading parser directives (``\\`` or `` ` ``)."""
    for raw in lines:
        m = _DIRECTIVE.match(raw)
        if m is None:
            break
        if m.group(1).lower() == "escape":
            val = m.group(2).strip()
            return val if val in ("\\", "`") else "\\"
    return "\\"


def _heredoc_openers(inst: str, esc: str = "\\") -> list[tuple[str, bool]]:
    """``(delimiter, strip_tabs)`` for BuildKit heredocs opened by a ``RUN``, ``COPY``, or ``ADD`` instruction."""
    parts = inst.split(None, 1)
    if len(parts) < 2 or parts[0].upper() not in ("RUN", "COPY", "ADD"):
        return []
    body = parts[1]
    out: list[tuple[str, bool]] = []
    quote: str | None = None
    i = 0
    while i < len(body):
        ch = body[i]
        if quote == "'":
            if ch == "'":
                quote = None
            i += 1
            continue
        if ch == esc and i + 1 < len(body):
            i += 2
            continue
        if quote == '"':
            if ch == '"':
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if body.startswith("<<", i):
            prev = body[i - 1] if i > 0 else " "
            if (
                prev != "<"
                and not (prev.isalnum() or prev == "_")
                and (i + 2 >= len(body) or body[i + 2] != "<")
            ):
                j = i + 2
                strip_tabs = False
                if j < len(body) and body[j] == "-":
                    strip_tabs = True
                    j += 1
                qm = _HEREDOC_QUOTED.match(body, j)
                if qm is not None:
                    out.append((qm.group(1) or qm.group(2), strip_tabs))
                    i = qm.end()
                    continue
                wm = _HEREDOC_WORD.match(body, j)
                if wm is not None:
                    out.append((wm.group(1), strip_tabs))
                    i = wm.end()
                    continue
        i += 1
    return out


def _logical(text: str) -> list[tuple[int, str]]:
    """Instructions with escape continuations joined, each with its first line number.

    Docker splits on ``\\n`` and strips a trailing ``\\r``, so a continuation is joined across LF
    and CRLF while a lone ``\\r`` mid-line stays in the instruction. Comment and blank lines inside
    a continuation are dropped and do not end it. BuildKit heredoc bodies are skipped up to their
    matching terminator. A leading ``# escape=` `` parser directive switches the continuation char.
    """
    raw_lines = [r[:-1] if r.endswith("\r") else r for r in text.split("\n")]
    esc = _escape_char(raw_lines)
    out: list[tuple[int, str]] = []
    buf, start = "", 0
    heredocs: list[tuple[str, bool]] = []
    for n, raw in enumerate(raw_lines, 1):
        if heredocs:
            delim, strip_tabs = heredocs[0]
            if (raw.lstrip("\t") if strip_tabs else raw) == delim:
                heredocs.pop(0)
            continue
        if not buf:
            start = n
        code = _code(raw)
        if buf and not code.strip():
            continue  # Docker drops comment and blank lines inside a continuation; the instruction goes on
        if code.endswith(esc):
            buf += code[:-1] + " "
            continue
        inst = (buf + code).strip()
        out.append((start, inst))
        heredocs.extend(_heredoc_openers(inst, esc))
        buf = ""
    if buf:
        out.append((start, buf.strip()))
    return out


def _stages(text: str) -> tuple[list[_Stage], tuple[str, int] | None]:
    """Build stages in order, and a USER that appears before any FROM (there is no image yet)."""
    stages: list[_Stage] = []
    named: dict[str, int] = {}
    current: _Stage | None = None
    loose: tuple[str, int] | None = None
    global_args: dict[str, str | None] = {}
    for n, line in _logical(text):
        parts = line.split()
        if not parts:
            continue
        op = parts[0].upper()
        if op in ("ARG", "ENV") and len(parts) >= 2:
            rest = line.split(None, 1)[1]
            for name, raw in _assignments(rest, legacy=(op == "ENV")):
                if current is None:
                    if op == "ARG":
                        if raw is None:
                            global_args[name] = None
                        else:
                            value, missing = _expand(raw, global_args)
                            global_args[name] = None if missing else value
                    continue
                if raw is None:
                    # A bare ARG in a stage takes the global ARG's default, if there is one.
                    value = global_args.get(name) if op == "ARG" else None
                else:
                    value, missing = _expand(raw, current.vars)
                    if missing:
                        value = None
                if op == "ENV":
                    current.env[name] = value
                    current.vars[name] = value
                elif name not in current.env:
                    current.vars[name] = value
            continue
        if op == "FROM":
            if current is not None:
                if current.name:
                    named[current.name] = len(stages)
                stages.append(current)
            rest = [w for w in parts[1:] if not w.startswith("--")]
            if not rest:
                current = _Stage(None, "", None, n, None)
                continue
            raw_image, name = rest[0], None
            if len(rest) >= 3 and rest[1].upper() == "AS":
                name = rest[2].lower()  # stage names are case-insensitive: `AS Builder` is `FROM builder`
            image, missing = _expand(raw_image, global_args)
            if missing:
                current = _Stage(name, raw_image, None, n, None)
                current.unresolved = missing
                continue
            parent = named.get(image.lower())
            if parent is not None:
                user: str | None = stages[parent].user
            else:
                user = _official_user(image)
            current = _Stage(name, image, user, n, parent)
            if parent is not None:
                current.unresolved = stages[parent].unresolved
                current.env = dict(stages[parent].env)
                current.vars = dict(stages[parent].env)
        elif op == "USER" and len(parts) >= 2:
            if current is None:
                loose = (_expand(parts[1], global_args)[0], n)
                continue
            value, missing = _expand(parts[1], current.vars)
            current.user, current.line, current.unresolved = value, n, missing
            if missing:
                current.user = parts[1]
        elif op == "RUN" and current is not None:
            current.runs.append((line, dict(current.vars)))
    if current is not None:
        if current.name:
            named[current.name] = len(stages)
        stages.append(current)
    return stages, loose


def final_user(text: str) -> tuple[str | None, int]:
    """The user the last stage runs as, and the line that set it (or the last FROM)."""
    stages, loose = _stages(text)
    if stages:
        last = stages[-1]
        return last.user, last.line
    if loose:
        return loose
    return None, 1


def _user_name(user: str) -> str:
    return user.split(":", 1)[0].strip()


def _numeric(name: str) -> bool:
    return re.fullmatch(r"[+-]?[0-9]+", name) is not None


def runs_as_root(user: str | None) -> bool:
    if user is None:
        return True
    name = _user_name(user)
    if _numeric(name):
        # Docker (Go's strconv.Atoi) parses a numeric USER as an integer: `00`, `+0` and `-0` are uid 0.
        # ASCII digits only, as Atoi: a Unicode digit is a user name to Docker.
        return int(name) == 0
    return name in _ROOT_USERS


def _shell_parts(body: str) -> list[str]:
    """Split a shell command on ``&&``, ``||`` and ``;`` outside quotes."""
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(body):
        ch = body[i]
        if quote:
            if ch == "\\" and quote != "'" and i + 1 < len(body):
                buf.append(ch)
                buf.append(body[i + 1])
                i += 2
                continue
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch == "\\" and i + 1 < len(body):
            buf.append(ch)
            buf.append(body[i + 1])
            i += 2
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if body.startswith("&&", i) or body.startswith("||", i):
            parts.append("".join(buf))
            buf = []
            i += 2
            continue
        if ch == ";":
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return [part.strip() for part in parts if part.strip()]


def _strip_run_flags(body: str) -> str:
    """Drop BuildKit ``RUN --mount`` / ``--network`` flags so the shell command is what remains."""
    while True:
        rest = body.lstrip()
        if not rest.startswith("--"):
            return rest
        parts = rest.split(None, 1)
        if len(parts) < 2:
            return ""
        body = parts[1]


def _argv(segment: str) -> list[str] | None:
    segment = segment.strip()
    if not segment:
        return None
    if segment.startswith("["):
        try:
            data = json.loads(segment)
        except json.JSONDecodeError:
            return None
        if isinstance(data, list) and all(isinstance(item, str) for item in data) and data:
            return data
        return None
    try:
        argv = shlex.split(segment, posix=True)
    except ValueError:
        return None
    while argv and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", argv[0]):
        argv = argv[1:]
    return argv or None


def _long_option(cmd: str, name: str) -> str | None:
    """The long option *name* stands for, or None when it is a prefix of several.

    getopt_long takes any unique prefix (``--ui`` is ``--uid``). A name that matches no known option is
    returned as it is, and counts as a flag.
    """
    known = {o for o in _TAKES_ARG[cmd] if o.startswith("--")} | _LONG_FLAGS[cmd]
    if name in known:
        return name
    matches = {o for o in known if o.startswith(name)}
    if cmd == "useradd" and matches == {"--home", "--home-dir"}:  # two spellings of one option
        return "--home-dir"
    if len(matches) > 1:
        return None
    return matches.pop() if matches else name


def _created_in_argv(argv: list[str]) -> tuple[str, str | None] | None:
    """``(username, uid)`` when *argv* is a useradd/adduser whose only operand is the username.

    ``uid`` is the text of ``-u`` / ``--uid``, or None when the command sets no uid. Options may come
    before or after the username, as getopt_long allows; after ``--`` every word is an operand.
    """
    cmd = PurePosixPath(argv[0]).name
    takes = _TAKES_ARG.get(cmd)
    if takes is None:
        return None
    uid_opts = _UID_OPT[cmd]
    operands: list[str] = []
    uid: str | None = None
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            operands.extend(argv[i + 1:])
            break
        if tok.startswith("--"):
            name, eq, inline = tok.partition("=")
            body = _long_option(cmd, name)
            if body is None:
                return None
            if body in takes:
                if eq:
                    value = inline
                elif i + 1 < len(argv):
                    i += 1
                    value = argv[i]
                else:
                    return None
                if body in uid_opts:
                    uid = value
            i += 1
            continue
        if tok.startswith("-") and tok != "-":
            cluster = tok[1:]
            k = 0
            while k < len(cluster):
                opt = "-" + cluster[k]
                k += 1
                if opt not in takes:
                    continue
                rest = cluster[k:]
                if rest:
                    value = rest
                elif i + 1 < len(argv):
                    i += 1
                    value = argv[i]
                else:
                    return None
                if opt in uid_opts:
                    uid = value
                break
            i += 1
            continue
        operands.append(tok)
        i += 1
    if len(operands) != 1:
        return None
    return operands[0], uid


def _shell_c_script(argv: list[str]) -> str | None:
    """When *argv* is ``sh -c <script>`` (or bash/dash/ash/zsh with combined flags like ``-lc``), return *script*."""
    if not argv or PurePosixPath(argv[0]).name not in {"sh", "bash", "dash", "ash", "zsh"}:
        return None
    i = 1
    seen_c = False
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            return argv[i + 1] if seen_c and i + 1 < len(argv) else None
        if tok in {"--rcfile", "--init-file"}:
            i += 2
            continue
        if tok.startswith("--"):
            i += 1
            continue
        if not tok.startswith(("-", "+")) or len(tok) == 1:
            return tok if seen_c else None
        flags = tok[1:]
        o_count = sum(1 for ch in flags if ch in ("o", "O"))
        if tok.startswith("-") and "c" in flags:
            seen_c = True
        i += 1 + o_count
    return None


def _exec_argv(body: str) -> list[str] | None:
    """Parse a JSON-array exec-form RUN body, or return None for shell-form bodies."""
    if not body.startswith("["):
        return None
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None
    if isinstance(data, list) and all(isinstance(item, str) for item in data) and data:
        return data
    return None


def _created_in_segment(argv: list[str], depth: int = 0) -> list[tuple[str, str | None]]:
    script = _shell_c_script(argv) if depth < 4 else None
    if script is not None:
        found: list[tuple[str, str | None]] = []
        for segment in _shell_parts(script):
            sub = _argv(segment)
            if sub:
                found.extend(_created_in_segment(sub, depth + 1))
        return found
    created = _created_in_argv(argv)
    return [created] if created else []


_SHELL_ASSIGN = re.compile(r"(?:^|[\s;&|({\"'])([A-Za-z_][A-Za-z0-9_]*)=")


def created_users(instruction: str, scope: dict[str, str | None] | None = None) -> list[tuple[str, str | None]]:
    """Users created by a RUN instruction: ``(username, uid or None)``, name as the only operand.

    ``$VAR`` in either is expanded from *scope*, the ARG and ENV the RUN sees. A variable the RUN assigns
    itself, or one with no value, is left as written.
    """
    parts = instruction.split(None, 1)
    if len(parts) < 2 or parts[0].upper() != "RUN":
        return []
    body = _strip_run_flags(parts[1])
    if not body:
        return []
    exec_argv = _exec_argv(body)
    if exec_argv is not None:
        # No shell expands an exec-form RUN, unless it starts one itself.
        found = _created_in_segment(exec_argv)
        script = _shell_c_script(exec_argv)
        return found if script is None else _expand_created(found, script, scope or {})
    found: list[tuple[str, str | None]] = []
    for segment in _shell_parts(body):
        argv = _argv(segment)
        if not argv:
            continue
        found.extend(_created_in_segment(argv))
    return _expand_created(found, body, scope or {})


def _expand_created(
    found: list[tuple[str, str | None]], body: str, scope: dict[str, str | None]
) -> list[tuple[str, str | None]]:
    assigned = set(_SHELL_ASSIGN.findall(body))
    known = {name: value for name, value in scope.items() if name not in assigned}

    def expand(word: str) -> str:
        if any((m.group(1) or m.group(4)) in assigned for m in _VAR.finditer(word)):
            return word
        value, unresolved = _expand(word, known)
        return word if unresolved else value

    return [(expand(name), None if uid is None else expand(uid)) for name, uid in found]


def _lineage(stages: list[_Stage], index: int) -> list[int]:
    out: list[int] = []
    seen: set[int] = set()
    while index not in seen:
        seen.add(index)
        out.append(index)
        parent = stages[index].parent
        if parent is None:
            break
        index = parent
    return out


def _root_image(stages: list[_Stage], index: int) -> str:
    chain = _lineage(stages, index)
    return stages[chain[-1]].image


def _uid_is_zero(uid: str) -> bool:
    text = uid.strip()
    if not _numeric(text):
        return False
    return int(text) == 0


def _accounted(stages: list[_Stage], index: int, name: str) -> str | None:
    """None when *name* is a non-root account in the final image. Otherwise ``uid 0`` or ``missing``."""
    known = _IMAGE_USERS.get(_library_name(_root_image(stages, index)) or "", frozenset())
    if name in known:
        return None
    created_root = False
    for stage_index in _lineage(stages, index):
        for run, scope in stages[stage_index].runs:
            for created, uid in created_users(run, scope):
                if created != name:
                    continue
                if uid is not None and _uid_is_zero(uid):
                    created_root = True
                    continue
                return None
    if created_root:
        return "uid 0"
    return "missing"


def problems_text(text: str, path: str) -> list[str]:
    stages, loose = _stages(text)
    if stages:
        user, line = stages[-1].user, stages[-1].line
        if stages[-1].unresolved:
            if user is None:
                return [f"{path}:{line}: final stage FROM {stages[-1].image} uses ${stages[-1].unresolved}, "
                        f"which has no default in this file (a build arg can be anything, including root)"]
            return [f"{path}:{line}: final stage USER {user} uses ${stages[-1].unresolved}, which has no default "
                    f"in this file (a build arg can be anything, including root)"]
    elif loose:
        user, line = loose
    else:
        user, line = None, 1
    if runs_as_root(user):
        if user is None:
            return [f"{path}:{line}: final stage runs as root (no USER after its FROM)"]
        return [f"{path}:{line}: final stage runs as root (USER {user})"]
    if not stages or user is None:
        return []
    name = _user_name(user)
    if _numeric(name):
        return []
    reason = _accounted(stages, len(stages) - 1, name)
    if reason is None:
        return []
    if reason == "uid 0":
        return [f"{path}:{line}: final stage USER {name} is created with uid 0"]
    return [f"{path}:{line}: final stage USER {name} is not created in that stage "
            f"(useradd or adduser, username as the only operand)"]


def is_dockerfile(path: Path) -> bool:
    name = path.name
    if name.endswith(".jinja"):
        return False
    return name == "Dockerfile" or name.startswith("Dockerfile.") or name.endswith(".Dockerfile")


def _problems_file(path: Path) -> list[str]:
    """One file's problems. One that can't be read (a dangling link, a FIFO, no permission) is a problem of its own:
    it must neither stop the scan nor pass unread."""
    try:
        if not path.is_file():  # reading a FIFO would block
            return [f"{path.as_posix()}:1: cannot be read: not a regular file, or a link to nothing"]
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [f"{path.as_posix()}:1: cannot be read: {exc.strerror or exc}"]
    return problems_text(text, path.as_posix())


def problems_tree(root: Path) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if is_dockerfile(path):
                found += _problems_file(path)
    return found


def main(argv: list[str]) -> int:
    targets = [Path(a) for a in argv[1:]] or [Path(".")]
    found: list[str] = []
    for target in targets:
        if target.is_file():
            found += _problems_file(target)
        elif target.is_dir():
            found += problems_tree(target)
        else:
            print(f"::error::{target} does not exist")
            return 2
    for message in found:
        print(f"::error::{message}")
    print(f"{len(found)} Dockerfile(s) whose final stage is not a non-root account")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
