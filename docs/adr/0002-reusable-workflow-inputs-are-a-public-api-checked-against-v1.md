---
status: proposed
date: 2026-11-16
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [workflows, compatibility, self-check]
---

# 0002. A reusable workflow's inputs and secrets are a public API, checked against `v1`

## Context and problem

Every consumer pins a major tag (`@v1`), so a change here reaches the whole fleet at once (CLAUDE.md "What this
is"; argus-cortex ADR-0006). Before #18, nothing checked that a change to a reusable workflow kept its callers
working (#17).

## Decision drivers

- Removing an input breaks every caller that passes it, and "removing an input would break them" was already the
  reason to keep inputs few (#27).
- A renamed output reads as an empty string, with no error (`scripts/check_workflows.py` docstring).

## Considered options

1. **A compatibility check against the `v1` tag, run on every PR in `self-check.yml`.** Chosen (#18).
2. **A changed default as an error.** Not chosen: a changed default is a warning, because callers keep working but
   behave differently (#18; `scripts/check_workflows.py` docstring).

No other options are recorded.

## Decision

`scripts/check_workflows.py` compares each `workflow_call` workflow with the same file at `BASE` (`v1` at first, the
latest release since [ADR-0014](0014-retire-the-moving-v1-tag.md)). It fails when
a workflow, input, secret or output is removed or renamed, when an input's type changes, or when an input or secret
becomes required or is added as required without a default. A deliberate break goes to a new major: the PR sets `BASE`
in `self-check.yml` to that tag, and `v1` is never moved over it (#18; CLAUDE.md "Must never happen" and
"Releasing"). The same check requires a top-level `permissions:` block and bans `pull_request_target` (#18).

## Consequences

- Good: a change that would break `@v1` callers fails in review, before the tag moves.
- Bad: an input can't be removed or retyped within a major. A mistaken input stays until `v2`.

## When to revisit

Not recorded.

## Sources

- smk762/argus-ci#17, "CLAUDE.md: a must-never table that names what enforces each rule, and a trim".
- smk762/argus-ci#18, "Must-never table, workflow self-check, agpl-import suite rule".
- smk762/argus-ci#27, "Reusable bombadil.yml workflow for the demo UIs" (why inputs are added sparingly).
- `scripts/check_workflows.py`, module docstring.
- argus-cortex ADR-0006, "CI through argus-ci's reusable workflows, pinned at `@v1`".
