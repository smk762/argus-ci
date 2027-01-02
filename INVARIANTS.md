# Invariants

Rows a check enforces, except where a row says it only warns. The root CLAUDE.md keeps judgment calls and known gaps.

## Must never happen

| Never | Enforced by |
|---|---|
| A compose service publishes a port off loopback, uses the host network, or has a `ports:` value the check cannot read | `suite-rules` `compose-loopback` (`suite-rules/compose_ports.py`) |
| A Dockerfile's final stage runs as root, or as a named user that stage never creates | `suite-check.yml` `dockerfile-user` (`scripts/check_dockerfile_user.py`). **Advisory for now**: it warns and does not fail the job, so such an image can still merge, until every consumer's Dockerfile passes |
| A test file reimplements the Dockerfile `USER` / `useradd` parser | `suite-rules` `dockerfile-user-copy` (`suite-rules/dockerfile_user_copy.py`) |
| `AGENTS.md` or `.cursor/rules/agent-coding-packs.mdc` is at the repo root and `.github/CODEOWNERS` does not assign it an owner | `suite-rules` `agent-instruction-owners` (`suite-rules/codeowners_stubs.py`) |
| A library module imports `cli`, `server` or `__main__`, or `.importlinter`'s `entrypoints-on-top` contract names a missing entry point or omits a public module | `suite-rules` `entrypoints-on-top` (`suite-rules/entrypoints.py`) |
| With `python-ci.yml`'s `typecheck` on: a type error in a file outside `.typecheck-baseline.txt`, a baseline entry that now type-checks, or a baseline that grows on a PR | `python-ci.yml` → `typecheck/check.py` (`typecheck/test_check.py`, `typecheck-self-test.yml`) |
| `adr/decisions.py` reads a block-YAML key path or list item differently from PyYAML, misses an added compose service, port or wire-schema major bump, passes a PR that hits a trigger with no ADR added or cited and no `no-adr:` reason, or raises on any text | `self-check.yml` `workflows` job → `tests/properties/test_adr_decisions.py` (Hypothesis) |
| `adr/check.py` reports a change of only `status` or `superseded-by` in an accepted ADR, lets any other change through, or reads a front-matter scalar differently from PyYAML | `self-check.yml` `workflows` job → `tests/properties/test_adr_check.py` (Hypothesis) |
| `suite-rules/compose_ports.py` passes a port with no ip or an ip `ipaddress` does not call loopback, loses part of a short port spec, or raises on a `${VAR}` expression | `self-check.yml` `workflows` job → `tests/properties/test_compose_ports.py` (Hypothesis) |
| The pages-deploy plan picks production outside a `v*` tag (`prod-from: tag`) or `dev` (`prod-from: dev`), deploys `main` or without a token, or writes an output value holding a newline | `self-check.yml` `workflows` job → `tests/properties/test_pages_plan.py` (Hypothesis) |
| `scripts/check_image_latest.py` passes a `latest` tag on a tag-triggered workflow whose enable is neither an accepted expression nor a constant false, or reports the accepted line over its spacing or YAML quotes | `self-check.yml` `workflows` job → `tests/properties/test_check_image_latest.py` (Hypothesis) |
| The IndexNow action's `noindex` disagrees with `html.parser` on a robots meta tag | `self-check.yml` `workflows` job → `tests/properties/test_indexnow.py` (Hypothesis) |
| A `v1.MINOR.PATCH` release tag not made by `git bolt tag` with the key in `.bolt/release-signers` | `release-tag.yml` on the tag push (ADR-0013); a consumer's own `git bolt verify pins` refuses the pin |
| A GitHub Release for a tag that does not verify, or for a version with no CHANGELOG.md section | `release-tag.yml` `github-release` job, which needs `signed` (`scripts/test_workflow_scripts.py::ReleaseNotes`) |
| A third-party action in `.github/workflows/` or `.github/actions/*/action.yml` pinned to a SHA with no digest in `.bolt/pins.lock`, or a different one | `self-check.yml` `pins` job → `git bolt verify pins` (ADR-0013) |
| A reusable workflow loses an input or a secret, changes an input's type, or gains a required one | `self-check.yml` → `scripts/check_workflows.py`, compared with the latest release, `BASE` (`scripts/test_check_workflows.py`) |
| A script checkout of argus-ci that can fall back to a tag or branch ([ADR-0015](docs/adr/0015-an-empty-workflow-sha-fails.md)) | `scripts/check_workflows.py` (`loose_script_refs`) |
| A PR that changes what consumers run with no CHANGELOG.md line and no `no-changelog:` reason, or `BASE` behind the newest release | `self-check.yml` `release-notes` job → `scripts/check_release_notes.py` |
| A directory a reusable workflow reads with no owner in `.github/CODEOWNERS` | `scripts/test_check_release_notes.py::ConsumerDirs` |
| A repo on the suite map with no `suite-check.yml` or `suite-rules.yml` caller, or more than one release behind | `fleet-check.yml`, weekly (`scripts/check_fleet.py`). It reads public repos only, and names a private one in a warning |
| A Dependabot `updates:` entry with no `cooldown:` | `suite-check.yml` `dependabot` job |
| `v1` moved over a breaking change | The same check. `dev` stays compatible with the latest `v1.x.y`, and a deliberate break must change `BASE` in `self-check.yml` to the new major in the same PR |
| A workflow with no top-level `permissions:`, or a `pull_request_target` trigger | `scripts/check_workflows.py` (hygiene) |
| A workflow that fails syntax, expression or shellcheck checks | `self-check.yml` → actionlint |
| A suite rule without a positive and a negative fixture, or one that fires on its negative | `suite-rules-self-test.yml` (`check.py fixtures`, `test_check.py`) |
| A new commit holding what gitleaks reads as a secret, unless the value is the sha256 of a file in that commit, or the line or fingerprint is marked as allowed; or a scan that did not run read as clean | `suite-rules.yml` → `secret-scan/check.py` (`secret-scan/test_check.py`) |
| A consumer's suite-rules baseline that doesn't record the whole catalogue, or holds a hit that is gone ([ADR-0016](docs/adr/0016-a-baseline-matches-its-catalogue-and-its-scan.md)) | `check.py check` (`test_check.py::test_a_baseline_must_record_the_whole_catalogue`, `::test_a_stale_entry_fails_a_whole_repo_check`) |
| A consumer's suite-rules baseline that grows, except with the hits of a rule new to it | `check.py check --base-baseline` (`test_check.py::test_ratchet_rejects_a_growing_baseline`, `::test_a_rule_new_to_the_base_baseline_may_enter_once`) |
| A broken import-linter contract, or a new `ignore_imports` line | `import-contracts.yml` |
| A semgrep generator change that misses an oracle flow or adds false positives | `suite-rules/test_generator_oracle.py` (request-path-to-fs guards and loops; URL sinks and propagators: the fixtures) |
| Stale generated semgrep rules | `suite-rules-self-test.yml` (`_generate.py` + `git add -N` + `git diff --exit-code`) |
| A consumer's CLAUDE.md without the argus-suite block, or a repo with no SUITE.md row | `suite-check.yml` |
| A consumer's ADRs malformed, unindexed, or with a one-sided supersede link | `suite-check.yml` `adr` job → `adr/check.py lint` (`adr/test_check.py`, `adr/fixtures/lint/`) |
| An accepted ADR edited beyond its `status` and `superseded-by` | The same job on pull requests → `adr/check.py immutable` (`adr/fixtures/immutable/`) |
| A pull request that hits a SUITE.md ADR trigger with no ADR added or cited and no `no-adr: <reason>` | `suite-check.yml` `decisions` job → `adr/decisions.py` (`adr/test_decisions.py`, `adr/fixtures/decisions/`) |
| A consumer's CLAUDE.md over 10,000 bytes (rows a check enforces belong in INVARIANTS.md) | `suite-check.yml` |
| A third-party action not pinned to a full commit SHA ([ADR-0010](docs/adr/0010-pin-third-party-actions-to-commit-shas.md)) | `scripts/check_workflows.py` (`unpinned`) |
| A PR into `main` from anywhere but `dev`, `main` ahead of `dev`, or a branch carrying a main-only commit | `branch-rules.yml` |
