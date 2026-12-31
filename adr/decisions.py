#!/usr/bin/env python3
"""A pull request that makes a decision records it: it adds an ADR, cites one, or says why not (argus-ci#50).

  decisions.py --base REF [--head REF] [--root DIR] [--repo OWNER/NAME] (--body TEXT | --body-file FILE)

The triggers, read from the diff between REF and HEAD (this list is their only statement; argus-cortex ADR-0001):

  * a runtime dependency added: a name new to `[project] dependencies` in pyproject.toml, or to `dependencies` in
    package.json (not dev or optional dependencies, not a version change);
  * a compose service or a port added, in a `*compose*.yml` / `.yaml` file;
  (files under a tests/, test/, fixtures/ or testdata/ directory are test data and never trigger)
  * a wire schema's major version bumped: a `*_version` property's default or const in a `*schema*.json` whose major
    number goes up (or a wire schema removed with no matching replacement). Within a list (`oneOf` branches) a major counts as bumped when it goes away and a higher one is
    there; a branch added beside the old ones, or the branches reordered, is not a bump;
  * a public module removed under `src/` (no path part starting with `_`), or a name removed from a module's
    `__all__`, or the whole `__all__` removed. In a library repo (LIBRARIES: argus-cortex, whose modules every stage imports, and argus-atlas,
    which argus-realms imports) adding a public module triggers too. Other services' modules have no outside importers (stages talk over HTTP, argus-cortex
    ADR-0002), so adding one is a refactor, not a decision;
  * a "Must never happen" statement removed or reworded: a row of the root CLAUDE.md's "Must never happen" table, or
    of INVARIANTS.md's table, where a repo keeps the rows a check enforces. A new row, a new "Enforced by", or a row
    moved between the two files (also when the PR touches only one: a row still in either at head is kept) is not a
    change of mind;
  * a repo's row in SUITE.md added or removed, or its Kind or Port changed (`| **<repo>** | kind | port | ... |`).
    The description is updated on every release, and the decisions behind a release are checked in that repo;
  * a reusable workflow input added (`on.workflow_call.inputs` in .github/workflows/).

The PR passes when it hits none, when it adds `docs/adr/NNNN-*.md`, when its body cites `ADR-NNNN`, or when its
body has a `no-adr: <reason>` line (printed as a notice, so the reason is logged). Otherwise it fails and names
each trigger. Standard library only (Python 3.11+).
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path, PurePosixPath

ADR_FILE = re.compile(r"^docs/adr/\d{4}-[a-z0-9-]+\.md$")
GIT_TIMEOUT = 60
CITES = re.compile(r"\bADR-\d{4}\b")
NO_ADR = re.compile(r"^[ \t]*no-adr:[ \t]*(\S.*)$", re.MULTILINE)  # [ \t]: an empty reason never borrows the next line

# path, text at base (None: added), text at head (None: deleted). Beside a changed CLAUDE.md or INVARIANTS.md, the
# other one, unchanged, comes with the same text on both sides (_with_rule_docs).
Change = tuple[str, str | None, str | None]


# ── a little block-style YAML: enough for compose services, ports and workflow inputs ────────────────────────────

# A key: quoted (`"a \" b"`, `'it''s'`), or plain. A plain key holds `#` and `:` when no space comes before or after
# them (`a#b`, `:0`, `a:b`): a comment and the key's own `: ` both need one.
_KEY = re.compile(r"""^("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|(?:[^\s"'#:]|:(?=\S))(?:[^:]|:(?=\S))*?)\s*:(?:\s+(.*))?$""")


def _opens_scalar(s: str, i: int, in_flow: bool = True) -> bool:
    """Whether a quote (or a flow collection's bracket) at s[i] starts a value: after `key: `, `- `, `[`, `{`, or a
    `,` inside a flow collection (*in_flow*); not mid-word as the apostrophe in `Don't` or after a prose dash. A `[`
    or `{` opens a flow collection only where a value could start, so the quote in a plain `0{"` or `0,"` opens nothing.
    A dash that is the first thing on its line is a list item's, whatever the lines before it hold."""
    while True:
        before = s[:i].rstrip()
        if not before:
            return True
        if before.rpartition("\n")[2] == "---" and i > len(before):  # `--- "x"`: the value of a document
            return True
        if before[-1] in "[{":
            i = len(before) - 1  # the bracket: is it where a value starts?
            continue
        if before[-1] == "-" and i > len(before):
            if not before[:-1].rpartition("\n")[2].strip():
                return True
            prefix = before[:-1].rstrip()
            if not prefix or (prefix[-1] == "-" and len(before) - 1 > len(prefix)):
                i = len(before) - 1
                continue
            return False
        return (before[-1] == "," and in_flow) or (before[-1] == ":" and i > len(before))


def _strip_comment(s: str) -> str:
    out, quote, escaped, depth = [], None, False, 0  # depth: the flow collections open at this point
    for i, ch in enumerate(s):
        if quote:
            if escaped:
                escaped = False
            elif quote == '"' and ch == "\\":
                escaped = True  # `\"` inside a double-quoted scalar is a quote, not its end
            elif quote == "'" and ch == "'" and s[i + 1:i + 2] == "'":
                escaped = True  # `''` inside a single-quoted scalar is a quote, not its end
            elif ch == quote:
                quote = None
        elif ch in "\"'" and _opens_scalar(s, i, depth > 0):
            quote = ch
        elif ch in "[{" and _opens_scalar(s, i, depth > 0):
            depth += 1
        elif ch in "]}" and depth:
            depth -= 1
        elif ch == "#" and (i == 0 or s[i - 1].isspace()):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _flow_items(rest: str) -> list[str]:
    """The items of a flow sequence `[a, "b, c", {d: 1, e: 2}]`: a comma in quotes or nested brackets splits nothing."""
    items, cur, quote, escaped, depth = [], [], None, False, 0
    inner = rest.strip()[1:-1]
    for i, ch in enumerate(inner):
        if quote:
            if escaped:
                escaped = False
            elif (quote == '"' and ch == "\\") or (quote == "'" and inner[i:i + 2] == "''"):
                escaped = True  # `\"` or `''`: an escaped quote, not the scalar's end
            elif ch == quote:
                quote = None
        elif ch in "\"'" and (_opens_scalar(inner, i, True) if depth else not "".join(cur).strip()):
            quote = ch
        elif ch in "[{" and (depth or not "".join(cur).strip()):
            depth += 1
        elif ch in "]}" and depth:
            depth -= 1
        elif ch == "," and not depth:
            items.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    items.append("".join(cur))
    return [_unquote(x) for x in items if x.strip()]


_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "n": "\n", "t": "\t", "r": "\r", "0": "\0"}


