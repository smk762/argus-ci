#!/usr/bin/env python3
"""Branch rules from CLAUDE.md "Branches", for .github/workflows/branch-rules.yml.

  check.py pr-base --base REF --head REF
        A pull request into main must come from this repo's dev (the release PR).
        A fork's branch named dev is not this repo's dev: pass it as ``owner/repo:dev``.

  check.py main-tree [--repo DIR] [--dev REF] [--main REF]
        main's tree matches dev at their merge base. A fast-forward release and a release
        merge commit (one commit on main, the same tree) both pass. A hotfix on main,
        or a release merge that carried a main-only change, does not. Comparing the tips
        would fail whenever dev has unreleased work.

  check.py no-main-ancestry [--repo DIR] [--head REF] [--dev REF] [--main REF] [--pr-base REF --pr-head REF]
        The branch does not carry a commit that is reachable from main and not from dev.
        Cutting a branch from main, or merging main into it, after a release merge brings
        that merge commit along. A cherry-pick of the same change is a new commit and is
        not ancestry; main-tree is what catches a change that landed only on main.
        The back-merge PR (this repo's main into dev) passes: its head is the release merge, so
        it carries that commit by definition. It is known by its branch names, not its SHA: a
        branch just cut from main has the same SHA. A fork's main is ``owner/repo:main``.

Shallow clones (Actions' default fetch-depth, or ``git clone --depth 1``) graft missing
parents. ``git rev-list main ^dev`` then lists commits that full history shows are on both
branches, and ``git merge-base`` reports no common ancestor. Those are phantom commits.
This refuses to judge ancestry until the history of the refs is complete: it
``git fetch --unshallow`` from origin when it can, and exits 2 rather than report a
phantom when it cannot.

Exit 0 when the rule holds, 1 when it is broken, 2 on a usage or git error.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

RELEASE_BASE = "main"
RELEASE_HEAD = "dev"
GIT_TIMEOUT = 60

_SHALLOW = (
    "history is shallow, so a missing parent link invents commits that look main-only "
    "(phantom commits). Check out with fetch-depth: 0, or run git fetch --unshallow."
)


def check_pr_base(base: str, head: str) -> str | None:
    """The problem with a PR from ``head`` into ``base``, or None when it is allowed."""
    if base == RELEASE_BASE and head != RELEASE_HEAD:
        return (f"PR from {head!r} into {RELEASE_BASE!r}: only the release PR from {RELEASE_HEAD!r} "
                f"may target {RELEASE_BASE!r}. Retarget it to {RELEASE_HEAD!r}.")
    return None


def is_back_merge(base: str, head: str) -> bool:
    """Whether a PR from ``head`` into ``base`` is this repo's main going back into dev."""
    return base == RELEASE_HEAD and head == RELEASE_BASE


def _git(repo: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False, timeout=GIT_TIMEOUT)


def _ref(ref: str) -> None:
    if not ref or ref.startswith("-") or "\n" in ref or "\x00" in ref:
        raise ValueError(f"ref {ref!r} is not a revision")


def _resolves(repo: str, ref: str) -> bool:
    _ref(ref)
    return _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0


def _git_dir(repo: str) -> Path:
    found = _git(repo, "rev-parse", "--absolute-git-dir")
    if found.returncode != 0:
        raise ValueError(found.stderr.strip() or f"{repo} is not a git repository")
    return Path(found.stdout.strip())


def _shallow_boundaries(repo: str) -> set[str]:
    path = _git_dir(repo) / "shallow"
    if not path.is_file():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def _is_ancestor(repo: str, commit: str, ref: str) -> bool:
    """Whether ``commit`` is an ancestor of ``ref``. A git error (exit 128: a ref that doesn't resolve, a missing
    object) raises: read as "not an ancestor" it would pass a check that never ran."""
    found = _git(repo, "merge-base", "--is-ancestor", commit, ref)
    if found.returncode in (0, 1):
        return found.returncode == 0
    detail = found.stderr.strip() or f"exit {found.returncode}"
    raise ValueError(f"cannot tell whether {commit} is an ancestor of {ref}: {detail}")


def _history_complete(repo: str, ref: str) -> bool:
    """False when a shallow boundary is still an ancestor of ``ref`` (the walk was cut)."""
    for boundary in _shallow_boundaries(repo):
        if _is_ancestor(repo, boundary, ref):
            return False
    return True


def _ready(repo: str, refs: list[str]) -> bool:
    return all(_resolves(repo, ref) and _history_complete(repo, ref) for ref in refs)


