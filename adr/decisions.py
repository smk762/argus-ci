#!/usr/bin/env python3
"""A pull request that makes a decision records it: it adds an ADR, cites one, or says why not (argus-ci#50).

  decisions.py --base REF [--head REF] [--root DIR] [--repo OWNER/NAME] (--body TEXT | --body-file FILE)

The triggers, read from the diff between REF and HEAD (this list is their only statement; argus-cortex ADR-0001):

  * a runtime dependency added: a name new to `[project] dependencies` in pyproject.toml, or to `dependencies` in
    package.json (not dev or optional dependencies, not a version change);
  * a compose service or a port added, in a `*compose*.yml` / `.yaml` file;
  (files under a tests/, test/, fixtures/ or testdata/ directory are test data and never trigger)
  * a wire schema's major version bumped: a `*_version` property's default or const in a `*schema*.json` whose major
    number goes up;
  * a public module removed under `src/` (no path part starting with `_`), or a name removed from a module's
    `__all__`. In a library repo (LIBRARIES: argus-cortex, whose modules every stage imports) adding a public
    module triggers too. A service's modules have no outside importers (stages talk over HTTP, argus-cortex
    ADR-0002), so adding one is a refactor, not a decision;
  * a "Must never happen" statement removed or reworded: a row of the root CLAUDE.md's "Must never happen" table, or
    of INVARIANTS.md's table, where a repo keeps the rows a check enforces. A new row, a new "Enforced by", or a row
    moved between the two files is not a change of mind;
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
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path, PurePosixPath

ADR_FILE = re.compile(r"^docs/adr/\d{4}-[a-z0-9-]+\.md$")
CITES = re.compile(r"\bADR-\d{4}\b")
NO_ADR = re.compile(r"^\s*no-adr:\s*(\S.*)$", re.MULTILINE)

Change = tuple[str, str | None, str | None]  # path, text at base (None: added), text at head (None: deleted)


# ── a little block-style YAML: enough for compose services, ports and workflow inputs ────────────────────────────

_KEY = re.compile(r"""^(?:"([^"]+)"|'([^']+)'|([^\s"'#:][^:#]*?))\s*:(?:\s+(.*))?$""")


def _strip_comment(s: str) -> str:
    out, quote = [], None
    for i, ch in enumerate(s):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or s[i - 1].isspace()):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _flow_items(rest: str) -> list[str]:
    inner = rest.strip()[1:-1]
    return [x.strip().strip("\"'") for x in inner.split(",") if x.strip()]


def yaml_entries(text: str) -> tuple[set[tuple[str, ...]], set[tuple[tuple[str, ...], str]]]:
    """The mapping keys (each as its full path) and the list items (parent path, item) in block-style YAML."""
    keys: set[tuple[str, ...]] = set()
    items: set[tuple[tuple[str, ...], str]] = set()
    stack: list[tuple[int, str]] = []
    block_indent: int | None = None  # inside a `|` / `>` scalar: skip lines indented past this
    for raw in text.split("\n"):
        line = _strip_comment(raw)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if block_indent is not None:
            if indent > block_indent:
                continue
            block_indent = None
        s = line.strip()
        if s in ("---", "...") or s.startswith("%"):
            continue
        if s.startswith("- ") or s == "-":
            while stack and stack[-1][0] > indent:
                stack.pop()
            value = s[1:].strip()
            items.add((tuple(k for _, k in stack), value.strip("\"'")))
            continue
        m = _KEY.match(s)
        if not m:
            continue
        key = next(g for g in m.groups()[:3] if g is not None).strip()
        rest = (m.group(4) or "").strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = (*(k for _, k in stack), key)
        keys.add(path)
        if rest.startswith("[") and rest.endswith("]"):
            items.update((path, item) for item in _flow_items(rest))
        elif rest[:1] in ("|", ">"):
            block_indent = indent
        if not rest or rest[:1] in ("|", ">"):
            stack.append((indent, key))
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
    for s in sorted(new_services & old_services):
        port_path = ("services", s, "ports")
        added = {i for p, i in new_items if p == port_path} - {i for p, i in old_items if p == port_path}
        out += [f"{path}: adds port `{p}` to service `{s}`" for p in sorted(added)]
    return out


