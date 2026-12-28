#!/usr/bin/env python3
"""Checks a repo's architecture decision records (docs/adr/), in the format argus-cortex ADR-0001 sets out.

  check.py lint [--root DIR]                    the records and their index are well formed (argus-ci#48)
  check.py immutable --base REF [--root DIR]    no accepted record's body changed since REF (argus-ci#49)

lint: every `NNNN-kebab-title.md` has front matter with a known `status`, an ISO `date` and list fields; its title
is `# NNNN. ...` with its own number; numbers are unique and run 1..N with no gap; every `supersedes` /
`superseded-by` number exists and both sides agree (and a superseded record says `status: superseded`); and
`docs/adr/README.md` links every record, with the status each one has.

immutable: an ADR that is `accepted` at REF may change only its `status` (to `superseded` or `deprecated`) and its
`superseded-by`. A change of mind is a new ADR that supersedes it. Deleting or renaming an accepted ADR fails too.

Standard library only (Python 3.11+). A repo with no docs/adr/ passes both. Exit 1 on any error.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import posixpath
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ADR_DIR = "docs/adr"
GIT_TIMEOUT = 60
INDEX = "README.md"
TEMPLATE = "0000-template.md"
STATUSES = ("proposed", "accepted", "superseded", "deprecated")
KEYS = ("status", "date", "deciders", "supersedes", "superseded-by", "tags")
LIST_KEYS = ("deciders", "supersedes", "superseded-by", "tags")
MUTABLE = ("status", "superseded-by")  # all an accepted ADR may change
NAME = re.compile(r"^(\d{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
TITLE = re.compile(r"^# (\d{4})\. \S")


@dataclass
class Adr:
    path: str  # relative to the repo root
    number: int
    meta: dict[str, object] = field(default_factory=dict)
    body: str = ""  # everything after the front matter
    meta_lines: list[str] = field(default_factory=list)  # the raw front matter lines, without the --- fences
    broken: bool = False  # no readable front matter: counted for its number and index row, not checked further


def _strip_comment(raw: str) -> str:
    """*raw* without a trailing `  # comment`, as the template has. A `#` inside quotes (`"Supersede #12"`) stays;
    a quote opens only at the start of a value or list item, so the apostrophe in `Don't` doesn't."""
    quote, escaped = "", False
    for i, ch in enumerate(raw):
        if quote:
            if escaped:
                escaped = False
            elif quote == '"' and ch == "\\":
                escaped = True
            elif quote == "'" and ch == "'" and raw[i + 1:i + 2] == "'":
                escaped = True  # `''` inside a single-quoted scalar is a quote, not its end
            elif ch == quote:
                quote = ""
        elif ch in "'\"":
            before = raw[:i].rstrip()
            if not before or before[-1] in "[," or (before[-1] == ":" and i > len(before)):
                quote = ch
        elif ch == "#" and i and raw[i - 1].isspace():
            return raw[:i]
    return raw


def _flow_split(inner: str) -> list[str]:
    """A flow sequence's items: a comma in quotes doesn't split one, and an empty one (`[a, b,]`) is dropped."""
    items, cur, quote, escaped = [], [], "", False
    for i, ch in enumerate(inner):
        if quote:
            if escaped:
                escaped = False
            elif (quote == '"' and ch == "\\") or (quote == "'" and inner[i:i + 2] == "''"):
                escaped = True  # `\"` or `''`: an escaped quote, not the item's end
            elif ch == quote:
                quote = ""
        elif ch in "'\"" and not "".join(cur).strip():
            quote = ch
        elif ch == ",":
            items.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    items.append("".join(cur))
    return [x.strip() for x in items if x.strip()]


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}


def _scalar(raw: str) -> str:
    """The value of one scalar: one pair of matching quotes removed and decoded; a plain scalar as written."""
    if len(raw) > 1 and raw[0] == raw[-1] == "'":
        return raw[1:-1].replace("''", "'")  # a single-quoted scalar's `''` is one quote
    if len(raw) > 1 and raw[0] == raw[-1] == '"':
        return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), raw[1:-1])  # `\"` and `\\`
    return raw  # a plain scalar's quotes (`owners'`) are part of it


