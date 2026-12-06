---
status: proposed
date: 2026-12-06
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [supply-chain, versioning, releases]
---

# 0011. Consumers may pin argus-ci by SHA; reusable workflows read their scripts from the called commit

## Context and problem

[ADR-0010](0010-pin-third-party-actions-to-commit-shas.md) pins the third-party actions argus-ci runs, but
consumers still call argus-ci at the moving `v1` tag, which the ai-code-auditor flags as a mutable ref
(smk762/argus-quarry#92). A consumer could not usefully pin a SHA for two reasons. `branch-rules.yml`,
`import-contracts.yml` and `suite-check.yml` checked out their scripts at a hard-coded `ref: v1`, and
`suite-rules.yml` defaulted `rules-ref` to `v1`, so a pinned caller still ran whatever `v1` held. And with only
the moving `v1` tag, Dependabot had no version to bump a SHA pin to.

## Decision drivers

- A pin must pin what runs, scripts included.
- Pins need an updater (ADR-0010), and Dependabot bumps by version tag.

## Considered options

1. **Scripts follow `job.workflow_sha`; releases get immutable `v1.MINOR.PATCH` tags.**
2. **Keep `@v1` everywhere.** Rejected by the maintainer (smk762, 2026-12-06): one moved tag changes the fleet.
3. **Wait for actionlint to know `job.workflow_sha`.** Rejected: up to 1.7.12 it does not, and a narrow ignore
   (`.github/actionlint.yaml`, that one property in the `job` context) was approved instead.

## Decision

Every script checkout of argus-ci uses `ref: ${{ job.workflow_sha || 'v1' }}`, the commit the reusable workflow
was called at. The `v1` fallback keeps today's behaviour if the property is ever empty. `suite-rules.yml`'s
`rules-ref` defaults to empty, meaning that same commit. Each backward-compatible release tags
`v1.MINOR.PATCH` and never moves it, then fast-forwards `v1` to it (`CLAUDE.md` "Releasing"). Consumers pin
`@<sha> # v1.MINOR.PATCH` and drop `smk762/argus-ci*` from their Dependabot `ignore`.

## Consequences

- Good: a consumer runs exactly the checks it pinned, and Dependabot proposes each argus-ci release as a PR.
- Good: `@v1` callers behave as before: `job.workflow_sha` is the commit `v1` points at.
- Bad: suite-wide fixes reach pinned consumers only when their Dependabot PR merges, not at once.
- Bad: an actionlint ignore to drop once actionlint knows the property.

## When to revisit

When actionlint knows `job.workflow_sha` (drop the ignore), or if GitHub changes what it reports.

## Sources

- smk762/argus-quarry#92, smk762/argus-quarry#93, ADR-0010
- GitHub Docs, "Contexts reference", `job.workflow_sha`
