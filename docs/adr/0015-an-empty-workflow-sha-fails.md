---
status: proposed
date: 2026-12-27
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [supply-chain, versioning]
---

# 0015. A reusable workflow that can't tell which commit it was called at fails

## Context and problem

[ADR-0011](0011-consumers-pin-a-sha-scripts-follow-the-called-commit.md) checks out argus-ci's scripts with
`ref: ${{ job.workflow_sha || 'v1' }}`. [ADR-0014](0014-retire-the-moving-v1-tag.md) then retired `v1` at v1.0.0 and kept
it for that fallback. v1.0.0 lacks most of the scripts, so the fallback fails later with a misleading "not in the
checkout", and for the ones it has it runs year-old checks under a newer pin (#237).

## Decision drivers

- A pin must pin what runs, scripts included (ADR-0011).
- An empty `ref:` is worse than `v1`: `actions/checkout` then takes the default branch.

## Considered options

1. **Fall back to a ref that can't exist, whose name says why.** Chosen.
2. **A step that tests `job.workflow_sha` first.** Rejected: 12 more steps, and a new checkout could miss its own.
3. **Keep `v1`.** Rejected: see above.

## Decision

Every checkout of argus-ci's scripts ends its `ref:` with `job.workflow_sha || 'job.workflow_sha-is-empty' }}`. If the
property is ever empty, the checkout fails and its error names the cause. `scripts/check_workflows.py` refuses any other
form. This replaces the `v1` fallback in ADR-0011 and ADR-0014. The `v1` tag still isn't moved or deleted: releases up to
v1.5.1 fall back to it.

## Consequences

- Good: a consumer never runs scripts from a commit it didn't pin.
- Bad: if GitHub drops the property, every caller fails at once instead of running old checks.

## When to revisit

If GitHub changes `job.workflow_sha`.

## Sources

- smk762/argus-ci#237, ADR-0011, ADR-0014