def _is_flow_list(raw: str) -> bool:
    """Whether *raw* is one flow sequence: its first `[` closes at its last character, brackets in quotes aside.
    `[WIP] Rework [v2]` is a plain scalar."""
    if len(raw) < 2 or raw[0] != "[" or raw[-1] != "]":
        return False
    depth, quote, escaped, item_start = 0, "", False, True
    for i, ch in enumerate(raw):
        if quote:
            if escaped:
                escaped = False
            elif (quote == '"' and ch == "\\") or (quote == "'" and raw[i:i + 2] == "''"):
                escaped = True
            elif ch == quote:
                quote = ""
            continue
        if ch in "'\"" and item_start:  # as in _flow_split: a quote opens only at the start of an item
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i == len(raw) - 1
        if not ch.isspace():
            item_start = ch in "[,"
    return False


def _value(raw: str) -> object:
    raw = _strip_comment(raw).strip()
    if _is_flow_list(raw):
        return [_scalar(x) for x in _flow_split(raw[1:-1])]
    return _scalar(raw)


def parse(path: str, text: str) -> tuple[Adr | None, list[str]]:
    """The ADR in *text*, or None and why not. *path* names it in the messages."""
    m = NAME.match(Path(path).name)
    if not m:
        return None, [f"{path}: not named NNNN-kebab-title.md"]
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return Adr(path, int(m.group(1)), broken=True), [f"{path}: no front matter (the file must start with ---)"]
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return Adr(path, int(m.group(1)), broken=True), [f"{path}: front matter is not closed with ---"]
    adr = Adr(path, int(m.group(1)), meta_lines=lines[1:end], body="\n".join(lines[end + 1:]))
    errors = []
    for line in adr.meta_lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, raw = line.partition(":")
        if not sep or line[:1].isspace():
            errors.append(f"{path}: front matter line not understood: {line.strip()!r}")
            continue
        k = key.strip()
        if k in adr.meta:
            errors.append(f"{path}: duplicate front matter key `{k}`")
            continue
        adr.meta[k] = _value(raw)
    return adr, errors


def check_meta(adr: Adr) -> list[str]:
    p, meta, errors = adr.path, adr.meta, []
    for key in KEYS:
        if key not in meta:
            errors.append(f"{p}: front matter has no `{key}`")
    status = meta.get("status")
    if "status" in meta and status not in STATUSES:
        errors.append(f"{p}: status `{status}` is not one of {', '.join(STATUSES)}")
    if "date" in meta:
        try:
            dt.date.fromisoformat(str(meta["date"]))
        except ValueError:
            errors.append(f"{p}: date `{meta['date']}` is not an ISO date (YYYY-MM-DD)")
    for key in LIST_KEYS:
        if key in meta and not isinstance(meta[key], list):
            errors.append(f"{p}: `{key}` must be a list, e.g. []")
    if isinstance(meta.get("deciders"), list) and not meta["deciders"]:
        errors.append(f"{p}: `deciders` is empty")
    for key in ("supersedes", "superseded-by"):
        for n in meta.get(key) if isinstance(meta.get(key), list) else []:
            if not str(n).isdigit():
                errors.append(f"{p}: `{key}` holds `{n}`, not an ADR number")
    title = next((line for line in adr.body.split("\n") if line.startswith("# ")), None)
    if title is None:
        errors.append(f"{p}: no `# NNNN. Title` heading")
    else:
        tm = TITLE.match(title)
        if not tm:
            errors.append(f"{p}: the heading must read `# {adr.number:04d}. Title`, not {title!r}")
        elif int(tm.group(1)) != adr.number:
            errors.append(f"{p}: the heading's number {tm.group(1)} is not the file's {adr.number:04d}")
    return errors


def _numbers(adr: Adr, key: str) -> set[int]:
    value = adr.meta.get(key)
    return {int(n) for n in value if str(n).isdigit()} if isinstance(value, list) else set()


