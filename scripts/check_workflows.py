#!/usr/bin/env python3
"""Checks this repo's own workflows. Every consumer calls them, so a reusable workflow's
inputs and secrets are a public API.

Hygiene, for every workflow here: a top-level `permissions:` block (least privilege, inherited by
every caller of a reusable workflow) that grants no write scope, and no `pull_request_target` trigger. No `run:` script, in a workflow or
a composite action, holds a `${{ }}` expression: the value is spliced into the script as code, so an input or
`github` field reaches it through `env:` and is read as "$VAR". In every workflow and composite action, a third-party `uses:` names a full commit SHA (Dependabot bumps it): a tag can be repointed under every
consumer at once. A local (`./`) action is exempt. A `docker://` ref is not a git SHA; it has to end in
`@sha256:<64 hex>` (ai-code-auditor scripts/check_pinned_refs.py). `smk762/argus-ci/` may also be on a
major tag, though `v1` is retired (ADR-0014). A checkout of argus-ci's own scripts is at the called commit and falls
back to nothing (ADR-0015).

`--pins [ROOT|FILE]` runs that pin check on a consumer checkout (suite-check does). It does not compare
workflow inputs with a base tag; that half stays this repo's self-check.

Compatibility: compares each `on: workflow_call` workflow in the working tree with the same file at BASE (default
`v1`) and fails on a change that breaks a caller. BASE must be a release tag (`v1`, `v1.5.1`): a branch or `HEAD` could
hold the change itself, and would then hide it.

  * a workflow, input, secret or output removed (or renamed, which is the same thing to a caller:
    a missing output reads as an empty string, with no error);
  * an input's type changed;
  * an input or secret that becomes required, or a new one that is required without a default.

A changed default is printed as a warning: callers keep working, but behave differently.

A deliberate break belongs in a new major. Change BASE in self-check.yml to that major's tag in the
same PR, so the break is visible in review, and never move the old tag over it.

Usage: check_workflows.py [BASE] | check_workflows.py --pins [ROOT|FILE]
       (needs PyYAML; the BASE form also needs that tag fetched)
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import yaml

WORKFLOWS = Path(".github/workflows")
GIT_TIMEOUT = 60


def _call(doc: object) -> dict | None:
    if not isinstance(doc, dict):
        return None
    on = doc.get("on", doc.get(True))  # YAML 1.1 reads a bare `on` key as True
    if isinstance(on, dict) and "workflow_call" in on:
        return on["workflow_call"] or {}
    # Shorthand forms: `on: workflow_call` and `on: [workflow_call, push]` (no inputs or secrets).
    if on == "workflow_call" or (isinstance(on, list) and "workflow_call" in on):
        return {}
    return None


def _load_yaml(text: str, label: str):
    """Parse YAML, raising ValueError that names *label* instead of an uncaught traceback."""
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"{label}: YAML parse error: {exc}") from exc


def _at(base: str, path: Path) -> dict | None:
    """The `workflow_call` block of *path* at *base*; None when it is not reusable there or not there at all.

    *path* is repo-relative: git reads `<rev>:<path>` from the repository root. Any git failure other than the
    file being absent at *base* is a RuntimeError, never None: None skips the compatibility check for that file.
    """
    if path.is_absolute():
        raise ValueError(f"{path}: give the path relative to the repository root")
    spec = f"{base}:{path.as_posix()}"
    r = subprocess.run(["git", "show", spec], capture_output=True, text=True, timeout=GIT_TIMEOUT)
    if r.returncode == 0:
        return _call(_load_yaml(r.stdout, spec))
    listed = subprocess.run(["git", "ls-tree", "--name-only", base, "--", path.as_posix()],
                            capture_output=True, text=True, timeout=GIT_TIMEOUT)
    if listed.returncode == 0 and not listed.stdout.strip():
        return None  # absent at base: a new workflow
    raise RuntimeError(f"git show {spec} failed: {(r.stderr or listed.stderr).strip()}")


def _required(spec: dict) -> bool:
    return bool(spec.get("required")) and "default" not in spec


def compare(name: str, old: dict, new: dict) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    for key in (old.get("outputs") or {}).keys() - (new.get("outputs") or {}).keys():
        errors.append(f"{name}: output `{key}` was removed or renamed")
    for kind in ("inputs", "secrets"):
        o, n = old.get(kind) or {}, new.get(kind) or {}
        for key, spec in o.items():
            spec = spec or {}
            if key not in n:
                errors.append(f"{name}: {kind[:-1]} `{key}` was removed or renamed")
                continue
            ns = n[key] or {}
            if kind == "inputs" and spec.get("type") != ns.get("type"):
                errors.append(f"{name}: input `{key}` changed type {spec.get('type')} -> {ns.get('type')}")
            if _required(ns) and not _required(spec):
                errors.append(f"{name}: {kind[:-1]} `{key}` became required")
            if kind == "inputs" and spec.get("default") != ns.get("default"):
                warnings.append(f"{name}: input `{key}` default changed {spec.get('default')!r} -> {ns.get('default')!r}")
        for key in n.keys() - o.keys():
            if _required(n[key] or {}):
                errors.append(f"{name}: new {kind[:-1]} `{key}` is required (give it a default, or required: false)")
    return errors, warnings


def _write_scopes(permissions: object) -> str:
    """The write access a `permissions:` value grants, for a message; empty when it only reads."""
    if isinstance(permissions, dict):
        return ", ".join(f"`{scope}: write`" for scope, access in permissions.items() if access == "write")
    return "`write-all`" if permissions == "write-all" else ""


def hygiene(name: str, doc: object) -> list[str]:
    if not isinstance(doc, dict):
        return [f"{name}: not a workflow mapping"]
    out = []
    if "permissions" not in doc:
        out.append(f"{name}: no top-level `permissions:` block (start from `contents: read`)")
    elif wide := _write_scopes(doc["permissions"]):
        out.append(f"{name}: top-level `permissions:` grants {wide} to every job; start from `contents: read` and give "
                   "the one job that writes its own `permissions:`")
    on = doc.get("on", doc.get(True))
    triggers = on if isinstance(on, (dict, list)) else [on]
    if "pull_request_target" in triggers:
        out.append(f"{name}: `pull_request_target` runs fork code with secrets; use `pull_request`")
    return out


def _jobs(doc: dict) -> list[object]:
    jobs = doc.get("jobs")
    return list(jobs.values()) if isinstance(jobs, dict) else []  # `unpinned` reports any other shape


def _steps(doc: dict) -> list[dict]:
    steps = []
    for job in _jobs(doc):
        if isinstance(job, dict):
            steps += job.get("steps") or []
    runs = doc.get("runs")
    if isinstance(runs, dict):
        steps += runs.get("steps") or []
    return [s for s in steps if isinstance(s, dict)]


def templated_runs(name: str, doc: object) -> list[str]:
    """Every `run:` script that holds a `${{ }}` expression (script injection); pass it through `env:`."""
    if not isinstance(doc, dict):
        return []
    return [f"{name}: step `{step.get('name') or step['run'].splitlines()[0][:60]}` puts `${{{{ }}}}` in its run "
            "script; pass the value through `env:` and read it as \"$VAR\""
            for step in _steps(doc) if isinstance(step.get("run"), str) and "${{" in step["run"]]


_SHA = re.compile(r"@[0-9a-f]{40}$")
_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
_ARGUS_CI_TAG = re.compile(r"@v[1-9]\d*$")
NO_SHA = "job.workflow_sha-is-empty"  # no such ref: the checkout fails and its error says why
_RELEASE_TAG = re.compile(r"v[1-9]\d*(?:\.\d+\.\d+)?")


def _movable(ref: str) -> str | None:
    """Why *ref* is not an immutable `uses:`, or None when it is pinned (or exempt)."""
    if ref.startswith("./"):
        return None
    if ref.startswith("docker://"):
        if _DIGEST.search(ref):
            return None
        return f"`{ref}` is not pinned to an image digest (`docker://image@sha256:<64 hex>`)"
    if ref.startswith("smk762/argus-ci/") and _ARGUS_CI_TAG.search(ref):
        return None  # still accepted, though v1 is retired (ADR-0014)
    if _SHA.search(ref):
        return None
    return f"`{ref}` is not pinned to a commit SHA (`owner/repo@<sha> # vX.Y.Z`)"


def unpinned(name: str, doc: object) -> list[str]:
    """Every third-party `uses:` in a workflow or composite action that is not pinned."""
    if not isinstance(doc, dict):
        return []
    if not isinstance(doc.get("jobs") or {}, dict):
        return [f"{name}: `jobs` is not a mapping"]
    refs = []
    for job in _jobs(doc):
        if isinstance(job, dict):
            refs.append(job.get("uses"))
            refs += [step.get("uses") for step in job.get("steps") or [] if isinstance(step, dict)]
    runs = doc.get("runs")
    if isinstance(runs, dict):
        refs += [step.get("uses") for step in runs.get("steps") or [] if isinstance(step, dict)]
    return [f"{name}: {why}" for ref in refs if isinstance(ref, str) and (why := _movable(ref))]


def loose_script_refs(name: str, doc: object) -> list[str]:
    """Every checkout of argus-ci whose `ref:` is not the called commit, or falls back to a tag or branch.

    An empty `ref:` checks out argus-ci's default branch, so the fallback has to name a ref that can't exist
    (ADR-0015).
    """
    if not isinstance(doc, dict):
        return []
    out = []
    for step in _steps(doc):
        given = step.get("with") or {}
        if not str(step.get("uses", "")).startswith("actions/checkout@") or given.get("repository") != "smk762/argus-ci":
            continue
        ref = str(given.get("ref") or "")
        if not re.search(rf"job\.workflow_sha \|\| '{re.escape(NO_SHA)}' \}}\}}$", ref):
            out.append(f"{name}: a checkout of smk762/argus-ci has ref `{ref}`; end it with "
                       f"`job.workflow_sha || '{NO_SHA}' }}}}`, so an empty SHA fails instead of running other code")
    return out


def pin_files(root: Path) -> list[Path]:
    """Workflows and composite actions under *root*. A file path is just that file."""
    if root.is_file():
        return [root]
    files: list[Path] = []
    workflows = root / ".github" / "workflows"
    if workflows.is_dir():
        files += sorted(workflows.glob("*.y*ml"))
    actions = root / ".github" / "actions"
    if actions.is_dir():
        files += sorted(p for p in actions.glob("**/action.y*ml") if p.is_file())
    return files


def pin_errors(root: Path) -> list[str]:
    errors = []
    for path in pin_files(root):
        name = path.as_posix() if root.is_file() else path.relative_to(root).as_posix()
        errors += unpinned(name, _load_yaml(path.read_text(encoding="utf-8"), name))
    return errors


def _pins(target: Path) -> int:
    if not target.exists():
        print(f"::error::{target} does not exist")
        return 2
    try:
        errors = pin_errors(target)
    except ValueError as exc:
        print(f"::error::{exc}")
        return 2
    for error in errors:
        print(f"::error::{error}")
    print(f"{len(errors)} unpinned action ref(s)")
    return 1 if errors else 0


def _listed(base: str) -> list[str]:
    """The file names in `.github/workflows` at *base*. A RuntimeError when git can't list them or lists none: an
    empty list would skip the compatibility check for every workflow."""
    r = subprocess.run(["git", "ls-tree", "-z", "--name-only", f"{base}:{WORKFLOWS.as_posix()}"],
                       capture_output=True, text=True, timeout=GIT_TIMEOUT)
    if r.returncode:
        raise RuntimeError(f"cannot list {WORKFLOWS.as_posix()} at {base}: {r.stderr.strip()}")
    names = sorted(name for name in r.stdout.split("\0") if name)
    if not names:  # git exits 0 for an empty tree (a missing directory is the nonzero exit above)
        raise RuntimeError(f"cannot list {WORKFLOWS.as_posix()} at {base}: it holds no files there")
    return names


_FULL_RELEASE_TAG = re.compile(r"v[1-9]\d*\.\d+\.\d+")


def _latest_release_tag() -> str:
    r = subprocess.run(["git", "tag", "-l", "v*.*.*", "--sort=-v:refname"],
                       capture_output=True, text=True, timeout=GIT_TIMEOUT)
    if r.returncode:
        raise RuntimeError(f"cannot list release tags: {r.stderr.strip()}")
    for tag in r.stdout.splitlines():
        if _FULL_RELEASE_TAG.fullmatch(tag.strip()):
            return tag.strip()
    raise RuntimeError("no vX.Y.Z release tag found; pass BASE explicitly or fetch tags")


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--pins":
        return _pins(Path(argv[1] if len(argv) > 1 else "."))
    if argv:
        base = argv[0]
    else:
        try:
            base = _latest_release_tag()
        except RuntimeError as exc:
            print(f"::error::{exc}")
            return 2
    if not _RELEASE_TAG.fullmatch(base):
        print(f"::error::BASE `{base}` is not a release tag (v1.5.1): another ref can hold the change being checked")
        return 2
    if subprocess.run(["git", "rev-parse", "--verify", "-q", f"refs/tags/{base}^{{commit}}"],
                      capture_output=True, timeout=GIT_TIMEOUT).returncode:
        print(f"::error::the tag {base} is not fetched; check out with fetch-depth: 0 (tags included)")
        return 2
    try:
        listed = _listed(base)
    except RuntimeError as exc:
        print(f"::error::{exc}")
        return 2
    errors, warnings = [], []
    try:
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            doc = _load_yaml(path.read_text(encoding="utf-8"), path.name)
            errors += hygiene(path.name, doc) + unpinned(path.name, doc) + templated_runs(path.name, doc)
            errors += loose_script_refs(path.name, doc)
        for path in sorted(Path(".github/actions").glob("**/action.y*ml")):
            doc = _load_yaml(path.read_text(encoding="utf-8"), path.as_posix())
            errors += unpinned(path.as_posix(), doc) + templated_runs(path.as_posix(), doc)
    except ValueError as exc:
        print(f"::error::{exc}")
        return 2
    for fname in listed:
        path = WORKFLOWS / fname
        try:
            old = _at(base, path)
        except (RuntimeError, ValueError) as exc:
            print(f"::error::{exc}")
            return 2
        if old is None:
            continue
        if not path.is_file():
            errors.append(f"{fname}: a reusable workflow at {base} was removed")
            continue
        try:
            new = _call(_load_yaml(path.read_text(encoding="utf-8"), fname))
        except ValueError as exc:
            print(f"::error::{exc}")
            return 2
        if new is None:
            errors.append(f"{fname}: no longer `on: workflow_call`")
            continue
        e, w = compare(fname, old, new)
        errors += e
        warnings += w
    for w in warnings:
        print(f"::warning::{w}")
    for e in errors:
        print(f"::error::{e}")
    print(f"{len(errors)} breaking change(s), {len(warnings)} warning(s) against {base}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