def ensure_ancestry(repo: str, refs: list[str]) -> None:
    """Fetch until ``refs`` have real parent links, so ancestry cannot invent commits.

    A depth-1 clone of a fast-forward (main behind dev) makes ``rev-list main ^dev`` list
    main's tip. A depth-1 clone of a branch cut from main hides the release merge, so the
    same question misses a commit the branch really carries. Both go away once the clone
    is not shallow and both branch tips are present.
    """
    if _ready(repo, refs):
        return
    if "origin" not in _git(repo, "remote").stdout.split():
        raise ValueError(_SHALLOW)
    specs: list[str] = []
    for ref in refs:
        if ref.startswith("origin/"):
            name = ref[len("origin/"):]
            _ref(name)
            specs.append(f"+refs/heads/{name}:refs/remotes/origin/{name}")
    cmd = ["fetch", "origin"]
    if _shallow_boundaries(repo):
        cmd.append("--unshallow")
    cmd.extend(dict.fromkeys(specs))
    fetched = _git(repo, *cmd)
    if fetched.returncode != 0:
        detail = fetched.stderr.strip() or fetched.stdout.strip()
        raise ValueError(f"could not fetch history from origin: {detail}")
    missing = [ref for ref in refs if not _resolves(repo, ref) or not _history_complete(repo, ref)]
    if missing:
        raise ValueError(f"{_SHALLOW} Still incomplete: {', '.join(missing)}.")


def check_main_tree(repo: str, dev: str, main: str) -> str | None:
    """The problem with ``main`` relative to ``dev``, or None when main is not ahead of dev."""
    ensure_ancestry(repo, [dev, main])
    for ref in (dev, main):
        if not _resolves(repo, ref):
            raise ValueError(f"cannot resolve {ref!r} in {repo}")
    base = _git(repo, "merge-base", dev, main)
    if base.returncode != 0:
        return f"{main} and {dev} share no history"
    base_sha = base.stdout.strip()
    diff = _git(repo, "diff", "--stat", base_sha, main, "--")
    if diff.returncode != 0:
        raise ValueError(diff.stderr.strip() or "git diff failed")
    if not diff.stdout.strip():
        return None
    extra = _git(repo, "log", "--oneline", "--no-decorate", f"{dev}..{main}").stdout.strip()
    return (f"{main} is ahead of {dev}: its tree differs from their merge base {base_sha[:12]}.\n"
            f"{diff.stdout.rstrip()}\nCommits on {main} that {dev} lacks:\n{extra or '(none)'}\n"
            f"Land the change on {dev} and release it; never commit to {main} directly.")


def _carried(repo: str, head: str, dev: str, main: str) -> list[str]:
    """Commits reachable from both ``head`` and ``main``, and not from ``dev``."""
    only = _git(repo, "rev-list", main, f"^{dev}")
    if only.returncode != 0:
        raise ValueError(only.stderr.strip() or f"cannot list commits on {main} that {dev} lacks")
    carried = []
    for sha in only.stdout.split():
        if _is_ancestor(repo, sha, head):
            carried.append(sha)
    return carried


def check_no_main_ancestry(repo: str, head: str, dev: str, main: str) -> str | None:
    """The problem with ``head`` carrying main-only commits, or None when it does not."""
    ensure_ancestry(repo, [head, dev, main])
    for ref in (head, dev, main):
        if not _resolves(repo, ref):
            raise ValueError(f"cannot resolve {ref!r} in {repo}")
    carried = _carried(repo, head, dev, main)
    if not carried:
        return None
    shown = carried[:30]
    log = _git(repo, "log", "--oneline", "--no-decorate", "--no-walk", *shown)
    if log.returncode != 0:
        raise ValueError(log.stderr.strip() or "git log failed")
    more = f"\n... and {len(carried) - len(shown)} more" if len(carried) > len(shown) else ""
    return (f"{head} carries {len(carried)} commit(s) that are on {main} and not on {dev}:\n"
            f"{log.stdout.rstrip()}{more}\n"
            f"Cut the branch from {dev}. Merging {main} into it brings those commits along; "
            f"merge {dev} instead.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("pr-base", help="a PR into main must come from dev")
    pr.add_argument("--base", required=True)
    pr.add_argument("--head", required=True)
    tree = sub.add_parser("main-tree", help="main's tree must not be ahead of dev")
    tree.add_argument("--repo", default=".")
    tree.add_argument("--dev", default="origin/dev")
    tree.add_argument("--main", default="origin/main")
    anc = sub.add_parser("no-main-ancestry", help="a branch must not carry commits that are only on main")
    anc.add_argument("--repo", default=".")
    anc.add_argument("--head", default="HEAD")
    anc.add_argument("--dev", default="origin/dev")
    anc.add_argument("--main", default="origin/main")
    anc.add_argument("--pr-base", default="", help="the pull request's base branch")
    anc.add_argument("--pr-head", default="", help="the pull request's head branch; a fork's is owner/repo:branch")
    args = parser.parse_args(argv)

    try:
        if args.cmd == "pr-base":
            problem = check_pr_base(args.base, args.head)
            ok = f"PR {args.head} -> {args.base} is allowed"
        elif args.cmd == "main-tree":
            problem = check_main_tree(args.repo, args.dev, args.main)
            ok = f"{args.main} is not ahead of {args.dev}"
        elif is_back_merge(args.pr_base, args.pr_head):
            problem = None
            ok = f"PR {args.pr_head} -> {args.pr_base} is the back-merge: main-tree checks what it brings"
        else:
            problem = check_no_main_ancestry(args.repo, args.head, args.dev, args.main)
            ok = f"{args.head} carries no commit that is on {args.main} and not on {args.dev}"
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if problem:
        print(problem, file=sys.stderr)
        return 1
    print(ok)
    return 0


if __name__ == "__main__":
    sys.exit(main())
