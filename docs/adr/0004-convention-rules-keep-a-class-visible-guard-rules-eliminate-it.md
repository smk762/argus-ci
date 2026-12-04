---
status: proposed
date: 2026-11-16
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [suite-rules, auditor]
---

# 0004. A rule is a guard, which eliminates a finding class, or a convention, which enforces a code shape

## Context and problem

Each suite rule names the ai-code-auditor finding class it eliminates, and the auditor counts the rule's hits as
findings of that class (catalogue header; CLAUDE.md "Suite rules"). `silent-except` didn't fit: of 20 sampled hits,
only 2 or 3 were real silent failures. Most were deliberate best-effort swallows (#16, "How the false positives were
measured").

## Decision drivers

- As a bug detector, `silent-except` was mostly false positives (#16).
- The deliberate swallows were still worth making explicit, so the real ones stand out (#16; catalogue comment on
  `silent-except`).

## Considered options

1. **A second kind of rule, `kind = "convention"`, whose hits the auditor doesn't count as findings.** Chosen (#16).
2. **Drop the rule.** Not recorded as considered.

## Decision

A catalogue entry is `kind = "guard"` (the default), which eliminates its class, or `kind = "convention"`, which
enforces a code shape that keeps the class visible. A convention's hits are not counted as findings of its class
(catalogue header; #16). Later conventions follow the same split: `sibling-checkout-read` and `cortex-copy` (#25),
`service-peer-label` and `handrolled-health` (#35), `peer-url-fallback` (#54) and `model-call-bypass` (#56).

## Consequences

- Good: a rule can hold a suite convention without inflating the auditor's finding counts.
- Bad: a convention's hits still need a baseline or exemptions in each repo, though they count as no finding.

## When to revisit

Not recorded.

## Sources

- smk762/argus-ci#16, "Suite rules: tested lint catalogue with a shrinking baseline" ("How the false positives were
  measured").
- `suite-rules/catalogue.toml`, header and the `silent-except` entry.
- smk762/argus-ci#25, #35, #54, #56 (later convention rules).