def check_set(adrs: list[Adr]) -> list[str]:
    errors = []
    by_number: dict[int, list[Adr]] = {}
    for a in adrs:
        by_number.setdefault(a.number, []).append(a)
    for n, same in sorted(by_number.items()):
        if len(same) > 1:
            errors.append(f"ADR {n:04d} is used by {len(same)} files: {', '.join(a.path for a in same)}")
    missing = sorted(set(range(1, max(by_number, default=0) + 1)) - set(by_number))
    if missing:
        errors.append(f"ADR numbers must run 1..N with no gap; missing: {', '.join(f'{n:04d}' for n in missing)}")
    for a in adrs:
        for key, other_key in (("supersedes", "superseded-by"), ("superseded-by", "supersedes")):
            for n in sorted(_numbers(a, key)):
                if n == a.number:
                    errors.append(f"{a.path}: `{key}` names itself")
                elif n not in by_number:
                    errors.append(f"{a.path}: `{key}` names ADR {n:04d}, which doesn't exist")
                else:
                    for b in by_number[n]:
                        if a.number not in _numbers(b, other_key):
                            errors.append(f"{a.path}: `{key}` names {n:04d}, but {b.path} doesn't name "
                                          f"{a.number:04d} in `{other_key}`")
        if _numbers(a, "superseded-by") and a.meta.get("status") != "superseded":
            errors.append(f"{a.path}: superseded by {', '.join(f'{n:04d}' for n in sorted(_numbers(a, 'superseded-by')))}"
                          f" but its status is `{a.meta.get('status')}`, not `superseded`")
        if a.meta.get("status") == "superseded" and not _numbers(a, "superseded-by"):
            errors.append(f"{a.path}: status `superseded` but `superseded-by` names no ADR")
    return errors


def _linked_adr(index_path: str, target: str) -> str | None:
    """The ADR file name a link in the index leads to, or None when it leads anywhere else. A bare name
    (`0001-x.md`, `./0001-x.md`) is one, and so is a path that comes back to the index's own directory
    (`../adr/0001-x.md`, `/docs/adr/0001-x.md` from the repo root). Another repo's ADR, by URL, is not."""
    if not target.startswith("/"):
        bare = re.sub(r"^\./", "", target)
        if NAME.match(bare):
            return bare
    here = posixpath.dirname(index_path)
    resolved = posixpath.normpath(target[1:] if target.startswith("/") else posixpath.join(here, target))
    name = posixpath.basename(resolved)
    return name if "://" not in target and posixpath.dirname(resolved) == here and NAME.match(name) else None


def check_index(index_path: str, index: str | None, adrs: list[Adr]) -> list[str]:
    if index is None:
        return [f"{index_path}: missing; it lists every ADR with its number, title, status and date"]
    errors = []
    names = {Path(a.path).name: a for a in adrs}
    linked: set[str] = set()  # every ADR file the index links, from any row
    rows: dict[str, str] = {}  # file -> its own row: the first line whose first ADR link is that file
    for line in index.split("\n"):
        found = (_linked_adr(index_path, t) for t in re.findall(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)", line))
        targets = [t for t in found if t is not None and t != TEMPLATE]
        linked.update(targets)
        if targets:
            # A row may cite other ADRs ("superseded by [0007](...)"); it is the row of the first one it links.
            # Prefer table rows (`| ...`) over prose links so an intro link before the table never shadows the status check.
            first = targets[0]
            if first not in rows or (line.lstrip().startswith("|") and not rows[first].lstrip().startswith("|")):
                rows[first] = line
    for name, a in sorted(names.items()):
        row = rows.get(name)
        if row is None:
            errors.append(f"{index_path}: doesn't list {name}")
            continue
        cells = [c.strip().strip("*`_") for c in row.strip().strip("|").split("|")] if row.lstrip().startswith("|") else []
        shown = [c for c in cells if c in STATUSES]
        if shown and not a.broken and shown[0] != a.meta.get("status"):
            errors.append(f"{index_path}: lists {name} as `{shown[0]}`, but its status is `{a.meta.get('status')}`")
    for name in sorted(set(linked) - set(names)):
        errors.append(f"{index_path}: links {name}, which doesn't exist")
    return errors


def records(files: dict[str, str]) -> tuple[list[Adr], list[str]]:
    """Parse every ADR among *files* (path -> text, paths under docs/adr/)."""
    adrs, errors = [], []
    for path in sorted(files):
        name = Path(path).name
        if name in (INDEX, TEMPLATE) or not name.endswith(".md"):
            continue
        adr, errs = parse(path, files[path])
        errors += errs
        if adr is not None:
            adrs.append(adr)
    return adrs, errors


def lint(files: dict[str, str]) -> list[str]:
    adrs, errors = records(files)
    for a in adrs:
        errors += [] if a.broken else check_meta(a)
    errors += check_set(adrs)
    index_path = f"{ADR_DIR}/{INDEX}"
    errors += check_index(index_path, files.get(index_path), adrs)
    return errors


def _without_mutable(adr: Adr) -> str:
    kept = [line for line in adr.meta_lines if line.partition(":")[0].strip() not in MUTABLE]
    return "\n".join(kept) + "\n---\n" + adr.body


def immutable(base: dict[str, str], head: dict[str, str]) -> list[str]:
    """Errors for each ADR accepted in *base* whose *head* copy changed beyond `status` and `superseded-by`."""
    base_adrs, _ = records(base)
    head_adrs, _ = records(head)
    head_by_path = {a.path: a for a in head_adrs}
    errors = []
    for old in base_adrs:
        if old.meta.get("status") != "accepted":
            continue
        new = head_by_path.get(old.path)
        if new is None:
            errors.append(f"{old.path}: an accepted ADR was deleted or renamed. Accepted ADRs stay; mark this one "
                          "`deprecated`, or supersede it with a new ADR")
            continue
        if new.meta.get("status") not in ("accepted", "superseded", "deprecated"):
            errors.append(f"{new.path}: an accepted ADR can become `superseded` or `deprecated`, not "
                          f"`{new.meta.get('status')}`")
        if _without_mutable(old) != _without_mutable(new):
            errors.append(f"{new.path}: an accepted ADR changed beyond `status` and `superseded-by`. A change of mind "
                          "is a new ADR that supersedes this one")
    return errors


def read_tree(root: Path) -> dict[str, str]:
    d = root / ADR_DIR
    if not d.is_dir():
        return {}
    return {f"{ADR_DIR}/{p.name}": p.read_text(encoding="utf-8") for p in sorted(d.iterdir()) if p.is_file()}


def read_ref(root: Path, ref: str) -> dict[str, str]:
    def git(*args: str) -> bytes:
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                              timeout=GIT_TIMEOUT).stdout

    git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    # -z: names come unquoted (`café.md`, not `"caf\303\251.md"`) and may hold any byte but NUL.
    entries = git("ls-tree", "-z", f"{ref}:{ADR_DIR}").split(b"\0") if _has_dir(root, ref) else []
    files = {}
    for entry in entries:
        info, _, raw_name = entry.partition(b"\t")
        parts = info.split()
        if raw_name and len(parts) >= 3 and parts[1] == b"blob":  # a subdirectory is a tree, not an ADR
            name = os.fsdecode(raw_name)
            oid = parts[2].decode("ascii")
            files[f"{ADR_DIR}/{name}"] = git("cat-file", "blob", oid).decode("utf-8", errors="replace")
    return files


