#!/usr/bin/env python3
"""Every repo on the suite map calls the suite checks, at a recent release (argus-ci#237).

SUITE.md says the shared rules are enforced by `suite-check.yml` and `suite-rules.yml`, but a repo has to call them, and
nothing in that repo can notice a caller that was never added. This reads the map's repo rows and each repo's workflows
on its default branch, and reports a repo that:

  * doesn't call `suite-check.yml`;
  * doesn't call `suite-rules.yml`, when it holds a pyproject.toml or a compose file (outside tests and fixtures);
  * pins either one more than one release behind the newest, or to a commit that is no release.

A repo this token can't read (a private one) is a warning, not a pass: the summary names it.

Usage: check_fleet.py [--suite-map FILE|URL] [--repo NAME ...]
       Needs PyYAML, $GH_TOKEN, and this repo's release tags fetched. Exit 1 on a problem, 2 when it can't tell.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

OWNER = "smk762"
SUITE_MAP = f"https://raw.githubusercontent.com/{OWNER}/argus-cortex/dev/SUITE.md"
CALLED = ("suite-check.yml", "suite-rules.yml")
MAX_BEHIND = 1
TIMEOUT = 30
MAX_BYTES = 20_000_000  # GitHub caps a tree reply at 7 MB
_ROW = re.compile(r"^\| \*\*([A-Za-z0-9._-]+)\*\* \|")
_USES = re.compile(rf"(?:{OWNER}/argus-ci/|\./)\.github/workflows/([\w.-]+)(?:@(\S+))?")
_RELEASE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
_NOT_ITS_OWN = {"tests", "test", "fixtures", "node_modules", "template"}


_REPOS_HEADING = re.compile(r"^## Repos[ \t]*$", re.M)
_NEXT_HEADING = re.compile(r"^## ", re.M)


def repos(suite_map: str) -> list[str]:
    """The names in the map's "## Repos" table, in order."""
    m = _REPOS_HEADING.search(suite_map)
    if m is None:
        raise ValueError('suite map has no "## Repos" section')
    rest = suite_map[m.end():]
    end = _NEXT_HEADING.search(rest)
    section = rest[:end.start()] if end else rest
    return [row.group(1) for line in section.splitlines() if (row := _ROW.match(line))]


def calls(workflows: dict[str, str]) -> dict[str, set[str]]:
    """The argus-ci workflows that *workflows* (name to text) call, each with the refs used ("" for a local call)."""
    found: dict[str, set[str]] = {}
    for name, text in workflows.items():
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(f"{name} is not YAML: {exc}") from exc
        if not isinstance(doc, dict) or "jobs" not in doc or (doc["jobs"] is not None and not isinstance(doc["jobs"], dict)):
            raise ValueError(f"{name}: not a workflow mapping with a `jobs` mapping")
        jobs = doc["jobs"] or {}
        for job in jobs.values():
            m = _USES.fullmatch(str(job.get("uses", ""))) if isinstance(job, dict) else None
            if m:
                found.setdefault(m.group(1), set()).add(m.group(2) or "")
    return found


def needs_rules(paths: list[str]) -> bool:
    own = [p for p in paths if not _NOT_ITS_OWN & set(p.split("/")[:-1])]
    return any(p.rsplit("/", 1)[-1] == "pyproject.toml" or re.search(r"(^|/)[^/]*compose[^/]*\.ya?ml$", p) for p in own
               if not p.startswith(".github/"))


def problems(paths: list[str], workflows: dict[str, str], releases: list[tuple[str, str]]) -> list[str]:
    """What is wrong with one repo. *releases* is (tag, commit), oldest first."""
    used = calls(workflows)
    wanted = CALLED if needs_rules(paths) else CALLED[:1]
    out = [f"doesn't call {name}" for name in wanted if name not in used]
    commits = [sha for _, sha in releases]
    for name in CALLED:
        for ref in sorted(used.get(name, set()) - {""}):
            if ref not in commits:
                out.append(f"pins {name} to `{ref[:12]}`, which is no argus-ci release")
            elif (behind := len(commits) - 1 - commits.index(ref)) > MAX_BEHIND:
                out.append(f"pins {name} at {releases[commits.index(ref)][0]}, {behind} releases behind {releases[-1][0]}")
    return out


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        parsed = urllib.parse.urlsplit(target)
        if parsed.scheme != "https":
            raise ValueError(f"redirect target {target} is not https")
        redirected = super().redirect_request(req, fp, code, msg, headers, target)
        if redirected is not None and parsed.netloc.lower() != "api.github.com":
            redirected.remove_header("Authorization")
        return redirected


