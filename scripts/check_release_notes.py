#!/usr/bin/env python3
"""The two release rules from CLAUDE.md "Releasing" that a pull request can break.

  check_release_notes.py changelog --base REF   A change to what consumers run needs a line in CHANGELOG.md, or a
                                                `no-changelog: <reason>` line in the pull request's description ($PR_BODY).
  check_release_notes.py base --current TAG     BASE in self-check.yml is the newest release of its major, so an input the
                                                last release added can't be removed unnoticed.

Exit 0 when the rule holds, 1 when it is broken, 2 when git can't tell.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath

GIT_TIMEOUT = 60
# What consumers run. A new directory a reusable workflow reads belongs here (test_check_release_notes.py checks).
CONSUMER_DIRS = (".github", "adr", "branch-rules", "import-contracts", "scripts", "secret-scan", "suite-rules", "typecheck")
_OPT_OUT = re.compile(r"^[ \t>*-]*no-changelog:[ \t]*\S", re.IGNORECASE | re.MULTILINE)
_RELEASE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def needs_notes(path: str) -> bool:
    p = PurePosixPath(path)
    is_test = p.name.startswith("test_") or any(part in ("tests", "fixtures") for part in p.parts[:-1])
    return len(p.parts) > 1 and p.parts[0] in CONSUMER_DIRS and not is_test


def changelog_problem(changed: list[str], body: str) -> str | None:
    wanting = sorted(p for p in changed if needs_notes(p))
    if not wanting or "CHANGELOG.md" in changed or _OPT_OUT.search(body):
        return None
    shown = ", ".join(wanting[:5]) + (f" and {len(wanting) - 5} more" if len(wanting) > 5 else "")
    return (f"{shown} changed and CHANGELOG.md did not. Add a line under [Unreleased], or, when no consumer can notice, "
            "a `no-changelog: <reason>` line to the pull request's description, then push a commit.")


def base_problem(current: str, tags: list[str]) -> str | None:
    """BASE's own major only: a deliberate break moves BASE to the new major's tag."""
    normalized = "v" + current.removeprefix("v")
    major = normalized.removeprefix("v").split(".")[0]
    releases = [tuple(map(int, m.groups())) for t in tags if (m := _RELEASE.fullmatch(t)) and m.group(1) == major]
    if not releases:
        return f"no v{major}.*.* release tag is fetched, so BASE {current} can't be checked"
    newest = "v" + ".".join(map(str, max(releases)))
    return None if newest == normalized else f"BASE is {current} and the newest release is {newest}: raise it in self-check.yml"


def _git(*args: str) -> list[str]:
    r = subprocess.run(["git", *args], capture_output=True, text=True, check=False, timeout=GIT_TIMEOUT)
    if r.returncode:
        raise RuntimeError(f"git {args[0]}: {r.stderr.strip()}")
    return [x for x in r.stdout.split("\0" if "-z" in args else "\n") if x]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CLAUDE.md Releasing, checked")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("changelog").add_argument("--base", required=True)
    sub.add_parser("base").add_argument("--current", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "changelog":
            changed = _git("diff", "--name-only", "--no-renames", "-z", f"{a.base}...HEAD")
            problem = changelog_problem(changed, os.environ.get("PR_BODY", ""))
        else:
            problem = base_problem(a.current, _git("tag", "--list", "v*"))
    except RuntimeError as exc:
        print(f"::error::{exc}")
        return 2
    if problem:
        print(f"::error::{problem}")
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
