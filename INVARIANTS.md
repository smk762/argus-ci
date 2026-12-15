# Invariants

Rows a check enforces. The root CLAUDE.md keeps judgment calls and known gaps.

## Must never happen

| Never | Enforced by |
|---|---|
| A compose service publishes a port off loopback, uses the host network, or has a `ports:` value the check cannot read | `suite-rules` `compose-loopback` (`suite-rules/compose_ports.py`) |
| A Dockerfile's final stage runs as root, or as a named user that stage never creates | `suite-check.yml` `dockerfile-user` (`scripts/check_dockerfile_user.py`), warn-first |
| A test file reimplements the Dockerfile `USER` / `useradd` parser | `suite-rules` `dockerfile-user-copy` (`suite-rules/dockerfile_user_copy.py`) |
| `AGENTS.md` or `.cursor/rules/agent-coding-packs.mdc` is at the repo root and `.github/CODEOWNERS` does not assign it an owner | `suite-rules` `agent-instruction-owners` (`suite-rules/codeowners_stubs.py`) |
| A library module imports `cli`, `server` or `__main__`, or `.importlinter`'s `entrypoints-on-top` contract names a missing entry point or omits a public module | `suite-rules` `entrypoints-on-top` (`suite-rules/entrypoints.py`) |
| With `python-ci.yml`'s `typecheck` on: a type error in a file outside `.typecheck-baseline.txt`, a baseline entry that now type-checks, or a baseline that grows on a PR | `python-ci.yml` → `typecheck/check.py` (`typecheck/test_check.py`, `typecheck-self-test.yml`) |
| `adr/decisions.py` reads a block-YAML key path or list item differently from PyYAML, misses an added compose service, port or wire-schema major bump, passes a PR that hits a trigger with no ADR added or cited and no `no-adr:` reason, or raises on any text | `self-check.yml` `workflows` job → `tests/properties/test_adr_decisions.py` (Hypothesis) |
| `adr/check.py` reports a change of only `status` or `superseded-by` in an accepted ADR, lets any other change through, or reads a front-matter scalar differently from PyYAML | `self-check.yml` `workflows` job → `tests/properties/test_adr_check.py` (Hypothesis) |
| `suite-rules/compose_ports.py` passes a port with no ip or an ip `ipaddress` does not call loopback, loses part of a short port spec, or raises on a `${VAR}` expression | `self-check.yml` `workflows` job → `tests/properties/test_compose_ports.py` (Hypothesis) |
| The pages-deploy plan picks production outside a `v*` tag (`prod-from: tag`) or `dev` (`prod-from: dev`), deploys `main` or without a token, or writes an output value holding a newline | `self-check.yml` `workflows` job → `tests/properties/test_pages_plan.py` (Hypothesis) |
| `scripts/check_image_latest.py` passes a `latest` tag on a tag-triggered workflow whose enable is neither the accepted expression nor a constant false, or reports the accepted line over its spacing or YAML quotes | `self-check.yml` `workflows` job → `tests/properties/test_check_image_latest.py` (Hypothesis) |
| The IndexNow action's `noindex` disagrees with `html.parser` on a robots meta tag | `self-check.yml` `workflows` job → `tests/properties/test_indexnow.py` (Hypothesis) |
| A `v1.MINOR.PATCH` release tag not made by `git bolt tag` with the key in `.bolt/release-signers` | `release-tag.yml` on the tag push (ADR-0013); a consumer's own `git bolt verify pins` refuses the pin |
| A third-party action in `.github/workflows/` or `.github/actions/*/action.yml` pinned to a SHA with no digest in `.bolt/pins.lock`, or a different one | `self-check.yml` `pins` job → `git bolt verify pins` (ADR-0013) |
