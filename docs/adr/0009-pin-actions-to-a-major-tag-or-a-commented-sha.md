---
status: superseded
date: 2026-11-15
deciders: [smk762]
supersedes: []
superseded-by: [10]
tags: [workflows, actions, pinning]
---

# 0009. Pin third-party actions to a major tag, or to a full SHA with a `# vN` comment

## Context and problem

The workflows here call third-party actions, and every consumer runs whatever they pin. The pinned majors of
`actions/checkout`, `astral-sh/setup-uv` and `actions/upload-artifact` ran on Node.js 20, which GitHub is
deprecating (#10, #13).

## Decision drivers

- Pins must move off Node.js 20 (#10).
- Each bump's release notes are read for breaking changes before moving (#13, "Release notes checked").

## Considered options

1. **A major tag (`@v7`), or a full commit SHA with a `# vN` comment.** Chosen. #18 added the "Must never happen"
   row for unpinned actions, and #29 gave it its current wording, SHA form included. Bombadil's action is pinned
   by SHA, the same pin as argus-studio (#27).

No other options are recorded.

## Decision

A third-party action is pinned to a major tag, or to a full SHA with a `# vN` comment, and never to an older major
than the same action elsewhere in this repo (CLAUDE.md "Must never happen"). `astral-sh/setup-uv` publishes no
floating major tag after `v7`, so moving past `@v7` means a full version pin (#13; CLAUDE.md "Gotchas").

## Consequences

- Good: a major tag takes fixes and security patches without a PR here.
- Bad: a major tag trusts the action's maintainers with every release in it. And nothing enforces the rule: it's an
  **UNENFORCED** row in CLAUDE.md.

## When to revisit

When `setup-uv` needs to move past `v7` (CLAUDE.md "Gotchas"), or when a check for the rule is added.

## Sources

- smk762/argus-ci#10, "Move pinned actions off Node.js 20 (checkout, setup-uv, upload/download-artifact)".
- smk762/argus-ci#13, "Move pinned actions off Node.js 20 (#10)".
- smk762/argus-ci#18 (the "Must never happen" row) and smk762/argus-ci#29, "Fix the PR #28 review findings" (its
  current wording).
- smk762/argus-ci#27 (Bombadil's SHA pin).
- CLAUDE.md, "Must never happen" and "Gotchas".
