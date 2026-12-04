---
status: proposed
date: 2026-07-01
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [release, pypi, workflows]
---

# 0001. Keep release and publish out of the reusable workflows

## Context and problem

argus-ci holds the suite's shared CI, so a shared release job would seem to belong here too. But PyPI trusted
publishing can't run inside a reusable workflow: PyPI's OIDC check reads the token's `job_workflow_ref`, and rejects a
publish from a workflow that another repo called (README "Why release/publish is **not** here", from 55d4dbe).

## Decision drivers

- Packages publish to PyPI through trusted publishing (OIDC), with no stored token (README "Why release/publish is
  **not** here").
- PyPI refuses a publish made from a reusable workflow (the same section, linking PyPI's trusted-publisher
  troubleshooting page).

## Considered options

1. **Each repo keeps a top-level `release.yml`, copied from argus-pkg-template.** Chosen (README "Why
   release/publish is **not** here").
2. **A reusable release workflow in argus-ci.** Rejected, because PyPI refuses it (the same section).

## Decision

No reusable workflow here releases or publishes. Each repo keeps a top-level `release.yml`. Its canonical form lives in
argus-pkg-template, and `copier update` re-syncs it (README "Why release/publish is **not** here"). CLAUDE.md's "Must
never happen" table records the rule, and PyPI enforces it.

## Consequences

- Good: publishing keeps trusted publishing, with no long-lived PyPI token in any repo.
- Bad: the release workflow is copied into every repo, so a fix reaches each one only through `copier update`.

## When to revisit

Not recorded. PyPI accepting `job_workflow_ref` from a reusable workflow would remove the reason for this decision.

## Sources

- 55d4dbe, "Reusable python-ci workflow for the Argus suite" (the README section first appears here).
- README.md, "Why release/publish is **not** here".
- CLAUDE.md, "Must never happen": "Release or publish (PyPI OIDC) inside a reusable workflow".
