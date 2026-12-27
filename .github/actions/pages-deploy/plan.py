#!/usr/bin/env python3
"""Decide where a Cloudflare Pages deploy goes. Pure: no network, so it is unit-tested (test_plan.py).

  plan.py EVENT REF PROD_FROM HAS_TOKEN   ->  GITHUB_OUTPUT lines: go, environment, branch, head, reason

prod-from `tag` (the standard): a `v*` tag is production (Pages branch `main`, the custom domain), and every dev
commit is staging (Pages branch `dev`, its pages.dev preview). prod-from `dev` (a repo still iterating fast): every
dev commit is production, there is no staging, and tags deploy nothing.

A manual run on any other branch is a preview of that branch. `main` itself never deploys: on Pages, branch `main`
is production, so a dispatch from it would bypass the release tag.

`head` is what the commit must still be the newest of, checked by the action with git ls-remote: `branch:<name>`
or `tag` (the highest final `vX.Y.Z` tag, so a pre-release never deploys), so an older run never replaces a newer one.
"""
from __future__ import annotations

import sys


def plan(event: str, ref: str, prod_from: str, has_token: bool) -> dict[str, str]:
    skip = lambda reason: {"go": "false", "environment": "", "branch": "", "head": "", "reason": reason}  # noqa: E731
    if any(ch in arg for arg in (event, ref, prod_from) for ch in "\r\n"):
        # Each value is one `key=value` line of GITHUB_OUTPUT: a newline would add lines of its own (`go=true`).
        return skip("event, ref and prod-from must each be one line")
    if prod_from not in ("tag", "dev"):
        return skip(f"prod-from must be `tag` or `dev`, not `{prod_from}`")
    if not has_token:
        return skip("CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID not set; built but not deployed")

    if ref.startswith("refs/tags/"):
        tag = ref.removeprefix("refs/tags/")
        if not tag.startswith("v"):
            return skip(f"tag {tag} is not a release tag (v*)")
        if prod_from != "tag":
            return skip("this repo deploys production from dev (prod-from: dev); a tag deploys nothing")
        return {"go": "true", "environment": "production", "branch": "main", "head": "tag", "reason": ""}

    branch = ref.removeprefix("refs/heads/")
    if branch == "dev" and event in ("workflow_run", "push", "workflow_dispatch"):
        env = "production" if prod_from == "dev" else "staging"
        return {"go": "true", "environment": env, "branch": "main" if env == "production" else "dev",
                "head": "branch:dev", "reason": ""}
    if branch == "main":
        return skip("main never deploys: production comes from a release tag (or dev, with prod-from: dev)")
    if event == "workflow_dispatch" and branch:
        return {"go": "true", "environment": "preview", "branch": branch, "head": f"branch:{branch}", "reason": ""}
    return skip(f"nothing deploys from {event} on {ref}")


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(__doc__)
        return 2
    event, ref, prod_from, has_token = argv
    for k, v in plan(event, ref, prod_from, has_token == "true").items():
        print(f"{k}={v}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
