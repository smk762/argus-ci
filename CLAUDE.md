# CLAUDE.md — argus-ci

Guidance for AI agents working in this repo. Human-facing usage, including the inputs table for each workflow, lives
in [README.md](README.md).

## What this is

**Not a package.** No `src/` and no `pyproject.toml`. Reusable GitHub Actions workflows, the suite-rules
catalogue, and the shared import-linter run. A change here reaches **every consumer at once**. Inputs and secrets
are a public API; consumers pin `@v1`.

## Argus suite
<!-- argus-suite: keep this block; argus-ci checks for it -->
This repo is part of the Argus suite. The suite map below lists every sibling and what it owns; check it before
building something a sibling may already do. **On every release, update this repo's row and capabilities in
argus-cortex's SUITE.md** (a PR to argus-cortex in the same release).

@../argus-core/SUITE.md

Not checked out? Read https://github.com/smk762/argus-cortex/blob/dev/SUITE.md

## Must never happen

Each row names what enforces it. An **UNENFORCED** row is a known gap: when one bites, add a check, not more prose.

| Never | Enforced by |
|---|---|
| A reusable workflow loses an input or a secret, changes an input's type, or gains a required one | `self-check.yml` → `scripts/check_workflows.py`, compared with `v1` (`scripts/test_check_workflows.py`) |
| `v1` moved over a breaking change | The same check. `dev` stays `v1`-compatible, and a deliberate break must change `BASE` in `self-check.yml` to the new major in the same PR |
| A workflow with no top-level `permissions:`, or a `pull_request_target` trigger | `scripts/check_workflows.py` (hygiene) |
| A workflow that fails syntax, expression or shellcheck checks | `self-check.yml` → actionlint |
| A suite rule without a positive and a negative fixture, or one that fires on its negative | `suite-rules-self-test.yml` (`check.py fixtures`, `test_check.py`) |
| A compose service publishes a port off loopback, uses the host network, or has a `ports:` value the check cannot read | `suite-rules` `compose-loopback` (`suite-rules/compose_ports.py`) |
| A consumer's suite-rules baseline that grows, except with the hits of a rule new to it | `check.py check --base-baseline` (`test_check.py::test_ratchet_rejects_a_growing_baseline`, `::test_a_rule_new_to_the_base_baseline_may_enter_once`) |
| A broken import-linter contract, or a new `ignore_imports` line | `import-contracts.yml` |
| A semgrep generator change that misses an oracle flow or adds false positives | `suite-rules/test_generator_oracle.py` (request-path-to-fs guards and loops; URL sinks and propagators: the fixtures) |
| Stale generated semgrep rules | `suite-rules-self-test.yml` (`_generate.py` + `git diff --exit-code`) |
| A consumer's CLAUDE.md without the argus-suite block, or a repo with no SUITE.md row | `suite-check.yml` |
| A consumer's ADRs malformed, unindexed, or with a one-sided supersede link | `suite-check.yml` `adr` job → `adr/check.py lint` (`adr/test_check.py`, `adr/fixtures/lint/`) |
| An accepted ADR edited beyond its `status` and `superseded-by` | The same job on pull requests → `adr/check.py immutable` (`adr/fixtures/immutable/`) |
| A pull request that hits a SUITE.md ADR trigger with no ADR added or cited and no `no-adr: <reason>` | `suite-check.yml` `decisions` job → `adr/decisions.py` (`adr/test_decisions.py`, `adr/fixtures/decisions/`) |
| The "Not checked out?" link pointing at `blob/main` | `suite-check.yml`, as a **warning** until the fleet is fixed. Then make it an error |
| A consumer's CLAUDE.md over 10,000 bytes (rows a check enforces belong in INVARIANTS.md) | `suite-check.yml` |
| Release or publish (PyPI OIDC) inside a reusable workflow | PyPI refuses it (its `job_workflow_ref` check). Each repo keeps a top-level `release.yml` from argus-pkg-template |
| A secret-derived value echoed without `::add-mask::` first | **UNENFORCED** |
| A docs-check hygiene regex widened without running it over the siblings' docs first | **UNENFORCED** (it is a fleet gate: one bad pattern fails every consumer) |
| A third-party action not pinned to a full commit SHA ([ADR-0010](docs/adr/0010-pin-third-party-actions-to-commit-shas.md)) | `scripts/check_workflows.py` (`unpinned`) |
| RAG, Qdrant or chat logic here (agent-composer owns rag_and_chat). A docs or eval job that needs it calls agent-composer's API | `scripts/test_check_workflows.py::Ownership` |
| A workflow or script here reading a suite service's URL (darkroom, curator, lens, comfyui, …). A reusable workflow passes the caller's through | `scripts/test_check_workflows.py::Ownership` |
| A PR into `main` from anywhere but `dev`, `main` ahead of `dev`, or a branch carrying a main-only commit | `branch-rules.yml` |

## Layout

