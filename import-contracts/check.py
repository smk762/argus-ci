#!/usr/bin/env python3
"""Import contracts for .github/workflows/import-contracts.yml.

A repo opts in by committing ``.importlinter``. ``lint`` runs import-linter
(``lint-imports``) on it. ``include_external_packages = True`` is what makes that
work without installing the package's dependencies: the imports are still seen,
and a contract may forbid one. The package itself is found on ``PYTHONPATH``
(``src/`` when that directory exists, then the repo root), not by installing it.

``ratchet`` compares ``ignore_imports`` with the base branch. The head's set must
be a subset: lines may be removed or reworded only as the same import, never added.
No ``.importlinter`` on the base is first adoption, and the lines may start there.
Same rule as the suite-rules baseline: it only shrinks after that.

  check.py lint    [--root DIR]
  check.py ratchet [--root DIR] --base REF
  check.py check   [--root DIR] [--base REF]    lint, and on a PR the ratchet too

The import-linter pin is ``IMPORT_LINTER`` below. Both the tests and the workflow
run this script, so they share it. Exit 0 when the contracts hold, 1 when one is
broken or the baseline grew, 2 on a usage, parse or git error.
"""
from __future__ import annotations

import argparse
import configparser
import os
import shutil
import subprocess
import sys
from pathlib import Path

IMPORT_LINTER = "2.17"
CONFIG = ".importlinter"
LINT_TIMEOUT = 600
GIT_TIMEOUT = 60


def normalize_ignore(line: str) -> str:
    """One ``ignore_imports`` entry: comments and extra space do not make it a new line."""
    line = line.split("#", 1)[0].strip()
    if not line:
        return ""
    parts = [" ".join(part.split()) for part in line.split("->")]
    return " -> ".join(parts)


def ignore_imports(text: str) -> set[str]:
    """Every ``ignore_imports`` entry in an ``.importlinter`` file."""
    parsed = configparser.ConfigParser(interpolation=None)
    try:
        parsed.read_string(text)
    except configparser.Error as exc:
        raise ValueError(f".importlinter could not be parsed: {exc}") from exc
    found: set[str] = set()
    for section in parsed.sections():
        if not parsed.has_option(section, "ignore_imports"):
            continue
        for line in parsed.get(section, "ignore_imports").splitlines():
            item = normalize_ignore(line)
            if item:
                found.add(item)
    return found


def added(head: set[str], base: set[str] | None) -> list[str]:
    """Ignore lines on the head that the base does not have. ``None`` is first adoption."""
    if base is None:
        return []
    return sorted(head - base)


def _pythonpath(root: Path) -> str:
    parts: list[str] = []
    src = root / "src"
    if src.is_dir():
        parts.append(str(src.resolve()))
    parts.append(str(root.resolve()))
    old = os.environ.get("PYTHONPATH")
    if old:
        parts.append(old)
    return os.pathsep.join(parts)


def _installed_version(exe: str) -> str:
    """The version ``lint-imports --version`` reports (``import-linter 2.17``), or "" when it reports none."""
    try:
        found = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    words = found.stdout.split()
    return words[-1] if found.returncode == 0 and words else ""


def _lint_argv(config: Path) -> list[str]:
    pinned = f"import-linter=={IMPORT_LINTER}"
    if shutil.which("uvx"):
        return ["uvx", "--from", pinned, "lint-imports", str(config)]
    exe = shutil.which("lint-imports")
    if exe:
        # Another version may read the contracts differently: only the pinned one may stand in for uvx.
        version = _installed_version(exe)
        if version == IMPORT_LINTER:
            return [exe, str(config)]
        raise ValueError(f"lint-imports on PATH is {version or 'an unknown version'}, not {IMPORT_LINTER}, "
                         f"and uvx is not available to run {pinned}")
    raise ValueError(f"lint-imports is not on PATH and uvx is not available to run {pinned}")


def lint(root: Path) -> int:
    config = root / CONFIG
    if not config.is_file():
        print("No .importlinter: import contracts are opt-in.")
        return 0
    env = os.environ.copy()
    env["PYTHONPATH"] = _pythonpath(root)
    try:
        argv = _lint_argv(config.resolve())
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        result = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", check=False, timeout=LINT_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        print(f"error: lint-imports timed out after {exc.timeout}s", file=sys.stderr)
        return 2
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, end="" if result.stderr.endswith("\n") else "\n", file=sys.stderr)
    if result.returncode == 0:
        return 0
    return 1 if result.returncode == 1 else result.returncode


def _ref(ref: str) -> None:
    if not ref or ref.startswith("-") or "\n" in ref or "\x00" in ref:
        raise ValueError(f"ref {ref!r} is not a revision")


def file_at(root: Path, ref: str, path: str) -> str | None:
    """The file at ``ref``, or None when ``ref`` exists and the file does not.

    A ref that does not resolve is an error: skipping the ratchet would let the
    baseline grow whenever the fetch failed.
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
    head_path = root / CONFIG
    try:
        head = ignore_imports(head_path.read_text(encoding="utf-8")) if head_path.is_file() else set()
        base_text = file_at(root, base, CONFIG)
        base_ignores = None if base_text is None else ignore_imports(base_text)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if base_ignores is None:
        print(f"No .importlinter on {base}: first adoption, ignore_imports is not ratcheted.")
        return 0
    extra = added(head, base_ignores)
    if not extra:
        print(f"ignore_imports did not grow compared with {base}.")
        return 0
    print(f"ignore_imports grew by {len(extra)} line(s) compared with {base}:", file=sys.stderr)
    for line in extra:
        print(f"  {line}", file=sys.stderr)
    print("Delete the new line, or fix the import. The baseline only shrinks.", file=sys.stderr)
    return 1


def check(root: Path, base: str) -> int:
    """Lint, then the ratchet when ``base`` is set and the repo has opted in."""
    code = lint(root)
    if code == 2 or not base or not (root / CONFIG).is_file():
        return code
    ratcheted = ratchet(root, base)
    if code == 0:
        return ratcheted
    if ratcheted == 0:
        return code
    return max(code, ratcheted)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("lint", "ratchet", "check"):
        command = sub.add_parser(name)
        command.add_argument("--root", default=".")
        if name != "lint":
            command.add_argument("--base", default="", help="Base branch ref. The ratchet reads .importlinter there.")
    args = parser.parse_args(argv)
    root = Path(args.root)
    try:
        if args.cmd == "lint":
            return lint(root)
        if args.cmd == "ratchet":
            if not args.base:
                print("error: --base is required", file=sys.stderr)
                return 2
            return ratchet(root, args.base)
        return check(root, args.base)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
