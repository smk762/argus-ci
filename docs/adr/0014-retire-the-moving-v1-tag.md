---
status: proposed
date: 2026-12-24
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [supply-chain, versioning, releases]
---

# 0014. Retire the moving `v1` tag; callers pin a release by commit SHA

## Context and problem

[ADR-0011](0011-consumers-pin-a-sha-scripts-follow-the-called-commit.md) lets callers pin a commit, and also says each
backward-compatible release fast-forwards `v1`. That second part never happened: `v1` is still at v1.0.0. #120 held it
back because the newer suite rules would have failed callers whose baselines predate them, and #149 left it there again.

So the docs promised that `@v1` follows every release, while its callers ran v1.0.0. By v1.5.0 only argus-tally and
five demos still called it.

## Decision drivers

- One moved tag changes every caller at once (ADR-0011, option 2).
- A wider suite rule can fail a caller, so each repo should take it in a PR of its own.

## Considered options

1. **Retire `v1`.** Chosen.
2. **Move `v1` to each release, as ADR-0011 says.** Rejected: it brings every newer suite rule to its callers with no PR
   to fix the hits in. argus-tally's `suite-rules` job would have failed.

## Decision

Callers pin `smk762/argus-ci/...@<sha> # v1.MINOR.PATCH`. A release makes that signed tag (ADR-0013) and moves nothing
else. This replaces the "fast-forwards `v1`" step of ADR-0011 and the matching line in ADR-0013; the rest of both stands.

`v1` stays at v1.0.0. It is not deleted, because the script checkouts fall back to it when `job.workflow_sha` is empty.

`self-check.yml` compares inputs with the latest release (`BASE`) instead of `v1`, because that is what callers pin. The
first PR after a release raises `BASE` to its tag.

## Consequences

- Good: a release changes no caller until that caller merges a PR.
- Bad: a repo without Dependabot has to raise its pin by hand.
- Good: removing an input added after v1.0.0 (`test-workers`) now fails the check.
- Bad: nothing checks that `BASE` was raised after a release. Until it is, that release's new inputs are unprotected.
- Gap: `check_workflows.py --pins` still accepts `@v1`.

## When to revisit

When argus-ci cuts `v2.0.0`, or if callers need a fix faster than their own PRs bring it.

## Sources

- smk762/argus-ci#120, smk762/argus-ci#149, smk762/argus-ci#205
- ADR-0011, ADR-0013
