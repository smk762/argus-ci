#!/usr/bin/env python3
"""Fails when a commit this change adds holds what gitleaks reads as a secret.

  check.py [--root DIR]

Only new commits are scanned, so what a repo's history already holds never blocks a change:

  * on a pull request (BASE_REF set): the commits neither the base branch nor the default branch has. A release pull
    request, whose commits are all on the default branch, has none;
  * on a push: the commits since EVENT_BEFORE, or since the default branch when that is missing, zero or gone. On any
    branch but the default, commits the default branch has are left out too.

Every new commit is read, not only the final tree: a secret added in one commit and removed in the next is published
all the same. A change made only in a merge commit is not read (git prints no patch for one).

A hit is dropped only when its whole value is the sha256 of a file in the same commit. Vendoring manifests and docs
pins are full of those, and the hash of a committed file can't be a secret. Any other hit fails the job, including a
64-digit hex value that matches no file. For a false alarm, put `gitleaks:allow` and the reason in a comment on the
line, or, in a file that takes no comments, add the fingerprint the check prints to `.gitleaksignore`.

The value of a hit is never printed: a public repo's CI log is public. gitleaks is downloaded at a pinned version and
checked by sha256, unless GITLEAKS names a binary. Anything that stops the scan fails the job. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

VERSION = "8.30.1"
SHA256 = "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"  # linux x64, from the release's checksums
URL = f"https://github.com/gitleaks/gitleaks/releases/download/v{VERSION}/gitleaks_{VERSION}_linux_x64.tar.gz"
MAX_DOWNLOAD = 64 * 1024 * 1024
CONFIG = Path(__file__).resolve().with_name("gitleaks.toml")
GIT_TIMEOUT = 120
SCAN_TIMEOUT = 600
LEAKS = 3  # gitleaks' exit code for hits; its default, 1, is also what it exits with on an error
_SHA256 = re.compile(r"[0-9a-f]{64}")
_ZERO = re.compile(r"0+")


class ScanError(Exception):
    """The scan could not run, so nothing is known about the commits."""


def _git(root: Path, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, input=stdin, timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise ScanError(f"git {args[0]} timed out after {GIT_TIMEOUT}s") from exc


def _commit(root: Path, ref: str) -> str:
    """The commit *ref* names, or "" when it doesn't resolve."""
    r = _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
    return r.stdout.decode().strip() if r.returncode == 0 else ""


def new_commits(root: Path, *, base_ref: str, before: str, ref_name: str, default_branch: str) -> list[str]:
    """``git log`` arguments for the commits this change adds (see the module docstring)."""
    head = _commit(root, "HEAD")
    default = _commit(root, f"origin/{default_branch}")
    if not head:
        raise ScanError("HEAD does not resolve")
    exclude: list[str] = []
    if base_ref:
        base = _commit(root, f"origin/{base_ref}")
        if not base:
            raise ScanError(f"origin/{base_ref} does not resolve: the checkout needs fetch-depth: 0")
        exclude = [base, default]
    else:
        start = ""
        if before and not _ZERO.fullmatch(before):
            start = _commit(root, before)
            if not start:  # a force push leaves the previous commit on no branch, so the checkout lacks it
                _git(root, "fetch", "--quiet", "--no-tags", "origin", "--", before)
                start = _commit(root, before)
        if start:
            exclude = [start] if ref_name == default_branch else [start, default]
        elif default and default != head:
            exclude = [default]
        else:
            # The default branch itself with no usable start: its newest commit, never "nothing to scan".
            return ["-1", head]
    return [head, *(f"^{sha}" for sha in dict.fromkeys(exclude) if sha)]


def install(into: Path) -> Path:
    """The pinned gitleaks binary, downloaded into *into*."""
    data, error = b"", ""
    for attempt in range(3):
        try:
            with urllib.request.urlopen(URL, timeout=60) as response:
                data = response.read(MAX_DOWNLOAD + 1)
            break
        except OSError as exc:
            error = str(exc)
            time.sleep(2 * (attempt + 1))
    else:
        raise ScanError(f"could not download gitleaks {VERSION}: {error}")
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ScanError(f"gitleaks {VERSION}: the download does not match its pinned sha256")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        member = tar.extractfile("gitleaks")
        if member is None:
            raise ScanError("the gitleaks archive holds no gitleaks file")
        binary = into / "gitleaks"
        binary.write_bytes(member.read(MAX_DOWNLOAD))  # nosemgrep: unbounded-read capped, and the archive matched its sha256
    binary.chmod(0o755)
    return binary