def _unquote(value: str) -> str:
    """A scalar's value: one pair of outer quotes removed and its escapes decoded. Unquoted text is only stripped."""
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) > 1 and value[0] == value[-1] == '"':
        return re.sub(r'\\(.)', lambda m: _ESCAPES.get(m.group(1), m.group(0)), value[1:-1])
    return value


_PROPS = re.compile(r"^(?:[&!]\S*\s*)+")  # a node's anchor (`&defaults`) and tag (`!!map`), before its value

# What a mapping item holds under one key: a scalar, or the mapping or list nested below it.
_Value = str | dict[str, "_Value"] | list["_Value"]


def _show(value: _Value) -> str:
    """A nested value on one line: `{a: 1, b: 2}` with its keys sorted, `[x, y]` in the list's order."""
    if isinstance(value, dict):
        return "{" + _show_pairs(value) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_show(v) for v in value) + "]"
    return str(value)


def _show_pairs(mapping: dict[str, _Value]) -> str:
    return ", ".join(sorted(f"{k}: {_show(v)}".rstrip() for k, v in mapping.items()))


def yaml_entries(text: str) -> tuple[set[tuple[str, ...]], set[tuple[tuple[str, ...], str]]]:
    """The mapping keys (each as its full path) and the list items (parent path, item) in block-style YAML.

    An item that is a mapping (`- target: 80` / `published: 8080`, a long-syntax port) is recorded as its own keys
    and values, sorted and joined (`published: 8080, target: 80`), so a change to any of them is a different item.
    A value nested below a key is part of the item too: a mapping as `{a: 1, b: 2}`, a list as `[x, y]`, and a
    `|` / `>` scalar as its indicator and its lines.
    """
    keys: set[tuple[str, ...]] = set()
    items: set[tuple[tuple[str, ...], str]] = set()
    stack: list[tuple[int, str]] = []
    block_indent: int | None = None  # inside a `|` / `>` scalar: skip lines indented past this
    block: tuple[dict[str, _Value], str] | None = None  # the item key that scalar is the value of, if it is one
    body_indent = 0  # the indent of that scalar's first line: what its other lines are indented from
    # The mapping items still open, outermost first: (parent path, content column, its keys and values). An item can
    # hold a list of mapping items of its own (a container's `ports:` with `- containerPort: 80`), so they nest.
    open_items: list[tuple[tuple[str, ...], int, dict[str, _Value]]] = []

    def slot(path: tuple[str, ...]) -> tuple[dict[str, _Value], str] | None:
        """Where the innermost open item keeps the value at *path*: (mapping, key), or None outside the item."""
        if not open_items:
            return None
        parent, _, node = open_items[-1]
        if len(path) <= len(parent) or path[:len(parent)] != parent:
            return None
        for k in path[len(parent):-1]:
            child = node.get(k)
            if not isinstance(child, dict):  # `with:` was empty until this line under it
                child = node[k] = {}
            node = child
        return node, path[-1]

    def add_to_list(path: tuple[str, ...], value: _Value) -> None:
        if (at := slot(path)) is not None:
            node, k = at
            held = node.get(k)
            if not isinstance(held, list):
                held = node[k] = []
            held.append(value)

    list_block: tuple[tuple[str, ...], dict[str, str]] | None = None

    def flush_list_block() -> None:
        nonlocal list_block
        if list_block is not None:
            lb_path, lb_holder = list_block
            items.add((lb_path, lb_holder["v"]))
            add_to_list(lb_path, lb_holder["v"])
            list_block = None

    def close_items(indent: int) -> None:
        """Record each open item that a line at `indent` has backed out of (all of them for -1)."""
        while open_items and indent < open_items[-1][1]:
            parent, _, pairs = open_items.pop()
            items.add((parent, _show_pairs(pairs)))
            add_to_list(parent, pairs)  # an item of a list that an outer item holds is part of that item
    block_blanks = 0
    for raw in text.split("\n"):
        line = _strip_comment(raw)
        raw_indent = len(raw) - len(raw.lstrip())
        if block is not None and block_indent is not None:
            if not raw.strip():
                block_blanks += 1
            elif raw_indent > block_indent:
                # A line of a `|` / `>` scalar is content as written, its `#` included; only its indent is not.
                body_indent = body_indent or raw_indent
                pad = "\n" * block_blanks
                block_blanks = 0
                block[0][block[1]] = f"{block[0][block[1]]}{pad}\n{raw[min(raw_indent, body_indent):].rstrip()}"
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if block_indent is not None:
            if indent > block_indent:
                continue
            flush_list_block()
            block_indent = block = None
            block_blanks = 0
        s = line.strip()
        if s in ("---", "...") or s.startswith("%"):
            continue
        close_items(indent)  # back out of an item: to the next one, or to its parent
        if s.startswith("- ") or s == "-":
            while stack and stack[-1][0] > indent:
                stack.pop()
            value = s[1:].strip()
            cleaned = _PROPS.sub("", value).strip()
            if not _KEY.match(value):
                if cleaned[:1] in ("|", ">"):
                    holder = {"v": cleaned}
                    list_block = (tuple(k for _, k in stack), holder)
                    block_indent, block, body_indent = indent, (holder, "v"), 0
                else:
                    items.add((tuple(k for _, k in stack), _unquote(cleaned)))
                    add_to_list(tuple(k for _, k in stack), _unquote(cleaned))
                continue
            # `- name: x` starts a mapping: `name` is a key at the item's content column, as its siblings are.
            indent, s = indent + len(s) - len(value), value
            open_items.append((tuple(k for _, k in stack), indent, {}))
        m = _KEY.match(s)
        if not m:
            continue
        key = _unquote(m.group(1))
        rest = _PROPS.sub("", (m.group(2) or "").strip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = (*(k for _, k in stack), key)
        keys.add(path)
        at = slot(path)
        if at is not None:
            at[0][at[1]] = _unquote(rest)
        if rest.startswith("[") and rest.endswith("]"):
            items.update((path, item) for item in _flow_items(rest))
        elif rest[:1] in ("|", ">"):
            block_indent, block, body_indent = indent, at, 0
        if not rest or rest[:1] in ("|", ">"):
            stack.append((indent, key))
    flush_list_block()
    close_items(-1)
    return keys, items


def _under(keys: set[tuple[str, ...]], parent: tuple[str, ...]) -> set[str]:
    return {k[len(parent)] for k in keys if len(k) == len(parent) + 1 and k[:len(parent)] == parent}


# ── the triggers ─────────────────────────────────────────────────────────────────────────────────────────────────

def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _py_deps(text: str | None) -> set[str]:
    if not text:
        return set()
    try:
        deps = tomllib.loads(text).get("project", {}).get("dependencies", [])
    except tomllib.TOMLDecodeError:
        return set()
    return {_norm(m.group(0)) for d in deps if (m := re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", d.strip()))}


def _js_deps(text: str | None) -> set[str]:
    if not text:
        return set()
    try:
        return set((json.loads(text).get("dependencies") or {}).keys())
    except (json.JSONDecodeError, AttributeError):
        return set()


def dependencies(path: str, old: str | None, new: str | None) -> list[str]:
    name = PurePosixPath(path).name
    if name == "pyproject.toml":
        added = _py_deps(new) - _py_deps(old)
    elif name == "package.json" and "node_modules" not in path:
        added = _js_deps(new) - _js_deps(old)
    else:
        return []
    return [f"{path}: adds runtime dependency `{d}`" for d in sorted(added)]


def compose(path: str, old: str | None, new: str | None) -> list[str]:
    name = PurePosixPath(path).name
    if not (fnmatch.fnmatch(name, "*compose*.yml") or fnmatch.fnmatch(name, "*compose*.yaml")) or new is None:
        return []
    old_keys, old_items = yaml_entries(old or "")
    new_keys, new_items = yaml_entries(new)
    old_services, new_services = _under(old_keys, ("services",)), _under(new_keys, ("services",))
    out = [f"{path}: adds compose service `{s}`" for s in sorted(new_services - old_services)]
    for s in sorted(new_services):  # a new service's ports are all added
        port_path = ("services", s, "ports")
        added = {i for p, i in new_items if p == port_path} - {i for p, i in old_items if p == port_path}
        out += [f"{path}: adds port `{p}` to service `{s}`" for p in sorted(added)]
    return out


def _versions(text: str | None) -> dict[str, list[str]]:
    """Each `*_version` field's values, by path. A list's items share one path (`*`): `oneOf` branches carry no
    stable identity, so they are compared as a set, and adding or reordering one is not mistaken for a bump."""
    try:
        doc = json.loads(text) if text else None
    except json.JSONDecodeError:
        return {}
    found: dict[str, list[str]] = {}

    def walk(node: object, where: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k.endswith("_version") and isinstance(v, dict):
                    value = v.get("const", v.get("default"))
                    if isinstance(value, str):
                        found.setdefault(f"{where}/{k}", []).append(value)
                walk(v, f"{where}/{k}")
        elif isinstance(node, list):
            for v in node:
                walk(v, f"{where}/*")

    walk(doc, "")
    return found


def _major(version: str) -> int | None:
    m = re.match(r"\s*v?(\d+)", version)
    if not m:
        return None
    digits, major = m.group(1), 0
    for i in range(0, len(digits), 4000):  # in pieces: int() refuses a string of more than 4300 digits
        piece = digits[i:i + 4000]
        major = major * 10 ** len(piece) + int(piece)
    return major


def _without(items: list[int], others: list[int]) -> list[int]:
    """*items* less *others*, counting repeats (a multiset difference)."""
    rest = list(others)
    out = []
    for i in items:
        if i in rest:
            rest.remove(i)
        else:
            out.append(i)
    return out


def _is_schema(path: str) -> bool:
    return path.endswith(".json") and "schema" in PurePosixPath(path).name


def wire_schema(path: str, old: str | None, new: str | None) -> list[str]:
    if not _is_schema(path) or old is None or new is None:
        return []
    before, after = _versions(old), _versions(new)
    bumped = {}
    for where, new_values in after.items():
        # A major that went away while a higher one is there is a bump; a branch added beside the old one is not.
        olds = [(m, v) for v in before.get(where, []) if (m := _major(v)) is not None]
        news = [(m, v) for v in new_values if (m := _major(v)) is not None]
        removed = _without([m for m, _ in olds], [m for m, _ in news])
        added = _without([m for m, _ in news], [m for m, _ in olds])
        for a in sorted(removed):
            higher = sorted(m for m in added if m > a) or sorted(m for m, _ in news if m > a)
            if higher:
                bumped[where] = (next(v for m, v in olds if m == a), next(v for m, v in news if m == higher[0]))
                break
    leaves = [w.rsplit("/", 1)[-1] for w in bumped]

    def name(where: str) -> str:  # the property's name, or its whole path when two bumped ones share it
        leaf = where.rsplit("/", 1)[-1]
        return leaf if leaves.count(leaf) == 1 else where.lstrip("/")

    return [f"{path}: `{name(w)}` major version {a} -> {b}" for w, (a, b) in sorted(bumped.items())]


def _schema_identity(text: str) -> str | None:
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(doc, dict):
        return None
    for key in ("$id", "title"):
        val = doc.get(key)
        if isinstance(val, str) and val.strip():
            return f"{key}:{val.strip()}"
    return None


def _schema_stem(name: str) -> str:
    stem = name[:-5] if name.lower().endswith(".json") else name
    while True:
        updated = re.sub(r"[-_.]v\d+(?:\.\d+)*$", "", stem, flags=re.IGNORECASE)
        updated = re.sub(r"[-_.]?schema$", "", updated, flags=re.IGNORECASE)
        if updated == stem:
            break
        stem = updated
    return stem.lower()


def wire_schema_renames(changes: list[Change]) -> list[str]:
    """Compare deleted and added schema files so a renamed, moved, or removed schema cannot hide a breaking change."""
    deleted = [(p, old) for p, old, new in changes if relevant(p) and _is_schema(p) and old is not None and new is None]
    added = [(p, new) for p, old, new in changes if relevant(p) and _is_schema(p) and old is None and new is not None]
    added_by_name: dict[str, int] = {}
    for ap, _ in added:
        name = PurePosixPath(ap).name
        added_by_name[name] = added_by_name.get(name, 0) + 1
    deleted_by_name: dict[str, int] = {}
    for dp, _ in deleted:
        name = PurePosixPath(dp).name
        deleted_by_name[name] = deleted_by_name.get(name, 0) + 1
    out: list[str] = []
    for dp, old in deleted:
        d_path = PurePosixPath(dp)
        d_id = _schema_identity(old)
        d_stem = _schema_stem(d_path.name)
        same = []
        for ap, new in added:
            a_path = PurePosixPath(ap)
            a_id = _schema_identity(new)
            if d_id is not None and a_id == d_id:
                same.append((ap, new))
            elif a_path.parent == d_path.parent and (
                a_path.name == d_path.name or (d_stem and _schema_stem(a_path.name) == d_stem)
            ):
                if d_id is None or a_id is None or d_id == a_id:
                    same.append((ap, new))
            elif (
                a_path.name == d_path.name
                and d_id is None
                and a_id is None
                and added_by_name[a_path.name] == 1
                and deleted_by_name[d_path.name] == 1
            ):
                same.append((ap, new))
        if not same:
            out.append(f"{dp}: removes wire schema")
            continue
        for ap, new in same:
            out.extend(wire_schema(ap, old, new))
    return out


def _module(path: str) -> str | None:
    """The public module a `src/` path is, or None (not under src/, not Python, or private)."""
    p = PurePosixPath(path)
    if p.parts[:1] != ("src",) or p.suffix != ".py" or len(p.parts) < 3:
        return None
    parts = list(p.parts[1:-1]) + ([] if p.name == "__init__.py" else [p.stem])
    if any(part.startswith("_") for part in parts) or any(part in ("tests", "test") for part in parts):
        return None
    return ".".join(parts)


def _all(text: str | None) -> set[str] | None:
    if not text:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None

    def names(node: ast.expr | None) -> set[str] | None:
        """A literal list, tuple or set of strings, or None when *node* is anything else."""
        try:
            value = ast.literal_eval(node) if node is not None else None
        except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
            return None
        if not isinstance(value, (list, tuple, set)) or not all(isinstance(v, str) for v in value):
            return None
        return set(value)

    def is_all(node: ast.expr) -> bool:
        return isinstance(node, ast.Name) and node.id == "__all__"

    def reassigned(node: ast.expr, current: set[str]) -> set[str]:
        """The names *node*, built from `__all__` itself, holds: `__all__ + ["x"]`, `[*__all__, "x"]`. A part that
        can't be followed (`+ more`) adds nothing."""
        if is_all(node):
            return current
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return reassigned(node.left, current) | reassigned(node.right, current)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return set().union(*(reassigned(e.value, current) if isinstance(e, ast.Starred)
                                 else names(ast.List([e], ast.Load())) or set() for e in node.elts))
        return names(node) or set()

    def statements(body: list[ast.stmt], nested: bool = False) -> Iterator[tuple[ast.stmt, bool]]:
        """Each module-level statement in source order, with whether it sits in an `if`, `try`, `with`, loop or
        `match`. A function's or class's own `__all__` is not the module's."""
        for stmt in body:
            yield stmt, nested
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            blocks = [getattr(stmt, "body", []), *(h.body for h in getattr(stmt, "handlers", [])),
                      getattr(stmt, "orelse", []), getattr(stmt, "finalbody", []),
                      *(c.body for c in getattr(stmt, "cases", []))]
            for block in blocks:
                if isinstance(block, list):  # an `ast.IfExp`'s body is an expression, but that is no statement
                    yield from statements(block, True)

    exports: set[str] | None = None
    # Every module-level assignment, `+=`, `.extend()`, `.append()`, `.insert()` and `.remove()`, in order. A mutation
    # that can't be followed (`+= sub.__all__`, `.clear()`) keeps the names read so far: names dropped from the
    # literal assignment are still removals. One in a block (`if sys.platform == ...: __all__ += [...]`,
    # `try: ... except ImportError: __all__ = [...]`) may or may not run, so it only adds: a name some branch exports
    # is exported, and a later change that drops it is a removal.
    for node, nested in statements(tree.body):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(is_all(t) for t in targets) and node.value is not None:  # `__all__: list[str]` declares only
                if (value := names(node.value)) is not None:
                    exports = value | exports if nested and exports is not None else value
                elif exports is None or not any(is_all(n) for n in ast.walk(node.value)):
                    return None  # a non-literal replacement makes the export set unknown
                else:
                    exports = exports | reassigned(node.value, exports)
        elif isinstance(node, ast.AugAssign) and is_all(node.target):
            if exports is None:
                return None
            if isinstance(node.op, ast.Add) and (added := names(node.value)) is not None:
                exports |= added
        elif (isinstance(node, ast.Expr) and isinstance(call := node.value, ast.Call)
              and isinstance(call.func, ast.Attribute) and is_all(call.func.value)):
            if exports is None:
                return None
            arg = call.args[-1] if call.args and not call.keywords else None
            text = arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None
            if call.func.attr == "extend" and len(call.args) == 1 and (added := names(arg)) is not None:
                exports |= added
            elif text is not None and (call.func.attr, len(call.args)) in (("append", 1), ("insert", 2)):
                exports.add(text)
            elif text is not None and (call.func.attr, len(call.args)) == ("remove", 1) and not nested:
                exports.discard(text)
    return exports


LIBRARIES = frozenset({"argus-cortex", "argus-atlas"})
"""Repos whose modules other repos import: adding a public module there is a decision. argus-cortex is imported
by every stage; argus-atlas by argus-realms (`argus-atlas>=0.4.1,<0.5`, its chunk addressing). A repo joins when
another repo's pyproject depends on it."""


def _has_no_all(text: str) -> bool:
    """*text* parses and never mentions `__all__`. An `__all__` that can't be read is not a missing one."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    return not any((isinstance(n, ast.Name) and n.id == "__all__")
                   or (isinstance(n, ast.alias) and "__all__" in (n.name, n.asname)) for n in ast.walk(tree))


def public_api(path: str, old: str | None, new: str | None, *, library: bool = False) -> list[str]:
    module = _module(path)
    if module is None:
        return []
    if old is None:
        return [f"{path}: adds public module `{module}`"] if library else []
    if new is None:
        return [f"{path}: removes public module `{module}`"]
    before, after = _all(old), _all(new)
    if before and after is None and _has_no_all(new):
        return [f"{path}: removes `{module}.__all__`"]
    if before is None or after is None:
        return []
    return [f"{path}: removes `{name}` from `{module}.__all__`" for name in sorted(before - after)]


RULE_DOCS = ("CLAUDE.md", "INVARIANTS.md")


def _nevers(text: str | None, *, any_heading: bool = False) -> list[str]:
    """The first cell of each row of the "Must never happen" table: what must never happen. INVARIANTS.md holds
    only that table, under whatever heading (*any_heading*)."""
    rows, inside, after_row = [], any_heading, False
    for line in (text or "").split("\n"):
        if re.match(r"^#{1,6}\s", line):
            inside, after_row = any_heading or "must never happen" in line.lower(), False
            continue
        if not (inside and line.lstrip().startswith("|")):
            after_row = False
        elif re.match(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$", line):
            if after_row:
                rows.pop()  # the row before each table's `|---|` is its header
            after_row = False
        else:
            # A cell ends at an unescaped pipe; `\|` is a pipe in the cell's text.
            first = re.split(r"(?<!\\)\|", line.strip().strip("|"))[0].replace("\\|", "|")
            rows.append(" ".join(first.split()))
            after_row = True
    return rows


def must_never(changes: list[Change]) -> list[str]:
    """A "Never" statement removed or reworded, across the root CLAUDE.md and INVARIANTS.md together. A new row only
    adds a guarantee, a changed "Enforced by" cell changes how it is kept, not what is kept, and a row moved from
    one file to the other is still kept: none of them reverses a decision."""
    docs = {path: (old, new) for path, old, new in changes if path in RULE_DOCS}
    before: dict[str, str] = {}
    after: set[str] = set()
    for path, (old, new) in docs.items():
        whole = path == "INVARIANTS.md"
        for n in _nevers(old, any_heading=whole):
            before.setdefault(n, path)
        after.update(_nevers(new, any_heading=whole))
    return [f"{path}: removes or rewords the \"Must never happen\" row \"{n[:80]}\"" for n, path in before.items()
            if n not in after]


def claude_md(path: str, old: str | None, new: str | None) -> list[str]:
    """``must_never`` for one file on its own (kept for callers that check a single file)."""
    return must_never([(path, old, new)]) if path == "CLAUDE.md" else []


def _suite_rows(text: str | None) -> dict[str, tuple[str, str]]:
    """Each repo row's (Kind, Port): the columns after the repo's name."""
    rows: dict[str, tuple[str, str]] = {}
    for line in (text or "").split("\n"):
        if m := re.match(r"^\|\s*\*\*([^*]+)\*\*\s*\|", line):
            cells = [" ".join(c.split()) for c in line.strip().strip("|").split("|")]
            rows.setdefault(m.group(1), (cells[1] if len(cells) > 1 else "", cells[2] if len(cells) > 2 else ""))
    return rows


def suite_md(path: str, old: str | None, new: str | None) -> list[str]:
    if path != "SUITE.md":
        return []
    before, after = _suite_rows(old), _suite_rows(new)
    out = [f"{path}: adds a row for {r}" for r in sorted(set(after) - set(before))]
    out += [f"{path}: removes the row for {r}" for r in sorted(set(before) - set(after))]
    for r in sorted(set(before) & set(after)):
        for col, a, b in (("Kind", before[r][0], after[r][0]), ("Port", before[r][1], after[r][1])):
            if a != b:
                out.append(f"{path}: changes {r}'s {col} from `{a}` to `{b}`")
    return out


def workflow_inputs(path: str, old: str | None, new: str | None) -> list[str]:
    p = PurePosixPath(path)
    if p.parent != PurePosixPath(".github/workflows") or p.suffix not in (".yml", ".yaml") or new is None:
        return []

    def inputs(text: str | None) -> set[str]:
        keys, _ = yaml_entries(text or "")
        return _under(keys, ("on", "workflow_call", "inputs")) | _under(keys, ("true", "workflow_call", "inputs"))

    return [f"{path}: adds reusable workflow input `{i}`" for i in sorted(inputs(new) - inputs(old))]


DETECTORS: tuple[Callable[[str, str | None, str | None], list[str]], ...] = (
    dependencies, compose, wire_schema, suite_md, workflow_inputs)


def is_library(repo: str | None) -> bool:
    return bool(repo) and repo.rsplit("/", 1)[-1] in LIBRARIES


EXAMPLES = {"tests", "test", "fixtures", "testdata"}  # a compose file or schema here is test data, not the repo's


def relevant(path: str) -> bool:
    """Whether any detector reads *path*: only those files are fetched."""
    p = PurePosixPath(path)
    if EXAMPLES & set(p.parts[:-1]):
        return False
    return (p.name in ("pyproject.toml", "package.json", "SUITE.md", *RULE_DOCS) or p.suffix == ".py"
            or fnmatch.fnmatch(p.name, "*compose*.y*ml") or (p.suffix == ".json" and "schema" in p.name)
            or (str(p.parent) == ".github/workflows" and p.suffix in (".yml", ".yaml")))


def triggers(changes: list[Change], repo: str | None = None) -> list[str]:
    library = is_library(repo)
    out = must_never(changes)
    out += wire_schema_renames(changes)
    for path, old, new in changes:
        if relevant(path):
            out += [t for d in DETECTORS for t in d(path, old, new)]
            out += public_api(path, old, new, library=library)
    return out


def verdict(changes: list[Change], body: str, repo: str | None = None) -> tuple[bool, list[str], str]:
    """(passes, the triggers hit, how it passes or why it fails). *repo* (OWNER/NAME) decides library rules."""
    hit = triggers(changes, repo)
    if not hit:
        return True, hit, "no decision triggers"
    added = [p for p, old, new in changes if old is None and new is not None and ADR_FILE.match(p)]
    if added:
        return True, hit, f"adds {', '.join(added)}"
    if m := CITES.search(body or ""):
        return True, hit, f"cites {m.group(0)}"
    if m := NO_ADR.search(body or ""):
        return True, hit, f"no-adr: {m.group(1).strip()}"
    return False, hit, "no ADR added or cited, and no `no-adr: <reason>` line"


# ── reading the diff ─────────────────────────────────────────────────────────────────────────────────────────────

def _with_rule_docs(changes: list[Change], read: Callable[[str], str | None]) -> list[Change]:
    """*changes* plus, when one of RULE_DOCS changed, each other one that didn't, as `(path, text, text)`: a row
    that leaves CLAUDE.md for an INVARIANTS.md this PR doesn't touch (or the reverse) is still kept. *read* gives a
    file's text (the same at base and head, since it didn't change), or None where the repo has no such file."""
    changed = {path for path, _, _ in changes}
    if not changed & set(RULE_DOCS):
        return changes
    extra = [(doc, text, text) for doc in RULE_DOCS if doc not in changed and (text := read(doc)) is not None]
    return changes + extra


def git_changes(root: Path, base: str, head: str) -> list[Change]:
    def git(*args: str, ok: bool = False) -> bytes | None:
        try:
            r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=GIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise SystemExit(f"git {' '.join(args)}: timed out after {GIT_TIMEOUT}s") from None
        if r.returncode and not ok:
            raise SystemExit(f"git {' '.join(args)}: {r.stderr.decode(errors='replace').strip()}")
        return r.stdout if r.returncode == 0 else None

    def resolve(ref: str) -> str:
        if not ref or ref.startswith("-"):
            raise SystemExit(f"invalid git ref: {ref!r}")
        out = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
        assert out is not None
        return out.decode("utf-8", errors="replace").strip()

    def show(ref: str, name: str, ok: bool = False) -> str | None:
        out = git("show", "--end-of-options", f"{ref}:{name}", ok=ok)
        return None if out is None else out.decode("utf-8", errors="replace")

    base = resolve(base)
    head = resolve(head)
    changes: list[Change] = []
    # -z: each path comes raw (`café.md`, not `"caf\303\251.md"`), as `status NUL path NUL`. A path is bytes, not
    # always UTF-8: os.fsdecode keeps a stray byte as a surrogate, and subprocess encodes it back to the same byte.
    fields = os.fsdecode(git("diff", "-z", "--no-renames", "--name-status", base, head, "--") or b"").split("\0")
    for status, name in zip(fields[0::2], fields[1::2]):
        if not name:
            continue
        if not relevant(name) and not ADR_FILE.match(name):
            changes.append((name, "", ""))  # changed, contents not needed
            continue
        # The diff says which side has the file, so a failed `git show` is an error, not an absent file.
        changes.append((name, None if status.startswith("A") else show(base, name),
                        None if status.startswith("D") else show(head, name)))
    return _with_rule_docs(changes, lambda doc: show(head, doc, ok=True))


def dir_changes(base: Path, head: Path) -> list[Change]:
    def files(d: Path) -> dict[str, bytes]:
        # A symlink is its target's name, as git stores it: reading through one would read outside the checkout.
        out: dict[str, bytes] = {}
        for dirpath, dirnames, filenames in os.walk(d):  # os.walk doesn't descend into a symlinked directory
            for name in filenames + [n for n in dirnames if os.path.islink(os.path.join(dirpath, n))]:
                p = Path(dirpath, name)  # nosemgrep: inter-path-join name is os.walk's own entry in dirpath
                out[p.relative_to(d).as_posix()] = (os.fsencode(os.readlink(p)) if p.is_symlink()
                                                    else p.read_bytes())
        return out

    def decode(raw: bytes | None) -> str | None:
        return None if raw is None else raw.decode("utf-8", errors="replace")

    a, b = files(base), files(head)
    changes = [(p, decode(a.get(p)), decode(b.get(p))) for p in sorted(set(a) | set(b)) if a.get(p) != b.get(p)]
    return _with_rule_docs(changes, lambda doc: decode(b.get(doc)))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--repo", help="OWNER/NAME of the repo; a library (argus-cortex) also triggers on new modules")
    body = ap.add_mutually_exclusive_group(required=True)
    body.add_argument("--body", help="the pull request's body")
    body.add_argument("--body-file", type=Path)
    args = ap.parse_args(argv)
    text = args.body if args.body is not None else args.body_file.read_text(encoding="utf-8")
    ok, hit, why = verdict(git_changes(args.root, args.base, args.head), text, args.repo)
    for t in hit:
        # A path that isn't UTF-8 holds surrogates (os.fsdecode): print its stray bytes as escapes, not a crash.
        print(f"  {t}".encode("utf-8", errors="backslashreplace").decode("utf-8"))
    if not hit:
        print("No decision triggers.")
    elif ok and why.startswith("no-adr:"):
        print(f"::notice title=No ADR::{why} (triggers: {len(hit)})")
    elif ok:
        print(f"Decision recorded: {why}.")
    else:
        print(f"::error title=Decision without an ADR::This PR makes {len(hit)} change(s) that need an ADR (listed "
              "above; the triggers are listed in argus-ci's adr/decisions.py). Add docs/adr/NNNN-*.md, cite ADR-NNNN in the PR body, or "
              "add a `no-adr: <reason>` line to the body, then re-run this job.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
