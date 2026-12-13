---
status: proposed
date: 2026-12-06
deciders: [smk762]
supersedes: [9]
superseded-by: []
tags: [supply-chain, actions, dependabot]
---

# 0010. Pin every third-party action to a commit SHA; Dependabot bumps the pins

## Context and problem

Every consumer runs the actions this repo's reusable workflows and composite actions name. A tag such as
`actions/checkout@v7` can be repointed by its owner, so one compromised tag would run in the whole fleet at
once (the trivy-action and kics-github-action compromises). The ai-code-auditor flags each mutable ref
(smk762/argus-quarry#92), and `CLAUDE.md` "Must never happen" listed the pinning rule as UNENFORCED. [ADR-0009](0009-pin-actions-to-a-major-tag-or-a-commented-sha.md)
allowed a major tag; this replaces it.

## Decision drivers

- One repointed tag here reaches every consumer (`CLAUDE.md` "What this is").
- Pins that nothing bumps go stale, so pinning needs an updater (smk762/argus-quarry#93).

## Considered options

1. **SHA pins with a `# vX.Y.Z` comment, enforced by a check, bumped by Dependabot.**
2. **Keep major tags.** Rejected: leaves the repointed-tag risk across the fleet.
3. **SHA pins without an updater.** Rejected: pins drift behind security fixes.

## Decision

Every third-party `uses:` in `.github/workflows/` and `.github/actions/*/` names a full commit SHA with its
version as a comment. `scripts/check_workflows.py` (`unpinned`) fails on any other ref; local (`./`),
`docker://` and `smk762/argus-ci` refs are exempt. `.github/dependabot.yml` opens a monthly grouped
github-actions PR into `dev`, and a bump reaches consumers with the next move of `v1`.

## Consequences

- Good: a repointed upstream tag can no longer change what the fleet runs.
- Bad: a monthly Dependabot PR to review. Consumers pinning argus-ci itself to a SHA is not covered: the
  scripts `branch-rules.yml` and `import-contracts.yml` check out still follow `ref: v1`.

## When to revisit

When consumers pin argus-ci by SHA, so the script checkouts follow the called commit too.

## Sources

- smk762/argus-quarry#92, smk762/argus-quarry#93
- `CLAUDE.md` "Must never happen"; ADR-0009
