---
status: proposed
date: 2026-11-30
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [deploy, demos, cloudflare]
---

# 0007. Hosted demos deploy through `pages-deploy`, production from release tags

## Context and problem

The suite's hosted demos had 15 hand-kept deploy workflows that had drifted. Some deployed before CI passed, some
didn't check that the secrets existed, some had no live check, and some could be overwritten by an older run (#46).

## Decision drivers

- Deploys must not go out before CI passes, or be replaced by an older run (#46).
- Search engines must not index staging or preview builds (#46: noindex on staging, a warning when it's missing).

## Considered options

1. **One composite action, `.github/actions/pages-deploy`, with `prod-from: tag`: a `v*` release tag is production
   and `dev` is staging.** Chosen as the standard (#46).
2. **`prod-from: dev`: every `dev` commit that passes CI is production, with no staging.** Kept for a repo "still
   iterating fast", not as the standard (#46). Every demo started there and is moving to `tag` (#47).
3. **Keep a deploy workflow per repo.** Rejected: they had drifted (#46).

## Decision

A hosted demo's deploy workflow calls `pages-deploy@v1`. With `prod-from: tag`, a `v*` tag deploys production (Pages
branch `main`, the custom domain, IndexNow), and a `dev` commit that passed CI deploys staging at
`https://dev.<project>.pages.dev`. A manual run on another branch is a preview, and nothing deploys from `main`
(#46; `plan.py`). Every deploy refuses a run that is no longer the newest, skips when the Cloudflare secrets are
missing, pins wrangler, and fails unless the deployment serves the commit it built (#46). It's a composite action:
the repo's own build steps run between its `step: check` and `step: deploy` (README "actions/pages-deploy"). Why
a composite action rather than a reusable workflow: Not recorded.

## Consequences

- Good: one place for deploy safety. A fix reaches every demo when `v1` moves.
- Bad: under `prod-from: tag`, production moves only with a release, and in repos whose `release.yml` publishes on
  `v*` the site waits for the next package release (#47).

## When to revisit

Not recorded.

## Sources

- smk762/argus-ci#46, "Add pages-deploy: the suite's demo deploy standard".
- smk762/argus-ci#47, "Move each demo to release-tag production (prod-from: tag)".
- `.github/actions/pages-deploy/plan.py`, module docstring.
- README.md, "`actions/pages-deploy` (composite action): the demo deploy standard".
