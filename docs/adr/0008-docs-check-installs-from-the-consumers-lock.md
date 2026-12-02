---
status: proposed
date: 2026-11-18
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [docs-check, uv, reproducibility]
---

# 0008. docs-check installs a consumer from its `uv.lock` when it has one

## Context and problem

docs-check's `cli-reference` job renders a consumer's CLI reference and fails when it differs from the committed
`docs/cli.md` (#14). It installed the consumer with `uv pip install -e .`, ignoring the lock. When Typer released a
version that rendered differently, the check failed for a reason unrelated to the PR: argus-survey's CI got Typer
0.29.1 while its lock and committed reference were 0.27.3 (#24).

## Decision drivers

- The reference must be rendered by the same Typer that generated the committed file (#24).
- A stale lock should fail, not resolve something new (#24).

## Considered options

1. **With a `uv.lock`, install with `uv sync --locked`, passing each `install-extras` entry as `--extra`.** Chosen
   (#24).
2. **Keep `uv pip install -e .`.** Rejected: the rendered reference drifts with the newest Typer (#24). It stays the
   path for a consumer with no lock.

## Decision

`docs-check.yml` installs with `uv sync --locked --python <python-version>` when the consumer has a `uv.lock`, and
with `uv pip install -e .` otherwise. No input changed (#24).

## Consequences

- Good: the check fails only on real drift between the CLI and its committed reference.
- Bad: a consumer with a stale lock now fails this check until it re-locks (#24, by design).

## When to revisit

Not recorded.

## Sources

- smk762/argus-ci#14, "Add reusable docs-check workflow (#8)".
- smk762/argus-ci#24, "docs-check: install from the consumer's uv.lock when it has one".
