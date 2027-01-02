# CLAUDE.md — argus-ci

Guidance for AI agents working in this repo. Human-facing usage, including the inputs table for each workflow, lives
in [README.md](README.md).

## What this is

**Not a package.** No `src/` and no `pyproject.toml`. Reusable GitHub Actions workflows, the suite-rules
catalogue, and the shared import-linter run. A change here reaches **every consumer at once**. Inputs and secrets
are a public API; consumers pin a release by commit SHA.

## Setup

There is no `pyproject.toml` here, so set up a local test environment with `uv`:

```bash
uv venv && uv pip install pyyaml pytest ruff
python3 -m unittest discover -s suite-rules -p 'test_*.py'
python3 -m unittest discover -s scripts -p 'test_*.py'
python3 -m unittest discover -s adr -p 'test_*.py'
```

## Argus suite
<!-- argus-suite: keep this block; argus-ci checks for it -->
This repo is part of the Argus suite. The suite map below lists every sibling and what it owns; check it before
building something a sibling may already do. **On every release, update this repo's row and capabilities in
argus-cortex's SUITE.md** (a PR to argus-cortex in the same release).

@../argus-cortex/SUITE.md

Not checked out? Read https://github.com/smk762/argus-cortex/blob/dev/SUITE.md

## Must never happen

Each row names what enforces it. An **UNENFORCED** row is a known gap: when one bites, add a check, not more prose.
Rows a check enforces (workflow inputs, hygiene, pins, suite rules, ADRs, branches) are in [INVARIANTS.md](INVARIANTS.md).

| Never | Enforced by |
|---|---|
| The "Not checked out?" link pointing at `blob/main` | `suite-check.yml`, as a **warning** until the fleet is fixed. Then make it an error |
| Release or publish (PyPI OIDC) inside a reusable workflow | PyPI refuses it (its `job_workflow_ref` check). Each repo keeps a top-level `release.yml` from argus-pkg-template |
| A secret-derived value echoed without `::add-mask::` first | **UNENFORCED** |
| A docs-check hygiene regex widened without running it over the siblings' docs first | **UNENFORCED** (it is a fleet gate: one bad pattern fails every consumer) |
| RAG, Qdrant or chat logic here (agent-composer owns rag_and_chat). A docs or eval job that needs it calls agent-composer's API | `scripts/test_check_workflows.py::Ownership` |
| A workflow or script here reading a suite service's URL (darkroom, curator, lens, comfyui, …). A reusable workflow passes the caller's through | `scripts/test_check_workflows.py::Ownership` |

## Layout

- `.github/workflows/python-ci.yml`: the reusable Python pipeline (uv, ruff, pytest, build).
- `.github/workflows/suite-check.yml`: the reusable suite-map check, plus the ADR checks: `adr/check.py` for a repo with `docs/adr/`, and `adr/decisions.py` on every PR.
- `adr/decisions.py`: its docstring is the only list of ADR triggers (SUITE.md points here). A "Must never happen" row counts across the root CLAUDE.md and INVARIANTS.md together, so moving a row between them is not a trigger.
- `.github/workflows/docs-check.yml`: the reusable docs check (CLI reference drift, published-docs hygiene).
- `.github/workflows/suite-rules.yml`: the reusable suite-rules check.
- `.github/workflows/bombadil.yml`: the reusable Bombadil UI check (static build, served locally). `bombadil-fixture/` + `bombadil-self-test.yml` prove it.
- `suite.yml`, `suite-rules-self-test.yml`, `bombadil-self-test.yml`, `self-check.yml` and `release-tag.yml` (a `v*` tag must be a `git bolt tag`; it then gets a GitHub Release from CHANGELOG.md) are this repo's own CI.
- `.bolt/`: git-bolt's `policy`, `pins.lock` (digests of the third-party action pins) and `release-signers` (ADR-0013).
- `.github/actions/pages-deploy/`: the demo deploy standard (staging from `dev`, production from a `v*` tag, or production from `dev` with `prod-from: dev`). `plan.py` decides where a run deploys and is unit-tested; change the table in the README with it.
- `.github/actions/indexnow/`: a composite action (not a workflow) that sends a static site's pages to IndexNow after a deploy. Its inputs are a public API like the workflows', but `check_workflows.py` doesn't check them: keep new inputs optional by hand.
- `secret-scan/`: gitleaks over a change's new commits, run by `suite-rules.yml`. Its docstring says what it scans and lets through.
- `suite-rules/`: the catalogue (`catalogue.toml`), semgrep rules, fixtures, and `check.py`.
- `scripts/check_workflows.py`: the hygiene and input-compatibility check.
- `fleet-check.yml`, `scripts/check_fleet.py`: weekly, every repo on the suite map calls the suite checks at a recent release.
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
- **The tool pins** (ruff, semgrep, pyyaml) live in the catalogue's `[tools]`. CI and the auditor both read them from there.
- **Before adding or widening a rule**, run it over every repo's `origin/dev`, and record the false positives in the PR.

## Releasing

Every user-facing PR adds a line under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md) (`self-check.yml` `release-notes`; `no-changelog: <reason>` in the PR body opts out). Before tagging, rename that section to
`[1.MINOR.PATCH] - YYYY-MM-DD` on `dev`: the tag's GitHub Release takes its notes from it, and a tag can't be fixed afterwards.

A backward-compatible release tags `v1.MINOR.PATCH` with `git bolt tag` (signed, [ADR-0013](docs/adr/0013-sign-releases-with-git-bolt-consumers-verify-pins.md);
immutable, what Dependabot bumps consumers' SHA pins to). The old moving `v1` tag is retired: never move or delete it ([ADR-0014](docs/adr/0014-retire-the-moving-v1-tag.md)). Dry-run
it from one consumer's branch first. A breaking change cuts `v2.0.0`. `dev` stays compatible with the latest release, `BASE` in `self-check.yml`: raise it to the new tag in the first PR after each release (`release-notes` fails until then). A deliberate break changes `BASE` to the new major in the same PR.

## Gotchas

- `post-test` runs arbitrary caller-supplied shell in the test env. That's by design: keep it opt-in and empty by default.
- `uv run --no-sync` everywhere: the editable install already happened, and `--no-sync` stops uv re-resolving.
- `_ref`, `_opens_scalar` and `_strip_comment` are copied on purpose: each reusable workflow sparse-checks-out one script, and the YAML readers differ in the forms they accept. `suite-rules/` is checked out whole, so it shares modules (`silence.py`).
- New secrets must be `required: false` (fork PRs get none) and documented in the README.

## Branches

`dev` is the default branch and the base for every PR. Cut feature branches from `origin/dev` and update them by merging `origin/dev`, never `main`. Never push to `main` or open a PR against it, except the release PR from `dev` into `main` (which is how every release lands on `main`, before tagging it). The merge commit that release PR leaves is the one exception to "`main` is never ahead of `dev`" (one commit, the same tree, and it is not merged back). Anything else on `main` that `dev` lacks is a mistake: `git diff origin/dev...origin/main` (three dots: `main` against its merge base with `dev`, as `branch-rules.yml` checks) must be empty.
