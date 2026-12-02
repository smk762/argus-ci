---
status: proposed
date: 2026-11-12
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [suite-check, suite-map]
---

# 0006. suite-check reads the suite map from argus-cortex `dev`

## Context and problem

`suite-check.yml` fails a repo with no row in SUITE.md (#2). Rows land on argus-cortex `dev` and reach `main` only
at a cortex release. So a check that read `main` would fail a repo that adds its row in the same release, until cortex
released (#4).

## Decision drivers

- A repo's SUITE.md row is updated in the same release as the repo (CLAUDE.md "Argus suite").
- `dev` is the default, tracked branch across the suite (argus-cortex ADR-0005).

## Considered options

1. **Read SUITE.md from cortex `dev`.** Chosen (#4).
2. **Read it from `main`.** Rejected: a new row would fail the check until cortex released (#4).

## Decision

`suite-check.yml`'s `suite-url` input defaults to SUITE.md on cortex `dev`. Links to SUITE.md in CLAUDE.md and the
README point at `dev` (#4). When cortex checks itself, it uses its own working copy, so a PR that edits the map is
checked against itself (#2; `suite-check.yml`). A "Not checked
out?" link still on `blob/main` is a warning, not an error, because most consumers had it, and an error would fail
them all at once (#18).

## Consequences

- Good: a repo and its row can land together.
- Bad: the check trusts unreleased cortex content. A row merged to cortex `dev` counts before cortex releases it.

## When to revisit

When the fleet has no `blob/main` links left, the warning becomes an error (CLAUDE.md "Must never happen").

## Sources

- smk762/argus-ci#2, "Add suite-check: keep each repo on the Argus suite map".
- smk762/argus-ci#4, "suite-check: read the suite map from cortex dev".
- smk762/argus-ci#18 (the `blob/main` warning).
- argus-cortex ADR-0005, "`dev` is the default branch; `main` only takes releases".