def _versions(text: str | None) -> dict[str, str]:
    try:
        doc = json.loads(text) if text else None
    except json.JSONDecodeError:
        return {}
    found: dict[str, str] = {}

    def walk(node: object, where: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k.endswith("_version") and isinstance(v, dict):
                    value = v.get("const", v.get("default"))
                    if isinstance(value, str):
                        found[f"{where}/{k}"] = value
                walk(v, f"{where}/{k}")
        elif isinstance(node, list):
            for v in node:
                walk(v, where)

    walk(doc, "")
    return found


def _major(version: str) -> int | None:
    m = re.match(r"\s*v?(\d+)", version)
    return int(m.group(1)) if m else None


def wire_schema(path: str, old: str | None, new: str | None) -> list[str]:
    if not (path.endswith(".json") and "schema" in PurePosixPath(path).name) or old is None or new is None:
        return []
    before, after = _versions(old), _versions(new)
    bumped = {}
    for where, v in after.items():
        a, b = _major(before.get(where, "")), _major(v)
        if a is not None and b is not None and b > a:
            bumped[where.rsplit("/", 1)[-1]] = (before[where], v)
    return [f"{path}: `{k}` major version {a} -> {b}" for k, (a, b) in sorted(bumped.items())]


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
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets) and node.value is not None:
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                return None
            return {v for v in value if isinstance(v, str)}
    return None


LIBRARIES = frozenset({"argus-cortex"})
"""Repos whose modules other repos import: adding a public module there is a decision."""


def public_api(path: str, old: str | None, new: str | None, *, library: bool = False) -> list[str]:
    module = _module(path)
    if module is None:
        return []
    if old is None:
        return [f"{path}: adds public module `{module}`"] if library else []
    if new is None:
        return [f"{path}: removes public module `{module}`"]
    before, after = _all(old), _all(new)
    if before is None or after is None:
        return []
    return [f"{path}: removes `{name}` from `{module}.__all__`" for name in sorted(before - after)]


RULE_DOCS = ("CLAUDE.md", "INVARIANTS.md")


def _nevers(text: str | None, *, any_heading: bool = False) -> list[str]:
    """The first cell of each row of the "Must never happen" table: what must never happen. INVARIANTS.md holds
    only that table, under whatever heading (*any_heading*)."""
    rows, inside = [], any_heading
    for line in (text or "").split("\n"):
        if re.match(r"^#{1,6}\s", line):
            inside = any_heading or "must never happen" in line.lower()
            continue
        if inside and line.startswith("|") and not re.match(r"^\|[\s:|-]+\|?\s*$", line):
            rows.append(" ".join(line.strip().strip("|").split("|")[0].split()))
    return rows[1:]  # the first row is the header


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

def git_changes(root: Path, base: str, head: str) -> list[Change]:
    def git(*args: str, ok: bool = False) -> str | None:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
        if r.returncode and not ok:
            raise SystemExit(f"git {' '.join(args)}: {r.stderr.decode(errors='replace').strip()}")
        return r.stdout.decode("utf-8", errors="replace") if r.returncode == 0 else None

    changes: list[Change] = []
    for line in (git("diff", "--no-renames", "--name-status", base, head) or "").split("\n"):
        status, _, name = line.partition("\t")
        if not name:
            continue
        if not relevant(name) and not ADR_FILE.match(name):
            changes.append((name, "", ""))  # changed, contents not needed
            continue
        changes.append((name, None if status.startswith("A") else git("show", f"{base}:{name}", ok=True),
                        None if status.startswith("D") else git("show", f"{head}:{name}", ok=True)))
    return changes


def dir_changes(base: Path, head: Path) -> list[Change]:
    def files(d: Path) -> dict[str, str]:
        return {p.relative_to(d).as_posix(): p.read_text(encoding="utf-8", errors="replace")
                for p in d.rglob("*") if p.is_file()}

    a, b = files(base), files(head)
    return [(p, a.get(p), b.get(p)) for p in sorted(set(a) | set(b)) if a.get(p) != b.get(p)]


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
        print(f"  {t}")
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
