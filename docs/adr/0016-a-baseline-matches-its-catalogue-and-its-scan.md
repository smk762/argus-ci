---
status: proposed
date: 2026-12-27
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [suite-rules, baseline, ratchet]
---

# 0016. A committed baseline records the whole catalogue and holds no fixed hits

## Context and problem

[ADR-0005](0005-a-new-rules-hits-may-enter-a-baseline-once.md) lets a rule the base branch's baseline doesn't list enter
once. A repo that never regenerates its baseline leaves that window open for every newer rule: argus-cortex and
argus-tally called v1.5.0 with baselines that ratcheted 11 of 28 rules (#237). Separately, a baselined hit that is fixed
stays allowed until someone regenerates, so it can come back unseen. argus-quarry's two `subprocess-timeout` entries
were in that state. `check` only printed a line about it, on purpose: a narrowed rule would otherwise need a baseline PR
in every repo with a hit.

## Decision drivers

- The baseline may only shrink, for every rule in the catalogue.
- One regeneration, in the PR that bumps the pin, is an acceptable cost.

## Considered options

1. **`check` fails on an unrecorded rule and on a stale entry.** Chosen.
2. **Fail on an unrecorded rule only.** Rejected: a bump that adds a rule already needs a regeneration, which drops the
   stale entries too, so sparing them saves little and keeps the hole.
3. **Leave both as messages.** Rejected: nobody acted on them.

## Decision

`check.py check` fails when the committed baseline doesn't record every catalogue rule, or holds a hit the scan no longer
finds. `check.py baseline` fixes both. Stale entries are judged only when the whole repo is scanned. A repo with no
baseline file still passes, with a warning to commit one. ADR-0005 stands.

## Consequences

- Good: every rule is ratcheted in every repo that has a baseline.
- Bad: a Dependabot bump of argus-ci that adds a rule, or narrows one with baselined hits, fails until someone
  regenerates the baseline on its branch.

## When to revisit

If those bump PRs pile up: regenerate the baseline from the workflow instead.

## Sources

- smk762/argus-ci#237, ADR-0005
