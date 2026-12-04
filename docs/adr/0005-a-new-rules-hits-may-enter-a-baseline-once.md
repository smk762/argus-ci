---
status: proposed
date: 2026-11-24
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [suite-rules, baseline, ratchet]
---

# 0005. A baseline records the rules it was written with, so a new rule's hits may enter it once

## Context and problem

A repo's `.suite-rules-baseline.json` may only shrink: on a pull request, the check fails when the baseline grows
compared with the base branch (#16; argus-cortex ADR-0007). `service-peer-label` and `handrolled-health` were the
first rules with hits at adoption. With the ratchet as it was, no repo could baseline them through a pull request
(#35, "A change to the ratchet").

## Decision drivers

- A new rule's existing hits must enter a baseline somehow, or the rule can't be adopted (#35).
- The baseline must still never grow for a rule it already covers (CLAUDE.md "Must never happen"; #16).

## Considered options

1. **The baseline records its rules (`"rules"`), and the ratchet skips a rule the base branch's baseline doesn't
   list.** Chosen (#35).

No other options are recorded.

## Decision

`check.py baseline` writes the rules a baseline was made with. A rule missing from the base branch's list may enter
once, and from then on it only shrinks like the rest. A baseline with no list is taken to know the 11 rules that
existed before #35 (`RULES_BEFORE_RECORDING` in `check.py`), and that set never grows. The check fails when a
baseline takes a new rule's hits without recording the rule, or stops recording a rule that the base baseline records
(#35, #41; README "suite-rules.yml"; CLAUDE.md "Suite rules").

## Consequences

- Good: a rule with hits can be adopted fleet-wide through ordinary PRs.
- Bad: each consumer with hits needs a baseline PR when a rule lands, and the one-time entry is a window in which the
  baseline grows.

## When to revisit

Not recorded.

## Sources

- smk762/argus-ci#35, "A change to the ratchet".
- smk762/argus-ci#41, "suite-rules: fix the #40 review findings (ratchet, taint precision)".
- smk762/argus-ci#16 (the shrinking baseline).
- README.md, "suite-rules.yml"; CLAUDE.md, "Suite rules".
- argus-cortex ADR-0007, "Suite-wide lint rules in argus-ci, with a per-repo baseline that only shrinks".