def scan(root: Path, gitleaks: str, log_args: list[str], work: Path) -> list[dict]:
    """gitleaks' hits in the commits *log_args* selects."""
    report = work / "report.json"
    cmd = [gitleaks, "git", "--no-banner", "--log-level", "error", "--exit-code", str(LEAKS), "--config", str(CONFIG),
           "--gitleaks-ignore-path", str(root), "--report-format", "json", "--report-path", str(report),
           f"--log-opts={' '.join(log_args)}", str(root)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=SCAN_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise ScanError(f"gitleaks timed out after {SCAN_TIMEOUT}s") from exc
    except OSError as exc:
        raise ScanError(f"gitleaks did not start: {exc}") from exc
    if r.returncode not in (0, LEAKS):
        raise ScanError(f"gitleaks exited {r.returncode}")  # its output may quote a line of the repo
    try:
        hits = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScanError("gitleaks left no readable report") from exc
    if not isinstance(hits, list) or bool(hits) != (r.returncode == LEAKS):
        raise ScanError("gitleaks' report does not match its exit code")
    return hits


def file_hashes(root: Path, commit: str) -> set[str]:
    """The sha256 of every file in *commit*."""
    tree = _git(root, "ls-tree", "-r", "-z", commit)
    if tree.returncode != 0:
        raise ScanError(f"could not list the files of {commit[:12]}")
    blobs = {e.split(b"\t", 1)[0].split()[2] for e in tree.stdout.split(b"\0") if e and e.split()[1] == b"blob"}
    out = _git(root, "cat-file", "--batch", stdin=b"".join(b + b"\n" for b in blobs))
    if out.returncode != 0:
        raise ScanError(f"could not read the files of {commit[:12]}")
    hashes, at, data = set(), 0, out.stdout
    while at < len(data):
        end = data.index(b"\n", at)
        size = int(data[at:end].split()[2])
        hashes.add(hashlib.sha256(data[end + 1:end + 1 + size]).hexdigest())
        at = end + 1 + size + 1
    return hashes


def is_checksum(root: Path, hit: dict, cache: dict[str, set[str]]) -> bool:
    """The hit's whole value is the sha256 of a file in the commit that added it."""
    value, commit = str(hit.get("Secret") or ""), str(hit.get("Commit") or "")
    if not _SHA256.fullmatch(value) or not commit:
        return False
    if commit not in cache:
        cache[commit] = file_hashes(root, commit)
    return value in cache[commit]


def _escape(text: str, *, prop: bool = False) -> str:
    """*text* as GitHub's workflow commands take it: a file name can't start a command of its own."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if prop else text


def report(hit: dict) -> str:
    """One hit as an error annotation, without its value."""
    path, line = str(hit.get("File") or "?"), int(hit.get("StartLine") or 0)
    message = (f"possible secret ({hit.get('RuleID')}) in {path}, added in {str(hit.get('Commit'))[:12]}. "
               f"Fingerprint: {hit.get('Fingerprint')}")
    return f"::error file={_escape(path, prop=True)},line={line}::{_escape(message)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan the commits a change adds for secrets.")
    parser.add_argument("--root", default=".")
    root = Path(parser.parse_args(argv).root).resolve()
    env = os.environ
    try:
        log_args = new_commits(root, base_ref=env.get("BASE_REF", ""), before=env.get("EVENT_BEFORE", ""),
                               ref_name=env.get("REF_NAME", ""), default_branch=env.get("DEFAULT_BRANCH") or "dev")
        count = _git(root, "rev-list", "--count", *log_args)
        if count.returncode != 0:
            raise ScanError("could not list the new commits")
        commits = int(count.stdout)
        if not commits:
            print("No new commits to scan for secrets.")
            return 0
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            hits = scan(root, env.get("GITLEAKS") or str(install(work)), log_args, work)
        cache: dict[str, set[str]] = {}
        left = [h for h in hits if not is_checksum(root, h, cache)]
    except ScanError as exc:
        print(f"::error::secret scan did not run: {_escape(str(exc))}")
        return 2
    for hit in left:
        print(report(hit))
    print(f"Scanned {commits} new commit(s): {len(left)} possible secret(s), {len(hits) - len(left)} file checksum(s) "
          "left out.")
    if left:
        print("A real secret is already public once pushed: revoke it first, then remove it. For a false alarm, put "
              "`gitleaks:allow` and the reason in a comment on the line, or add the fingerprint to .gitleaksignore.")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
