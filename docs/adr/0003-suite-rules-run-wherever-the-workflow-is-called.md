---
status: proposed
date: 2026-11-24
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [suite-rules, scope]
---

# 0003. Suite rules run wherever the workflow is called, with no per-repo scope

## Context and problem

`service-peer-label` and `handrolled-health` apply to services, but UI and stack repos run services in their compose
files too, so a rule can't tell which repos it belongs in from the repo's kind (#35, "Scope per repo"). The
catalogue had no per-repo scope, and #35 had to choose whether to add one.

## Decision drivers

- UI and stack repos run services in their compose files, so they need the service rules too (#35, "Scope per repo").
- A repo with nothing for a rule to match passes without configuration: one with no compose file has nothing to check
  (#35, "What it adds").

## Considered options

1. **Every rule runs wherever `suite-rules.yml` is called; a rule that applies only to some files says so in its own
   pattern, and a repo exempts the rest in its own files.** Chosen ("I kept that", #35).
2. **Per-repo scoping in the catalogue.** Not chosen (#35). The PR records keeping the existing behaviour, not a
   detailed case against scoping.

## Decision

The catalogue has no per-repo scope. A rule that covers only some containers or files says which in its pattern. A
repo exempts the rest with a reasoned `# nosemgrep: <id>` on the line, or with its baseline (#35; CLAUDE.md "Suite
rules").

## Consequences

- Good: a new repo that calls the workflow gets every rule, and an exemption sits next to the code it covers.
- Bad: a rule that fits few repos still runs in all of them, and its false positives land in each repo as exemptions.

## When to revisit

Not recorded.

## Sources

- smk762/argus-ci#35, "suite-rules: services carry argus.peer and serve /health with install_health" ("Scope per
  repo", "What it adds").
- CLAUDE.md, "Suite rules": "Rules are not scoped per repo".
