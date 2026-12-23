#!/usr/bin/env python3
"""The type check for python-ci.yml's ``typecheck`` input.

``lint`` runs mypy (``MYPY`` below) with the Python that runs this script, so it sees the
packages installed in the caller's test env. mypy reads the repo's own config (``[tool.mypy]``
in pyproject.toml, ``mypy.ini`` or ``setup.cfg``), so a plain ``mypy src/`` there shows the same
errors. A file with an error must be listed in ``.typecheck-baseline.txt``, and a listed file
that now passes (or no longer exists) must leave it, so the list only shrinks. The baseline is
one repo-relative path per line, as mypy prints it; ``#`` starts a comment.

``ratchet`` compares the baseline with the base branch: the head's entries must be a subset.
No baseline on the base is first adoption, and the entries may start there. Same rule as the
suite-rules baseline and import-contracts' ignore_imports.

  check.py pin                                   the mypy requirement, for the workflow's install
  check.py lint    [--root DIR] [paths ...]      default path: src/
  check.py ratchet [--root DIR] --base REF
  check.py check   [--root DIR] [--base REF] [paths ...]    lint, and on a PR the ratchet too

``check`` with no ``--base`` (a push: nothing to compare with) says that it skipped the ratchet. An
empty ``--base`` is a usage error: a caller's variable that expanded to nothing is not a push.

Exit 0 when the check holds, 1 on a type error outside the baseline, a stale baseline entry or a
grown baseline, 2 on a usage, mypy or git error.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

MYPY = "2.4.1"
BASELINE = ".typecheck-baseline.txt"
DEFAULT_PATHS = ["src/"]
MYPY_TIMEOUT = 600
GIT_TIMEOUT = 60


def normalize(path: str) -> str:
    """A path as the baseline keeps it: posix, repo-relative, no leading ``./``."""
    path = path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def parse_baseline(text: str) -> set[str]:
    entries = set()
    for line in text.splitlines():
        entry = normalize(line.split("#", 1)[0])
        if entry:
            entries.add(entry)
    return entries


_DIAG = re.compile(r"^(?P<path>.+?):\d+(?::\d+)*:\s*(?P<kind>error|note|warning):")
_SUMMARY = re.compile(r"^(?:Success: no issues found\b|Found \d+ errors? in \d+ files?\b)")


def errors_by_file(output: str) -> dict[str, list[str]]:
    """mypy's ``path:line[:col]: error: ...`` lines, by file. A note or warning is not an error.

    Any non-empty line that is neither a file-scoped diagnostic nor a mypy summary raises: it
    means mypy did not check the tree (config/CLI error or unexpected output), and passing would
    be failing open.
    """
    found: dict[str, list[str]] = defaultdict(list)
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _SUMMARY.match(stripped):
            continue
        m = _DIAG.match(line)
        if m is None:
            raise ValueError(f"mypy did not check the tree: {line}")
        if m.group("kind") == "error":
            found[normalize(m.group("path"))].append(line)
    return dict(found)


def run_mypy(root: Path, paths: list[str]) -> tuple[int, str]:
    argv = [sys.executable, "-m", "mypy", "--no-error-summary", "--show-error-codes", "--no-pretty",
            "--no-color-output", *paths]
    try:
        done = subprocess.run(argv, cwd=root, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, timeout=MYPY_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"cannot run mypy: {exc}") from exc
    # Checked first: `python -m mypy` with no mypy exits 1, the same code as "type errors found".
    if "No module named mypy" in done.stderr:
        raise ValueError(f"mypy is not installed for {sys.executable}: pip install mypy=={MYPY}")
    if done.returncode not in (0, 1) or (done.returncode == 1 and not done.stdout.strip()):
        raise ValueError(f"mypy exited {done.returncode}:\n{done.stdout}{done.stderr}".rstrip())
    return done.returncode, done.stdout


def judge(errors: dict[str, list[str]], baseline: set[str]) -> tuple[list[str], list[str]]:
    """(error lines in files outside the baseline, baseline entries with no error now)."""
    new = [line for path, lines in sorted(errors.items()) if path not in baseline for line in lines]
    stale = sorted(baseline - errors.keys())
    return new, stale


def lint(root: Path, paths: list[str]) -> int:
    resolved_root = root.resolve()
    for p in paths:
        target = (resolved_root / p).resolve()
        if not target.is_relative_to(resolved_root):
            print(f"error: {p} escapes {root}; set typecheck-paths within the repository", file=sys.stderr)
            return 2
        if not target.exists():
            print(f"error: {p} does not exist under {root}; set typecheck-paths", file=sys.stderr)
            return 2
    base_file = root / BASELINE
    baseline = parse_baseline(base_file.read_text(encoding="utf-8")) if base_file.is_file() else set()
    code, output = run_mypy(root, paths)
    errors = errors_by_file(output)
    if code and not errors:
        raise ValueError(f"mypy exited {code} but reported no type error:\n{output}".rstrip())
    new, stale = judge(errors, baseline)
    if new:
        print(f"Type errors in {len({ln.split(':', 1)[0] for ln in new})} file(s) outside {BASELINE}:")
        for line in new:
            print(f"::error::{line}")
        print(f"Fix them. Don't add the file to {BASELINE}: it only shrinks.")
    if stale:
        print(f"These {BASELINE} entries now type-check: remove them so they stay clean:")
        for path in stale:
            print(f"::error::{BASELINE}: {path} has no type error now")
    if new or stale:
        return 1
    known = len(errors)
    print(f"mypy {MYPY}: no type error outside {BASELINE}" + (f" ({known} file(s) still listed)." if known else "."))
    return 0


def _ref(ref: str) -> None:
    if not ref or ref.startswith("-") or "\n" in ref or "\x00" in ref:
        raise ValueError(f"ref {ref!r} is not a revision")


def file_at(root: Path, ref: str, path: str) -> str | None:
    """The file at ``ref``, or None when ``ref`` exists and the file does not.

    A ref that does not resolve is an error: skipping the ratchet would let the baseline grow
    whenever the fetch failed.
    """
    _ref(ref)
    show = subprocess.run(["git", "-C", str(root), "show", f"{ref}:{path}"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False, timeout=GIT_TIMEOUT)
    if show.returncode == 0:
        return show.stdout
    resolved = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
                              capture_output=True, check=False, timeout=GIT_TIMEOUT)
    if resolved.returncode != 0:
        raise ValueError(f"cannot resolve {ref!r} in {root}")
    return None


def ratchet(root: Path, base: str) -> int:
    head_file = root / BASELINE
    head = parse_baseline(head_file.read_text(encoding="utf-8")) if head_file.is_file() else set()
    base_text = file_at(root, base, BASELINE)
    if base_text is None:
        print(f"No {BASELINE} on {base}: first adoption, the baseline is not ratcheted.")
        return 0
    extra = sorted(head - parse_baseline(base_text))
    if not extra:
        print(f"{BASELINE} did not grow compared with {base}.")
        return 0
    print(f"{BASELINE} grew by {len(extra)} entr{'y' if len(extra) == 1 else 'ies'} compared with {base}:")
    for path in extra:
        print(f"::error::{BASELINE}: {path} was added")
    print("Fix the type errors instead. The baseline only shrinks.")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pin")
    for name in ("lint", "ratchet", "check"):
        command = sub.add_parser(name)
        command.add_argument("--root", default=".")
        if name != "lint":
            command.add_argument("--base", default=None, help=f"Base branch ref. The ratchet reads {BASELINE} there.")
        if name != "ratchet":
            command.add_argument("paths", nargs="*", help="What mypy checks (default: src/).")
    args = parser.parse_args(argv)
    if args.cmd == "pin":
        print(f"mypy=={MYPY}")
        return 0
    root = Path(args.root)
    try:
        if args.cmd == "ratchet":
            if not args.base:
                print("error: --base is required", file=sys.stderr)
                return 2
            return ratchet(root, args.base)
        if args.cmd == "check" and args.base == "":
            print("error: --base is empty; name the base ref, or leave --base out to skip the ratchet", file=sys.stderr)
            return 2
        paths = args.paths or DEFAULT_PATHS
        code = lint(root, paths)
        if args.cmd == "lint" or code == 2:
            return code
        if args.base is None:
            print(f"::notice::No --base: the {BASELINE} ratchet did not run, only the type check.")
            return code
        return max(code, ratchet(root, args.base))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