- `.github/workflows/python-ci.yml`: the reusable Python pipeline (uv, ruff, pytest, build).
- `.github/workflows/suite-check.yml`: the reusable suite-map check, plus the ADR checks: `adr/check.py` for a repo with `docs/adr/`, and `adr/decisions.py` on every PR.
- `adr/decisions.py`: its docstring is the only list of ADR triggers (SUITE.md points here). A "Must never happen" row counts across the root CLAUDE.md and INVARIANTS.md together, so moving a row between them is not a trigger.
- `.github/workflows/docs-check.yml`: the reusable docs check (CLI reference drift, published-docs hygiene).
- `.github/workflows/suite-rules.yml`: the reusable suite-rules check.
- `.github/workflows/bombadil.yml`: the reusable Bombadil UI check (static build, served locally). `bombadil-fixture/` + `bombadil-self-test.yml` prove it.
- `suite.yml`, `suite-rules-self-test.yml`, `bombadil-self-test.yml` and `self-check.yml` are this repo's own CI.
- `.github/actions/pages-deploy/`: the demo deploy standard (staging from `dev`, production from a `v*` tag, or production from `dev` with `prod-from: dev`). `plan.py` decides where a run deploys and is unit-tested; change the table in the README with it.
- `.github/actions/indexnow/`: a composite action (not a workflow) that sends a static site's pages to IndexNow after a deploy. Its inputs are a public API like the workflows', but `check_workflows.py` doesn't check them: keep new inputs optional by hand.
- `suite-rules/`: the catalogue (`catalogue.toml`), semgrep rules, fixtures, and `check.py`.
- `scripts/check_workflows.py`: the hygiene and input-compatibility check.
- `docs/adr/`: argus-ci's own decisions (MADR, argus-cortex ADR-0001). Check it before changing something that looks deliberate.
- `.github/workflows/branch-rules.yml`: PR base, main's tree, main-only ancestry (`branch-rules-self-test.yml`).

## Suite rules

`suite-rules/catalogue.toml` lists rules. Each rule names the ai-code-auditor finding class it eliminates
(`config/finding_classes.yaml` there), and the auditor runs the same `check.py` nightly, so its findings and CI agree.

- **A new guard rule** needs a fixture pair under `fixtures/<id>/`, and the same class with a `static_rules.suite`
  entry in ai-code-auditor. Land the auditor side first: the auditor doesn't map a rule it hasn't seen, so it sends
  that rule's hits to its model classifier instead. `kind = "convention"` rules enforce a code shape and are not counted as findings.
- **A repo opts in** with `suite-rules.yml`. Existing hits go in its `.suite-rules-baseline.json`, which may only
  shrink. Silence one hit with a reasoned `# noqa: <code>` or `# nosemgrep: <id>` on that line.
- **A new rule's hits may enter a baseline once.** A baseline records the rules it was written with
  (`rules`), and the ratchet skips a rule the base branch's baseline doesn't list. A baseline with no list knows
  `RULES_BEFORE_RECORDING` in `check.py`: never add a rule to that set.
- **Rules are not scoped per repo.** Every rule runs wherever the workflow is called. A rule that only applies to
  some containers or files (`service-peer-label`) says so in its pattern, and a repo exempts the rest in its own
  files, with a reasoned `nosemgrep` or its baseline.
- **`service-peer-label` has a helper rule**, `service-peer-labelled`, in the same semgrep file. `check.py` uses it
  to pass an overlay file's entry for a service that a compose file beside it labels, and never reports it.
- **`peer-url-fallback` lists the suite's peer names** in its regex, in `semgrep/peer-url-fallback.yml`. A new
  `argus.peer` label needs its name added there, or reads of its URL go unchecked.
- **`compose-loopback`** reads `*compose*.yml` / `.yaml` (not `.github/`) with PyYAML and fails when a service
  publishes a port off loopback, uses `network_mode: host`, or has a `ports:` value it cannot read. Loopback is
  `127.0.0.0/8`, `::1`, `localhost`, or a compose default that is one of those (`${BIND:-127.0.0.1}`). An empty
  `ports:` publishes nothing and passes. `!reset` and `!override` are read as the value under the tag.
  Silence one service with `# nosemgrep: compose-loopback <reason>` on its line. Docker `run -p` /
  `--publish` is not compose YAML and is not checked.
- **The tool pins** (ruff, semgrep, pyyaml) live in the catalogue's `[tools]`. CI and the auditor both read them from there.
- **Before adding or widening a rule**, run it over every repo's `origin/dev`, and record the false positives in the PR.

## Releasing

A backward-compatible release tags `v1.MINOR.PATCH` (immutable, what Dependabot bumps consumers' SHA pins to) and
fast-forwards `v1` to it ([ADR-0011](docs/adr/0011-consumers-pin-a-sha-scripts-follow-the-called-commit.md)). Dry-run
it from one consumer's branch first. A breaking change cuts `v2.0.0` and leaves `v1` where it is.

## Gotchas

- `post-test` runs arbitrary caller-supplied shell in the test env. That's by design: keep it opt-in and empty by default.
- `uv run --no-sync` everywhere: the editable install already happened, and `--no-sync` stops uv re-resolving.
- `astral-sh/setup-uv` publishes no floating major tags after `v7`, so moving past `@v7` means a full version pin.
- New secrets must be `required: false` (fork PRs get none) and documented in the README.

## Branches

`dev` is the default branch and the base for every PR. Cut feature branches from `origin/dev` and update them by merging `origin/dev`, never `main`. Never push to `main` or open a PR against it, except the release PR from `dev`. A release fast-forwards `main` to a `dev` commit that passed CI (`git push origin origin/dev:main`), then tags it. If `main` is protected, that release is a PR from `dev` into `main`; the merge commit it leaves is the one exception to "`main` is never ahead of `dev`" (one commit, the same tree, and it is not merged back). Anything else on `main` that `dev` lacks is a mistake (`git diff origin/dev origin/main` must be empty) and `main` can no longer be fast-forwarded, so later releases are PRs too.