def _https_opener() -> urllib.request.OpenerDirector:
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.HTTPSHandler(),
        _SafeRedirectHandler(),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.UnknownHandler(),
    ):
        opener.add_handler(handler)
    return opener


def _fetch(url: str) -> bytes:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https":
        raise ValueError(f"{url} is not https")
    headers = {"User-Agent": "argus-ci-fleet-check", "Accept": "application/vnd.github.raw+json"}
    if parsed.netloc.lower() == "api.github.com" and (token := os.environ.get("GH_TOKEN")):
        headers["Authorization"] = f"Bearer {token}"
    with _https_opener().open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as reply:
        data = reply.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"{url} is over {MAX_BYTES} bytes")
    return data


def read_repo(name: str) -> tuple[list[str], dict[str, str]] | None:
    """(every path, workflow name to text) on the default branch; None when this token can't see the repo."""
    api = f"https://api.github.com/repos/{OWNER}/{urllib.parse.quote(name)}"
    try:
        tree = json.loads(_fetch(f"{api}/git/trees/HEAD?recursive=1"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # GitHub answers 404, not 403, for a private repo
            return None
        raise
    if tree.get("truncated"):
        raise ValueError(f"{name}: GitHub truncated its file list")
    paths = [e["path"] for e in tree["tree"] if e["type"] == "blob"]
    flows = [p for p in paths if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", p)]
    return paths, {p: _fetch(f"{api}/contents/{urllib.parse.quote(p)}").decode("utf-8") for p in flows}


def release_tags() -> list[tuple[str, str]]:
    r = subprocess.run(["git", "for-each-ref", "--format=%(refname) %(*objectname) %(objectname)", "refs/tags/v*"],
                       capture_output=True, text=True, check=True, timeout=TIMEOUT)
    found = []
    for line in r.stdout.splitlines():
        ref, *shas = line.split()
        tag = ref.removeprefix("refs/tags/")  # git's short name is `tags/v1.2.0` beside a branch of that name
        if m := _RELEASE.fullmatch(tag):
            found.append((tuple(map(int, m.groups())), tag, shas[0]))  # a signed tag's commit, else the tag's own
    return [(tag, sha) for _, tag, sha in sorted(found)]


def _check(name: str, releases: list[tuple[str, str]]) -> tuple[str, list[str] | None]:
    seen = read_repo(name)
    return name, None if seen is None else problems(*seen, releases)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Every repo on the suite map calls the suite checks")
    ap.add_argument("--suite-map", default=SUITE_MAP)
    ap.add_argument("--repo", action="append", help="only this repo (repeatable)")
    a = ap.parse_args(argv)
    try:
        local = not a.suite_map.startswith("https://")
        text = Path(a.suite_map).read_text(encoding="utf-8") if local else _fetch(a.suite_map).decode("utf-8")
        names, releases = a.repo or repos(text), release_tags()
        if not names or not releases:
            print(f"::error::read {len(names)} repo row(s) and {len(releases)} release tag(s); expected both")
            return 2
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda n: _check(n, releases), names))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"::error::{type(exc).__name__}: {exc}")
        return 2
    unread = [n for n, found in results if found is None]
    broken = {n: found for n, found in results if found}
    for name, found in broken.items():
        for problem in found:
            print(f"::error::{name}: {problem}")
    checked = len(results) - len(unread)
    if unread:
        level = "error" if checked == 0 else "warning"
        print(f"::{level}::Not checked, this token can't read: {', '.join(unread)}")
    print(f"{checked} repo(s) checked, {len(broken)} with problems")
    if checked == 0:
        return 2
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