def _has_dir(root: Path, ref: str) -> bool:
    listed = subprocess.run(["git", "-C", str(root), "ls-tree", "-z", "--full-tree", "-d", ref, "--", ADR_DIR],
                            check=True, capture_output=True, timeout=GIT_TIMEOUT).stdout
    for entry in listed.split(b"\0"):
        if not entry:
            continue
        info, _, raw_name = entry.partition(b"\t")
        parts = info.split()
        if raw_name == ADR_DIR.encode("utf-8") and len(parts) >= 2 and parts[1] == b"tree":
            return True
    return False


def _escape_data(s: str) -> str:
    """*s* as a workflow command's message: a newline can't end the annotation and start a command of its own."""
    return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(s: str) -> str:
    return _escape_data(s).replace(":", "%3A").replace(",", "%2C")


def _report(errors: list[str], ok: str) -> int:
    for e in errors:
        path, sep, msg = e.partition(": ")
        if sep and path.startswith(ADR_DIR):
            print(f"::error file={_escape_property(path)}::{_escape_data(msg)}")
        else:
            print(f"::error::{_escape_data(e)}")
    if not errors:
        print(ok)
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("lint", "immutable"):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, default=Path("."))
        if name == "immutable":
            p.add_argument("--base", required=True, help="the git ref to compare with, e.g. the PR's merge base")
    args = ap.parse_args(argv)
    files = read_tree(args.root)
    if args.cmd == "lint":
        if not files:
            print(f"No {ADR_DIR}/: nothing to check.")
            return 0
        n = len(records(files)[0])
        return _report(lint(files), f"{ADR_DIR}: {n} ADRs, all well formed.")
    try:
        base = read_ref(args.root, args.base)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        print(f"::error::cannot read {ADR_DIR} at {args.base}: {exc}", file=sys.stderr)
        return 2
    n = sum(1 for a in records(base)[0] if a.meta.get("status") == "accepted")
    return _report(immutable(base, files), f"{ADR_DIR}: {n} accepted ADR{'' if n == 1 else 's'} at {args.base}, none edited.")


if __name__ == "__main__":
    sys.exit(main())
