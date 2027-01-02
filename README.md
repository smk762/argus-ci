# argus-ci

Shared, reusable GitHub Actions workflows for the [Argus suite](https://github.com/smk762?tab=repositories&q=argus)
(the map of every repo is [argus-cortex's SUITE.md](https://github.com/smk762/argus-cortex/blob/dev/SUITE.md)).

The goal is one place to define the `uv` + `ruff` + `pytest` + `build` pipeline so
every repo stays in lockstep instead of drifting.

How it fits with the package template, the schema gate and the image rebuilds, with the numbers from 1,347 CI runs:
[One release pipeline for sixteen packages](https://dragonhound.dev/updates/2026-11-27-one-release-pipeline/).

## `python-ci.yml`

Reusable CI: lint (ruff), test matrix (pytest over an editable install), and a build
(`uv build`) that uploads the `dist/` artifact.

### Usage

Add a caller in the consuming repo at `.github/workflows/ci.yml`:

```yaml
name: CI
on:
  push:
    branches: [dev, main]
  pull_request:
    branches: [dev, main]

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

jobs:
  ci:
    uses: smk762/argus-ci/.github/workflows/python-ci.yml@<sha> # v1.6.0
    with:
      test-extras: "dev,server,cli"        # extras for the test install
      post-test: "uv run --no-sync argus-curator schema --check"  # optional
      # ruff-version: "0.15.16"            # optional pin
```

### Inputs

| Input             | Default              | Notes                                                        |
| ----------------- | -------------------- | ------------------------------------------------------------ |
| `python-versions` | `["3.12", "3.13"]`   | JSON array for the test matrix.                              |
| `test-extras`     | `dev`                | Extras installed before pytest, e.g. `dev,server,cli`.       |
| `ruff-version`    | `""`                 | Pin ruff via `uvx` (e.g. `0.15.16`); empty = latest.         |
| `lint-paths`      | `src/ tests/`        | Paths passed to `ruff check` / `ruff format --check`.        |
| `post-test`       | `""`                 | Extra command run after pytest with the test venv (`.venv`) active. Its `GITHUB_TOKEN` is read-only. |
| `typecheck`       | `false`              | Run mypy on `typecheck-paths` in the test env, once (first `python-versions` entry). See below. |
| `typecheck-paths` | `src/`               | Paths mypy checks. The repo's own mypy config (`[tool.mypy]`, `mypy.ini`) applies. |
| `cov-fail-under`  | `0`                  | Fail the tests below this total coverage percent (pytest-cov, over `src/` when it exists). `0` is off. |
| `test-workers`    | `0`                  | Run pytest in this many processes (pytest-xdist). `0` is one process. See below. |
| `base-import`     | `""`                 | Modules to import after an install with no extras, e.g. `argus_curator argus_curator.cli`. See below. |

### Type check and coverage floor

Both are off by default. Turn them on at the figures the repo has today, then raise them:

```yaml
    with:
      typecheck: true
      cov-fail-under: 72   # today's total, from a local `pytest --cov=src`
```

`typecheck` runs mypy (pinned in [`typecheck/check.py`](typecheck/check.py)) with the test venv's Python, so it
sees the package and its dependencies. A file with a type error fails the job unless it is listed in
`.typecheck-baseline.txt` (one repo-relative path per line, as mypy prints it; `#` starts a comment). The baseline
only shrinks: a listed file that now passes fails the job until it is removed, and on a pull request an entry the
base branch doesn't have fails it. To seed the baseline, run `mypy src/` and list the files it reports.
`cov-fail-under` uses the repo's own pytest-cov when its extras bring one, else a pinned one.

### Parallel tests

`test-workers: 4` runs the suite in four processes, one per core of a GitHub-hosted runner on a public repo. It uses
the repo's own pytest-xdist when its extras bring one, else a pinned one. Suites of a minute or more finish about three
times sooner; one of a few seconds gains nothing. Before turning it on, run `pytest -n 4` and compare the passed and
skipped counts with a plain run: a test that shares a port, a fixed path or a name that changes between runs fails.

### Optional dependencies stay optional

`base-import: "argus_curator argus_curator.cli"` installs the package with no extras, on the first of
`python-versions`, and imports each module in a process of its own. It fails when one needs an optional dependency at
import time, which the test job can't see because it installs the extras. List what has to work in a plain install: the
package, and its CLI module if the CLI isn't behind an extra.

## `suite-check.yml`

Keeps a repo on the [suite map](https://github.com/smk762/argus-cortex/blob/dev/SUITE.md) that agents
read. It fails when the repo's `CLAUDE.md` lacks the `<!-- argus-suite` block, or when `SUITE.md` has no
`| **<repo>** |` row. On a release tag it prints the row as a reminder to update it if the release changed
what the repo offers. It needs no toolchain, so UI repos use it too. Add `.github/workflows/suite.yml`:

```yaml
name: Suite
on:
  push:
    branches: [dev, main]
    tags: ["v*"]
  pull_request:
    branches: [dev, main]

jobs:
  suite:
    uses: smk762/argus-ci/.github/workflows/suite-check.yml@<sha> # v1.6.0
```

Inputs: `repo-name` (default: the repository's name), `suite-url` (default: cortex `dev`).

An action not pinned to a commit SHA fails the job, and so does a Dependabot entry with no `cooldown:`.

### Images do not run as root

The `dockerfile-user` job runs `scripts/check_dockerfile_user.py` over the caller's Dockerfiles
(not `*.jinja`, and not files under `tests/`, `fixtures/` or other vendored trees). It is
warn-first: the checker exits 1 and prints `::error::`, and the job rewrites that to `::warning::`
and exits 0. A missing script still fails.

The final stage fails when its user is unset, `root` or `0` (`1000:1000` passes, `0:0` does not).
`FROM` and `USER` are case-insensitive, and a `USER` in a builder stage does not cross an external
`FROM`. Continuations join across LF and CRLF, and a comment or blank line inside one does not end
it. A named user (`USER proof`, not a numeric uid) must be created by `useradd` or `adduser` in the
final stage or a stage it `FROM`s, with the username as that command's only operand. Options count on
either side of it, so `useradd --uid 1000 proof --shell /bin/sh` creates `proof`. `--uid 1000`,
`--uid=1000` and `-u 1000` all set the uid; any uid other than 0 counts, including `--system` with no uid. `USER node` on the
official `node` image and `postgres` on the official `postgres` image need no `useradd`. A numeric
`USER` needs none. `FROM postgres` with no `USER` is credited, because that library image already
runs as `postgres`; `FROM node` with no `USER` is not. `USER`'s value is read as Docker reads it:
quotes are removed (`USER "0"` is root), and `$VAR` / `${VAR}` expand from the `ARG` and `ENV`
defaults in scope (a global `ARG` counts once the stage declares it again). A variable with no
default fails, since a build arg can be anything.

### Architecture decision records

A repo with `docs/adr/` also gets its ADRs checked, in the format argus-cortex
[ADR-0001](https://github.com/smk762/argus-cortex/blob/dev/docs/adr/0001-record-architecture-decisions.md)
sets out. Nothing to opt into: the `adr` job skips a repo with no `docs/adr/`.

- **On every run** (`adr/check.py lint`):
  - each `NNNN-kebab-title.md` has front matter with a `status` of `proposed`, `accepted`, `superseded` or
    `deprecated`, an ISO `date`, a non-empty `deciders` list, and `supersedes`, `superseded-by` and `tags` lists;
  - its heading is `# NNNN. Title`, with the file's own number;
  - numbers are unique and run 1..N with no gap;
  - every `supersedes` / `superseded-by` number exists, both sides name each other, and an ADR that is
    superseded says `status: superseded`;
  - `docs/adr/README.md` links every ADR (and nothing that doesn't exist), and a status column in it
    agrees with each file.
- **On a pull request** (`adr/check.py immutable`): no ADR that is `accepted` at the merge base changes
  beyond its `status` (to `superseded` or `deprecated`) and `superseded-by`. It isn't deleted or renamed
  either. A change of mind is a new ADR that supersedes the old one.

`0000-template.md` and `README.md` aren't ADRs. Run it locally from an argus-ci checkout:
`python3 adr/check.py lint --root ../argus-<repo>`, and `immutable --base origin/dev`. `adr/fixtures/`
holds a passing set and one failing set per check.

### Decisions need a record

Every pull request into a branch other than `main` is checked against the ADR triggers in argus-cortex
SUITE.md's "ADRs" section (`adr/decisions.py`, job `decisions`). Release PRs into `main` are skipped:
their changes were checked on `dev`. A PR hits a trigger when it:

- adds a runtime dependency: a new name in `[project] dependencies` (pyproject.toml) or `dependencies`
  (package.json). Dev and optional dependencies, and version changes, don't count;
- adds a compose service, or a port to one, in a `*compose*.yml` / `.yaml` file;
- bumps a wire schema's major version: a `*_version` property's `default` or `const` in a
  `*schema*.json`;
- removes a public module under `src/` (no path part starting with `_`), or removes a name from a module's
  `__all__` or the whole `__all__`. In a library repo, adding a public module counts too: argus-cortex (every stage imports it) and
  argus-atlas (argus-realms imports it) are the library repos (`LIBRARIES`).
  Other services' modules have no outside importers (stages talk over HTTP), so adding one there is a refactor;
- removes or rewords a "Must never happen" statement in `CLAUDE.md`. A new row, or a change to how a row
  is enforced, isn't a change of mind;
- adds or removes a repo's row in `SUITE.md`, or changes its Kind or Port column. The description changes on
  every release and doesn't count;
- adds a reusable workflow input.

Files under a `tests/`, `test/`, `fixtures/` or `testdata/` directory never trigger. A PR that hits one
passes when it does any of these:

- adds `docs/adr/NNNN-*.md`;
- cites an ADR in its body (`ADR-0004`, or `argus-cortex ADR-0001`);
- gives a reason in its body: `no-adr: <reason>`. The reason is printed as a notice, so it's logged.

Otherwise the job fails and lists the triggers. The job reads the PR body when it runs, so after editing
the body, re-run the job. In a private repo it can't read the current body (it warns), so push a commit
instead. `adr/fixtures/decisions/` holds fixture PRs that should and shouldn't trip it.

## `docs-check.yml`

Keeps a package's published docs (`README.md` and `docs/**/*.md`, the files PyPI and the demo UIs
import) correct and clean at every commit. It runs two jobs:

- **`cli-reference`** regenerates the Typer CLI reference with
  `python -m typer <cli-module> utils docs --name <cli-name> --output <cli-output>`. It fails if the
  committed file differs or is missing. It is skipped when `cli-module` is empty, for a package with no CLI.
  It installs the package from the repo's `uv.lock` (`uv sync --frozen`, extras only) when there is one, so the reference
  is rendered by the locked Typer, the same one that generated the committed file. Without a lock it falls
  back to `uv pip install -e .`, which takes the newest Typer.
- **`hygiene`** fails on:
  - RFC 1918 and link-local IPv4 addresses;
  - `/home/<user>`, `/Users/<user>` and `/srv/...` paths;
  - email addresses, except noreply addresses, `git@` remotes and `example.com/org/net`;
  - any term on the optional `denylist` secret.

  Placeholders such as `<GPU_HOST>` or `/home/<user>` pass. Denylist terms are masked in the log, so a
  hit never prints the term.

Add `.github/workflows/docs.yml`. The UIs import at `dev` HEAD, so run it on every push to `dev` as
well as on tags:

```yaml
name: Docs
on:
  push:
    branches: [dev, main]
    tags: ["v*"]
  pull_request:
    branches: [dev, main]

jobs:
  docs:
    # it gets a secret, so pin it (Versioning)
    uses: smk762/argus-ci/.github/workflows/docs-check.yml@<sha> # v1.6.0
    with:
      cli-module: argus_curator.cli   # omit for a package without a CLI
      cli-name: argus-curator
      install-extras: cli             # whatever the CLI needs to import
    secrets:
      denylist: ${{ secrets.DOCS_DENYLIST }}   # optional
```

To regenerate the reference locally, run `uv run python -m typer argus_curator.cli utils docs --name argus-curator --output docs/cli.md`.

| Input            | Default       | Notes                                                                      |
| ---------------- | ------------- | -------------------------------------------------------------------------- |
| `cli-module`     | `""`          | Module holding the Typer app; empty skips `cli-reference`.                 |
| `cli-name`       | `""`          | Command name shown in the reference. Required with `cli-module`.           |
| `cli-output`     | `docs/cli.md` | Committed path of the reference.                                           |
| `install-extras` | `""`          | Extras needed to import the CLI, e.g. `cli`.                               |
| `python-version` | `3.13`        | Python used to import the CLI.                                             |
| `allow-pattern`  | `""`          | Regex. A finding whose matched text matches it is ignored (for false positives). A `denylist` hit never is. |

Secret: `denylist` (optional). It holds newline-separated private terms, matched case-insensitively. It is
never committed. A secret is not passed to pull requests from forks, so the denylist is skipped there, and
the job says so with a warning. It gives the same warning wherever the secret is unset.

## `bombadil.yml`

Property-based UI testing with [Bombadil](https://github.com/antithesishq/bombadil) against a
static build of a demo UI, lifted from argus-studio's PR job (argus-studio#240/#241). It builds the
UI, serves the build on `127.0.0.1:4173` and lets Bombadil drive a browser around it at random
(clicks, typing, scrolling, back/reload) for `time-limit`, checking the UI's spec in every state.
On a violation it uploads the `bombadil-output` trace and writes the replay commands to the job
summary.

The build is served the way a `trailingSlash` export and Cloudflare Pages resolve routes: `/x/` →
`x/index.html`, and `/x` → `x`, `x/index.html` or `x.html`. Anything else is a 404, so a missing
asset fails `noHttpErrorCodes`.

**Only point it at a static or mock-backed build.** Random clicks press any delete, purge or move
button a live backend offers. The UI needs a backend-free build command, a spec, and
`@antithesishq/bombadil` as a devDependency at `bombadil-version` (the spec imports it).

```yaml
jobs:
  bombadil:
    uses: smk762/argus-ci/.github/workflows/bombadil.yml@<sha> # v1.6.0
    with:
      working-directory: web
```

| Input               | Default                | Notes                                                                           |
| ------------------- | ---------------------- | ------------------------------------------------------------------------------- |
| `working-directory` | `.`                    | Directory holding the UI's `package.json`.                                      |
| `node-version`      | `22`                   | Node for `npm ci` and the build.                                                |
| `build-command`     | `npm run build:static` | Builds the static UI into `serve-dir`.                                          |
| `serve-dir`         | `out`                  | Build output, relative to `working-directory`.                                  |
| `specification`     | `bombadil/spec.ts`     | Bombadil spec, relative to `working-directory`.                                 |
| `time-limit`        | `3m`                   | How long Bombadil explores. Keep it well under `timeout-minutes`.               |
| `bombadil-version`  | `0.7.10`               | Version the action runs; match the devDependency.                               |
| `instrument-javascript` | `files,inline`     | JavaScript Bombadil instruments. Instrumenting inline scripts changes their bytes, so a page with a hash-based CSP blocks them and never hydrates: use `files` for one. |
| `exit-on-violation` | `true`                 | Stop at the first violation (a PR gate); `false` keeps exploring (a long run).  |
| `continue-on-error` | `false`                | Report a violation (summary, trace, `violations` output) with the job still green, while a new spec beds in. The job still fails when Bombadil fails without recording a violation (a bad version, a spec that doesn't load, a crash before any violation). |
| `timeout-minutes`   | `20`                   | Job timeout.                                                                    |
| `runs-on`           | `'["ubuntu-latest"]'`  | Runner label(s) as a JSON array. Keep the default on public repos; private repos may opt into a self-hosted runner such as `'["self-hosted", "linux", "x64", "bombadil"]'`. |

Output: `violations`, the space-separated names of the violated properties (empty when none).
`bombadil-self-test.yml` runs it on `bombadil-fixture/`: the clean build must pass, and a build that
logs a console error must report `noConsoleErrors`.

### Self-hosted Bombadil runner image

For **private** repos that want to offload Bombadil runs off billed GitHub-hosted minutes,
`runners/bombadil/Dockerfile` builds `ghcr.io/smk762/argus-ci-bombadil-runner:latest` (an ephemeral,
non-root `myoung34/github-runner:ubuntu-noble` image with Chromium's shared libraries, `curl` and `jq`).
See `runners/bombadil/compose.example.yml` for a template. Never attach a self-hosted runner to a public
repo: fork PRs would run arbitrary code on the host.

## `suite-rules.yml`

Lint rules that each eliminate a class of mistake found across the suite (missing timeouts,
request input reaching the filesystem or an outbound URL, secrets compared with `==`…). The
catalogue is [`suite-rules/catalogue.toml`](suite-rules/catalogue.toml): every rule names its
finding class and has a positive and a negative fixture, and
`suite-rules-self-test.yml` proves each one fires on the first and stays silent on the second.
ai-code-auditor scans with the same catalogue, so its findings and CI agree.

It's opt-in. Existing violations are recorded in the repo's `.suite-rules-baseline.json`: CI fails
on **new** violations only, and the baseline may only shrink compared with the base branch (on a push, the
previous commit): no rule's total may grow, so a renamed file or an edited line only needs the baseline regenerated.

```yaml
jobs:
  suite-rules:
    uses: smk762/argus-ci/.github/workflows/suite-rules.yml@<sha> # v1.6.0
```

To adopt it, write the baseline from an argus-ci checkout and commit it with the job:

```bash
RUFF="uvx ruff@0.15.16" SEMGREP="uvx --from semgrep==1.188.0 semgrep" \
  python3 suite-rules/check.py baseline --root ../argus-<repo>
```

To silence one hit for a reason, add `# noqa: <code>` (ruff rules) or `# nosemgrep: <rule-id>`
on that line, with the reason in the comment. When you fix baselined hits, run `baseline` again: the
check fails until the file drops them.

When the catalogue gains a rule, a repo with existing hits regenerates its baseline in a pull request.
The baseline records the rules it was written with, so a rule the base branch's baseline has never
seen may enter with its hits once. After that it only shrinks, like the rest. Write the baseline with
`check.py baseline`, not by hand: the check fails when a baseline takes a new rule's hits without
recording the rule, or stops recording a rule that the base branch's baseline records (so keep the
file even when it is empty).

The committed baseline has to match the release you pin
([ADR-0016](docs/adr/0016-a-baseline-matches-its-catalogue-and-its-scan.md)): the check fails when it doesn't record
every rule in the catalogue, or still holds a hit that is fixed. So a pull request that bumps argus-ci past a new rule
regenerates the baseline too. A repo with no baseline file passes with a warning. Commit one even with no hits:
without it, the pull request that first adds one can add any.

### The service directory rules

Two conventions keep the suite's service directory complete (argus-cortex#212). They run in every
repo that calls the workflow, whatever its kind: a UI or stack repo's compose file runs services too.

- **`service-peer-label`**: every service in a compose file (`*compose*.yaml` / `.yml`) carries an
  `argus.peer` label, the name argus-iris's directory lists it under. The label may be a mapping or
  a `key=value` list, on the service or in an anchor it merges (`<<: *service`). A repo with no
  compose file has nothing to check.
  - The rule doesn't guess which containers are peers. One that isn't (a third-party image, a
    one-shot CLI or test container, a trainer, a Wyoming bridge, a web UI) says so on its own line:

    ```yaml
    services:
      kubo:  # nosemgrep: service-peer-label  third-party image (IPFS)
        image: ipfs/kubo:v0.43.1
    ```

  - An overlay file is read with the files beside it. An entry in `compose.build.yaml` for a
    service that `compose.yaml` in the same directory labels is that same container and passes. An
    entry with no `image`, `build` or merged anchor only adjusts a service and isn't checked.
- **`handrolled-health`**: a Starlette or FastAPI app serves `/health` through
  `argus_cortex.service.install_health`, not a route of its own (`@app.get("/health")`,
  `add_api_route`, `add_route`, `Route("/health", ...)`). A guard in front of the app that answers
  its own body for `/health`, as argus-echo's does, registers no route and passes. Calling a peer's
  `/health` is not a route either.

The rule can't tell that an app serves no `/health` at all, or that `argus.peer` names the right
peer. `argus.port` on a container that publishes several ports isn't checked.

### Peer URLs

**`peer-url-fallback`** (argus-cortex#209) keeps every peer reachable through its suite-wide
`ARGUS_<PEER>_URL`. A service that calls another resolves its URL with
`argus_cortex.peers.peer_url("<peer>", "<STAGE>_<PEER>_URL")` (or `resolve_peer`, or `apeer_url` on
an event loop): its own variable first, then the suite-wide one, read through the suite settings
file, with `off` and a malformed URL handled the suite's way. The rule flags a peer URL variable
read any other way:

- `os.environ.get(...)`, `os.environ[...]`, `os.getenv(...)`, `settings.get(...)`, or `.get` /
  `[...]` on an env mapping passed in;
- a pydantic `Field(alias=...)` or `Field(validation_alias=...)`, or an `AliasChoices(...)` naming it.

The name may be given directly or through a module constant (`URL_ENV = "..."`). It's a peer URL
variable when it ends in `<PEER>_URL` for a peer the suite runs (an `argus.peer` label, plus
`comfyui`, `ollama` and `echo`), with or without a stage prefix (`ARGUS_CURATOR_NUDENET_URL`,
`LENS_OCR_URL`, `DARKROOM_URL`). The peer names are listed in
`suite-rules/semgrep/peer-url-fallback.yml`: add one there when a new `argus.peer` label appears.
The suite-wide `ARGUS_<PEER>_URL` itself passes, as do URLs that name no peer (`S3_ENDPOINT_URL`,
`CORTEX_PG_URL`, `ARGUS_GPU_BROKER_URL`).

A variable that holds something other than a peer's base URL (a stream endpoint with its path, a
`wyoming://` address) takes a reasoned `# nosemgrep: peer-url-fallback` on its line.

The rule doesn't see a read through a repo's own helper (`_env("DARKROOM_URL")`), a CLI option's
`envvar=` (typer, click), or a pydantic-settings field named by `env_prefix`.

### Admin checks that fail open

**`admin-fail-open`** (ai-code-auditor#771, class `fail_open`, a guard) sends every admin or access check to
`argus_cortex.auth`: `bearer(...)`, closed while its token is unset, or `admin_bearer(listen_host=...)` for the
suite's one dev opt-out (`ARGUS_ADMIN_INSECURE=1`, honoured only while the token is unset and the server listens and
is published on loopback). Outside `argus_cortex/`, it flags:

- `bearer(..., open_when_unset=<anything but False>)`, and `api_token(..., open_without_token=True)` with a literal
  `True` (computed from the bind, as `is_loopback_host(host)`, passes; `api_token_required` only reports the state);
- the opt-out read by hand: a `"ARGUS_ADMIN_INSECURE"` or `"ARGUS_ADMIN_OPEN"` string literal (the second is the
  deprecated name), except inside a declared `Setting(...)`;
- a `if not <token>:` branch that returns (anything but `False`) in a function that then compares a credential
  (`compare_digest`, `check_bearer`, `enforce_role`), unless the branch is only an `if opt_out():` that returns and then
  a `raise` (argus-echo's clone routes: closed by default). The opt-out is a call with no arguments to a function whose
  name holds `insecure` or `opt_out`. The rule does not check that the function is limited to loopback, so a reviewer must;
- a credential check under `if <token>:` with no `else`, unless that branch returns bare when the check passes
  (then falling through is the refusal).

A token-named value is one whose name holds `token`, `secret` or `api_key`. The rule reads Python only: the old flag
name in compose files, `.env.example` and docs is renamed by hand (argus-cortex `docs/paved-roads.md`, section 3). It
doesn't see a check through a repo's own compare helper, or a multi-token check (argus-echo's clone consumers) that
cortex has no helper for yet: those stay in the baseline. The rest of `fail_open` (bind and CORS exposure, a missing
verdict counted as a pass, empty allow-lists, a dependency error read as a pass) is per-instance logic, not this rule.

### Paths joined from data

**`data-path-join`** (ai-code-auditor#771, class `path_traversal`, a guard) covers what `request-path-to-fs` can't
see: a path built from a value that came from data rather than from a request. It reports a value read in the same
function from parsed JSON, YAML or TOML, a CSV row, a database row (`fetchone` / `fetchall`), an HTTP response body
(`.json()`), a process's output (`check_output`, `run(...).stdout`, `communicate()`) or a file's text (`read_text`,
`readlines`), when it is joined under a root (`root / x`, `os.path.join(root, x)`, `Path(root, x)`, `joinpath`,
`with_name`, a string with text ahead of it) and the path reaches the filesystem (`open`, a read or a write, `unlink`,
a move or a copy, `mkdir`, `exists`, `is_file`, `stat`). A root read from data and joined with a literal is not a
join of data, and neither is a data path used whole (a configured model path).

Only `argus_cortex.fs` clears a value, resolved through the imports (`from argus_cortex.fs import safe_join`,
`from argus_cortex import fs`, an alias): `safe_join`, `safe_name` or `safe_basename` called on it, `is_within` as a
guard that raises, returns or continues, or around the use. A function of the same name from anywhere else clears
nothing. A containment check written on the resolved path (`p.resolve().is_relative_to(root)`, `relative_to`,
`commonpath`) and an allow-list guard still count. `request-path-to-fs` takes the same validators: neither rule
trusts a function by its name.

Semgrep's taint runs within one function here, so a value that reaches the join as a parameter of another function
(a finding's path handed to a reader, a patch's file list) is not seen; nor is a slice of the value (`line[3:]`).

It skips test files (`tests/`, `test_*.py`, `*_test.py`, `conftest.py`) and anything under a `scripts/` directory at
any depth (ai-code-auditor#791). A module named `scripts.py` is still checked.

### Path joins across functions

**`inter-path-join`** (ai-code-auditor#791, class `path_traversal`, a guard) covers what `data-path-join` can't: a value
that reaches the join as a parameter, or a join in one function whose path is opened in another. It is a stdlib AST
check, `suite-rules/inter_path_join.py`. It treats these as data: a parameter named like a path or an id
(`file_path`, `rel`, `pack_id`, `session`, `name`), a dict key or attribute of that kind (`row["path"]`, `job.id`),
and parsed data. It reports one that is joined under a root and reaches the filesystem, in the same function or
through a helper in the same file.

It leaves alone:

- a value checked first, on every path to its use: `argus_cortex.fs` (`safe_join`, `safe_name`, `safe_basename`,
  `is_within`), a `fullmatch`, an allow-list, or a containment check on the resolved path that raises, returns or
  continues. `Path(x).name` and `.resolve()` alone don't count: `Path("..").name` is `..`;
- a value checked by the file's own containment helper, recognised by its body, or used only inside `if name in ALLOWED:`,
  `if RE.fullmatch(name):` or a conditional expression that checks it;
- a parameter named like a root (`root`, `out_dir`, `cache_dir`) or annotated `int`, `UUID` and the like, an
  `ALL_CAPS` constant, and entry names from `os.walk`;
- test files and anything under `scripts/`, as `data-path-join` does.

A helper in another module is not followed. Silence one line with `# nosemgrep: inter-path-join <reason>`.

### Credentials over plain HTTP

**`credential-plain-http`** (argus-ci#164, class `secret_exposure`, a guard) reports a credential header
(`Authorization`, `X-API-Token`, `X-API-Key`, `Cookie`, ...) written by hand on a request whose URL nothing in the file
judges, since a plain `http://` URL sends the token in the clear. For a suite peer use
`argus_cortex.peers.peer_auth_headers(name, url)`; otherwise send the header only when
`argus_cortex.net.plaintext_credential_host(url)` is `None`.

It leaves alone a literal `https://` or loopback URL, a function that makes that check itself or through a helper in the
same file, test files and `scripts/`. A check made in another file (a settings validator) isn't seen: put
`# nosemgrep: credential-plain-http <reason>` on the header's line. Logged, stored or default secrets, credentials in a
URL or body, and headers kept across a redirect are not covered.

### Reads with no size cap

**`unbounded-read`** (ai-code-auditor#771, class `unbounded_resource`, a guard) reports outside data read whole into
memory: `await request.body()`, `.json()` or `.form()`, or a joined `.stream()`, in a route handler; `await
upload.read()` on an `UploadFile`; `urlopen(...).read()`; `ZipFile.read(...)`; and `TarFile.extractfile(...).read()`.
Read it through `argus_cortex.limits` (`read_body`, `read_upload`, `read_response`, `read_member`) or fetch it with
`argus_cortex.net.fetch`.

It leaves alone a read that passes its own cap (`.read(n)`, except on an archive member, where `read_member` is the
fix), a stream loop that stops on a size, and test files. It can't see middleware, so a handler already behind
`argus_cortex.server.BodyCap` says so: `# nosemgrep: unbounded-read <reason>`.

### Child processes with no timeout

**`subprocess-timeout`** (ai-code-auditor#1146, class `missing_timeout`, a guard) reports a wait on a child process
that can last forever: `subprocess.run`, `call`, `check_call` or `check_output` with no `timeout=`, and
`.communicate()` or `.wait()` with none on a `Popen` made in that function or taken as a parameter annotated
`Popen` (`Popen[bytes]`, `Popen | None` and `Optional[Popen]` too). `timeout=None` counts as none. After a kill, wait
again with a timeout: a grandchild can hold the pipe open.

It leaves alone a call that passes `**kwargs`, which may carry the timeout, a timeout given as a variable, asyncio's
processes, and test files. A wait meant to last as long as the child takes `# nosemgrep: subprocess-timeout <reason>`.

### Fixed temporary paths

`predictable-tmp` (ruff S108) reports a fixed `/tmp` path. It skips test files (`tests/`, `test_*.py`,
`*_test.py`, `conftest.py`), where such a string is usually a value that is compared and never opened. A test that
does create a fixed `/tmp` file is not reported either.

### Published ports

**`compose-loopback`** reads every `*compose*.yml` / `*compose*.yaml` (not under `.github/`) as YAML and
fails when a service publishes a port off loopback, sets `network_mode: host`, or has a `ports:` value
the check cannot read. Loopback is `127.0.0.1` (any other `127.0.0.0/8` address), `::1` and `localhost`.
A compose default counts when the variable is unset: `"${BIND:-127.0.0.1}:8080:80"` and
`"${PUBLISH:-127.0.0.1:8080}:8080"` pass; `"${BIND}:8080:80"` and `"${BIND:-0.0.0.0}:8080:80"` do not.
An empty `ports:` publishes nothing and passes. A port with no host address (`"8080"`, `"8080:80"`, or
long syntax with no `host_ip`) is published on every interface, including when the host port is
ephemeral. `network_mode: host` fails even if the ports themselves are loopback, because Docker ignores
`ports` and shares the host network.

The file is parsed with PyYAML (the catalogue's `pyyaml` pin), so an inline list, a quoted or bare
entry, the long syntax (`target` / `published` / `host_ip`) and a later entry are all read. A `ports:`
value that is not a list, and a compose file that is not valid YAML, fail the check instead of being
skipped. Anchors merged with `<<:` are part of the service. Compose's `!reset` and `!override` are
read as the value under the tag; any other local tag fails the file. To allow one service, put
`# nosemgrep: compose-loopback <reason>` on the service's line or on the port's line.

Docker `run -p` / `--publish` in a Makefile or a script is not compose YAML, so this rule does not
read it.

| Input | Default | Meaning |
|---|---|---|
| `rules-ref` | `job.workflow_sha` | argus-ci ref the catalogue is read from; defaults to the commit the reusable workflow was called at. |
| `paths` | `.` | Space-separated paths to scan. |

Tool versions are pinned in the catalogue (`[tools]`). *Convention* rules enforce a code shape; the
auditor doesn't count their hits as findings:

- `silent-except`: a deliberate swallow must say so (`contextlib.suppress(...)` with a comment), so
  the real silent failures stand out.
- `sibling-checkout-read`: no path into a sibling repo's checkout (`../argus-x`, `/home/<user>/argus-x`,
  `.parent / "argus-x"`). Repos talk over HTTP or a versioned schema (SUITE.md's shared rules).
- `cortex-copy`: no local copy of a helper cortex ships (`safe_join`, `safe_name`, `env_flag`,
  `WriteGuard`, `limits.read_upload`, `DEFAULT_EXPOSED_LABELS`). Import it from `argus_cortex`. An upload reader needs
  the name and a body that reads the upload itself, so a wrapper around cortex's `read_upload` that maps `TooLarge` to
  a 413 is left alone.
- `cortex-fs-copy`: no copy of `argus_cortex.fs.safe_join` under another name: a function named like a path helper
  (`_inside`, `_within`, `_resolve_within`, `resolve_under_root`, `contained`, `_confined`, `_confine_folder`, ...)
  that resolves a path, checks it is under a root, and hands it back or raises. A predicate (`-> bool`) is left
  alone, because whether it means "must be inside" or "must be outside" depends on its caller, and `is_within`
  answers False for a path it can't resolve. So are a lexical helper that never resolves (a git-tree path, a storage
  key), a wrapper that calls `argus_cortex.fs`, and archive extraction (ai-code-auditor#780's oracle). It is a rule of
  its own, not part of `cortex-copy`, so its hits may enter a baseline once.
- `cortex-util-copy`: no local copy of a utility cortex ships: the current UTC time (`timestamps.utc_now` /
  `utc_now_iso`), a `[0, 1]` clamp of one value (`numeric.clamp01`), a sha256 digest (`hashing.sha256_hex` /
  `sha256_file` / `sha256_cached`), an atomic write or directory fsync (`fs.write_atomic` / `fsync_dir`), or a
  one-argument env flag under another name (`server.env_flag`). It needs both the name and the body, so a wrapper
  that calls `argus_cortex`, a clamp to another range, a keyed digest and a flag with a default are left alone. A copy
  that differs from cortex on purpose stays, with `# nosemgrep: cortex-util-copy <reason>` on its `def` line. Its own
  rule, so its hits may enter a baseline once (ai-code-auditor#771).
- `cortex-private-import`: no import of a private module or name of `argus_cortex` (`argus_cortex.moderation._http`,
  `from argus_cortex.net import _opener`), at the top of a file or inside a function. Import a public name; if cortex
  has none, make it public there rather than copying it. A public name under a private alias
  (`render_schema as _render_schema`) and dunders (`__version__`) are fine. It doesn't see an attribute read off an
  imported module. Its own rule, so its hits may enter a baseline once.
- `cortex-read-copy`: no local copy of a reader cortex ships: a timestamp parser (`argus_cortex.parse_iso`) or a JSON
  Lines reader (`read_jsonl`, or `jsonl_rows` for text in hand). It needs both the name (`_parse_ts`, `read_jsonl`,
  ...) and the body, so a call to cortex, and a parser of something other than a date, are left alone. One that differs
  on purpose, such as raising on a bad value, stays with `# nosemgrep: cortex-read-copy <reason>` on its `def` line.
  One-line calls (`datetime.now(UTC).isoformat()`, `hashlib.sha256(x).hexdigest()`) are not reported.
- `jsonl-splitlines`: JSON Lines text isn't split with `splitlines()`, which also breaks at U+2028, U+2029 and U+0085.
  `json.dumps(..., ensure_ascii=False)` writes those as they are, so the record is cut in two. Use `read_jsonl`,
  `jsonl_rows` or `split("\n")`. It fires only where the same loop or comprehension parses the line, and not on
  `read_bytes().splitlines()`, which breaks at `\n` and `\r` alone.
- `inline-atomic-write`: no temporary file written with `write_text` or `write_bytes` and then renamed over its target;
  use `argus_cortex.fs.write_atomic`. A file another program or library wrote (ffmpeg, an image encoder) is left alone.
- `http-middleware`: no `BaseHTTPMiddleware` or `@app.middleware("http")`, which buffer streamed bodies. Use
  `argus_cortex.server`'s `WriteGuard`, `HostGuard` or `BodyCap`, or a plain ASGI middleware.
- `insightface-import`: InsightFace is imported only by the server that wraps it, argus-retina's faces server, which
  waives its import. Everything else calls `POST /faces`.
- `dockerfile-user-copy`: no test file reimplements the Dockerfile `USER` / `useradd` parser
  (`tests/`, `test_*.py`, `*_test.py`, `*.test.ts`). The shared check is
  `scripts/check_dockerfile_user.py` (the suite-check `dockerfile-user` job). A check of a uid,
  gid or home that the shared check does not cover stays, with
  `# nosemgrep: dockerfile-user-copy <reason>` on its `def` line.
- `model-call-bypass`: a model endpoint (`/chat/completions`, `/api/chat`, `/api/generate`,
  `/v1/completions`) is called through `argus_cortex.backends.RemoteBackend`, not an HTTP client of
  the stage's own, so the call gets the suite's retry policy, error wrapping and tracing. It flags a
  string ending in one of those routes (directly, or built into an f-string, a concatenation or a
  local) that reaches the URL of an `httpx` / `requests` / `aiohttp` call, a client's
  `request(method, url)`, or `urllib.request`, outside a `RemoteBackend` subclass. Serving the
  route (`@router.post("/chat/completions")`) is not a call. It doesn't see a URL kept on `self` and
  posted from another method, or a call through a repo's own `post(...)` helper. Provider SDKs
  (`openai`, `anthropic`) are out of scope. A call that isn't asking a model for text (an Ollama
  `keep_alive` to load or unload one) takes a reasoned `# nosemgrep: model-call-bypass`.

### Agent instruction stubs

**`agent-instruction-owners`** (argus-cortex#333) keeps `AGENTS.md` and
`.cursor/rules/agent-coding-packs.mdc` from changing without an owner. When either file is at the
repo root, `.github/CODEOWNERS` must match it with at least one owner (`@user`, `@org/team`, or an
email). A repo with neither file is skipped.

The last matching pattern wins. `/AGENTS.md` matches only the root file; `AGENTS.md` matches that
name in any directory; `*`, `*.md` and `/.cursor/rules/` match the way gitignore does (`*` does not
cross `/`, a trailing `/` covers the directory). A `#` comment is not a pattern, and a pattern with
no owner leaves the file unowned unless the line is in a `[Section] @owner` block, which supplies
the owner. `!` does not take an owner away. To allow one file, put
`# nosemgrep: agent-instruction-owners <reason>` on the line the hit reports.

### Entry points

**`entrypoints-on-top`** (argus-cortex#332) keeps `cli`, `server` and `__main__` above the library.
It runs when a package under `src/<pkg>/` (or the package named by `.importlinter`'s
`root_package`) has one of those as `<stem>.py` or `<stem>/__init__.py`. A UI, docs or workflow
repo, and a library with none of the three, is skipped.

A public library module, including the package `__init__.py` and modules nested under it, must not
import an entry point that exists. Entry points may import each other. A top-level module whose
name starts with `_` is outside the check (`__main__` is an entry point, not a private module).
The check sees a direct import: `import <pkg>.cli`, `from <pkg>.cli import ...`, `from <pkg> import cli`,
and the same with a relative import. An `ignore_imports` line of the contract covers that direct
import, the way import-linter's baseline does.

`.importlinter` must have `[importlinter:contract:entrypoints-on-top]`, in either shape the suite
already uses:

- `type = forbidden` (cortex, forge, lens). `forbidden_modules` is exactly the entry points that
  exist, so a name with no file yet is not listed (import-linter errors with "Module does not
  exist"). `source_modules` lists every other public top-level module. A private module may be
  listed and does not have to be. The root package is not a source: naming it includes the entry
  points, and import-linter then skips the overlap. `as_packages = false`,
  `allow_indirect_imports = true`, and a wildcard are refused.
- `type = layers` (scout). `containers` is the package. The entry points share the top layer, a
  missing name is only `(name)`, and every public top-level module is in a lower layer.

To allow one import, put `# nosemgrep: entrypoints-on-top <reason>` on its line. `check.py scan`
prints which module is missing or which import crossed the line.

### Test prompts

The same job holds every prompt a repo's tests send to a reviewed allowlist, so no sexual, violent
or illegal text is committed as a test prompt. `check.py prompts` collects the strings given to a
`prompt`, `user_prompt`, `negative_prompt`, `negative` (or `*_prompt`) keyword, dict key or variable
in test files, and the same keys in `*.jsonl` under `tests/` or `eval/`. Each one must be a line of
the repo's `.suite-prompts-allowlist.txt`, so a new prompt shows up in review as its own line.

It's opt-in: the step runs once the allowlist exists. To adopt, review the prompts it finds and commit
the file:

```sh
python3 suite-rules/check.py prompts --root ../argus-<repo> --write
```

Pass extra paths to scan in full, test or not (`check.py prompts --root . demo/`).
### Secrets in new commits

The same job runs [gitleaks](https://github.com/gitleaks/gitleaks) over the commits a change adds
(`secret-scan/check.py`), each one and not only the final files: a key added and then removed in one pull request is
published all the same. Nothing to set up, and what the history already holds does not fail it.

A 64-digit hex value that is the sha256 of a file in the same commit is left out, so vendoring manifests and docs pins
pass. For any other false alarm, put `gitleaks:allow` and the reason in a comment on the line, or, in a file that takes no
comments, add the fingerprint the check prints to `.gitleaksignore`. A repo's own `.gitleaks.toml` is not read.

If the hit is real, revoke the key first: it is public once pushed.

## `import-contracts.yml`

Runs [import-linter](https://import-linter.readthedocs.io/) (`lint-imports`) on the caller's
`.importlinter`. A repo without that file is skipped: committing the file is how a repo opts in. It takes
no inputs. This is the shared run for the contracts in ai-code-auditor#57. Each repo's own `.importlinter`
is a separate change.

```yaml
jobs:
  import-contracts:
    uses: smk762/argus-ci/.github/workflows/import-contracts.yml@<sha> # v1.6.0
```

Set `include_external_packages = True`. The package's dependencies then need not be installed: import-linter
still records those imports, and a contract may forbid one. The package itself is found on `PYTHONPATH`
(`src/` when that directory exists, then the repo root), not by installing it. The import-linter version
is `IMPORT_LINTER` in `import-contracts/check.py`.

On a pull request, `ignore_imports` may only shrink against the base branch. Removing a line passes, and so
does rewriting one with different spacing or a trailing comment. Adding a line fails, including a line added
so a broken contract stays green. No `.importlinter` on the base branch is first adoption: the lines may be
introduced once, and from then on they only shrink. Deleting the file is opting out.

`import-contracts/fixtures/` holds a contract that is kept, one that is broken, an import of a package that
is not installed, and ratchet pairs that shrink, grow, stay, and adopt. `import-contracts-self-test.yml`
runs those and runs this workflow on argus-ci, which has no `.importlinter`.

## `actions/pages-deploy` (composite action): the demo deploy standard

Every hosted demo (`*.dragonhound.dev`, Cloudflare Pages) deploys through this action, so the rules live in one place:

| Run | `prod-from: tag` (the standard) | `prod-from: dev` (a repo still iterating fast) |
|---|---|---|
| A `vX.Y.Z` release tag (a pre-release such as `v1.2.0-rc1` deploys nothing) | **production**: Pages branch `main`, the custom domain, then IndexNow | nothing |
| A `dev` commit that passed CI | **staging**: Pages branch `dev`, at `https://dev.<project>.pages.dev` (noindex) | **production** |
| A manual run on another branch | **preview** of that branch, on pages.dev | **preview** |
| Anything on `main` | nothing: production comes from a tag | nothing |

It also refuses a run that is no longer the newest (dev moved on, or a newer release exists) and fails when it can't read the repo's tags to tell, skips with a notice when
the Cloudflare secrets aren't set, uploads with a pinned wrangler, and fails unless the deployment, and on production
the custom domain, serves this commit (`/deploy.txt`, written into the build). A staging or preview build without
Cloudflare's `X-Robots-Tag: noindex` is a warning.

Moving a repo from `prod-from: dev` to `tag` is a one-line change, made **with a release**: the first tag after it
is what production serves, so cut it from the `dev` commit you want live.

```yaml
name: Deploy demo
on:
  workflow_run: { workflows: [CI], types: [completed], branches: [dev] }
  push: { tags: ["v*"] }
  workflow_dispatch:
permissions:
  contents: read
jobs:
  deploy:
    if: github.event_name != 'workflow_run' || (github.event.workflow_run.conclusion == 'success' && github.event.workflow_run.event == 'push')
    runs-on: ubuntu-latest
    timeout-minutes: 20
    concurrency: { group: "pages-${{ github.ref }}", cancel-in-progress: true }
    steps:
      - id: plan
        # it gets the deploy token (Versioning)
        uses: smk762/argus-ci/.github/actions/pages-deploy@<sha> # v1.6.0
        with:
          step: check
          prod-from: tag
          cloudflare-api-token: ${{ secrets.CLOUDFLARE_API_TOKEN }}
          cloudflare-account-id: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}
      - if: steps.plan.outputs.go == 'true'
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with: { ref: "${{ github.event.workflow_run.head_sha || github.sha }}", persist-credentials: false }
      # ... the repo's own build, each step `if: steps.plan.outputs.go == 'true'` ...
      - if: steps.plan.outputs.go == 'true'
        # it gets the deploy token (Versioning)
        uses: smk762/argus-ci/.github/actions/pages-deploy@<sha> # v1.6.0
        with:
          step: deploy
          environment: ${{ steps.plan.outputs.environment }}
          branch: ${{ steps.plan.outputs.branch }}
          dir: web/out
          project: argus-quarry
          site: https://quarry.dragonhound.dev
          cloudflare-api-token: ${{ secrets.CLOUDFLARE_API_TOKEN }}
          cloudflare-account-id: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}
```

A site's own extra checks (a tile, a route) go after the deploy step, against `steps.<deploy>.outputs.url`. A
deploy through this action needs no separate `actions/indexnow` steps.

## `actions/indexnow` (composite action)

Sends a static site's pages to [IndexNow](https://www.indexnow.org/) (Bing, Yandex, Seznam, Naver and others) after a
deploy, so they are crawled without waiting for a sitemap read. Call it twice in the deploy job, gated like the upload:

```yaml
      - uses: smk762/argus-ci/.github/actions/indexnow@<sha> # v1.6.0
        with: { step: key, dir: web/out }           # before the upload: writes web/out/<key>.txt

      # ... wrangler pages deploy web/out ...

      - uses: smk762/argus-ci/.github/actions/indexnow@<sha> # v1.6.0
        with: { step: submit, dir: web/out, site: https://quarry.dragonhound.dev }
```

| Input | Default | |
|---|---|---|
| `step` | (required) | `key` or `submit` |
| `dir` | (required) | The built directory, as uploaded |
| `site` | `""` | The origin; required for `submit` |
| `key` | dragonhound.dev's key | Public by design: IndexNow checks `<site>/<key>.txt` |

It sends every `.html` page in `dir` except 404 pages, `_`/`.` directories, fragments with no `<html>` and `noindex`
pages (`robots`, or one engine's crawler such as `googlebot` or `bingbot`), using a same-host canonical as the URL. It waits for the key file to go live, sends a given set of URLs at
most once a day (an actions cache entry), and never fails the job: a refusal is a warning, retried next deploy.

## `branch-rules.yml`

Checks the branch rules in CLAUDE.md's "Branches" section: `dev` is the base of every PR, `main` is never
ahead of `dev`, and a branch does not carry a commit that exists only on `main`. The same idea is what
ai-code-auditor enforces for itself (its `branch-rules.yml`, from ai-code-auditor#123). This is the shared
workflow. It takes no inputs.

```yaml
name: Branch rules
on:
  pull_request:
    types: [opened, synchronize, reopened, edited] # edited: a PR retargeted to main is checked again
  push:
    branches: [dev, main]

permissions:
  contents: read

jobs:
  branch-rules:
    uses: smk762/argus-ci/.github/workflows/branch-rules.yml@<sha> # v1.6.0
```

Three jobs, from `branch-rules/check.py`:

- **`pr-base`** runs on a pull request. The only PR that may target `main` is the release PR from this
  repo's `dev`. A fork's branch named `dev` does not count.
- **`main-tree`** requires `main`'s tree to match `dev` at their merge base. A fast-forward release passes,
  and so does a release merge (one commit on `main`, the same tree). A hotfix pushed to `main`, or a release
  merge that carried a change made only on `main`, fails. Comparing the two tips would fail whenever `dev`
  has unreleased work.
- **`no-main-ancestry`** requires that the branch carry no commit reachable from `main` and not from `dev`.
  Cutting it from `main`, or merging `main` into it, after a release merge fails. A push to `main` is not
  checked here: that commit is the release merge, and `main-tree` covers the tree. A cherry-pick of a
  main-only change is a new commit, so this job stays quiet; `main-tree` fails if the change is still only
  on `main`. A back-merge PR, from this repo's own `main` into `dev`, passes: it carries the release merge by
  definition, and `main-tree` still fails if `main`'s tree has drifted. A branch cut from `main`, or a fork's
  `main`, does not get that pass.

The history jobs fetch `dev` and `main` with `fetch-depth: 0`. A shallow clone grafts missing parents, and
`git rev-list main ^dev` then lists commits the full history does not have. The script unshallows from
`origin` before it judges, and exits with an error rather than a failure when it cannot.
`branch-rules-self-test.yml` runs the tests, including that shallow case and this repo's own `dev` and
`main`, and runs the workflow here.

## Why release/publish is **not** here

PyPI [trusted publishing cannot run inside a reusable workflow](https://docs.pypi.org/trusted-publishers/troubleshooting/#reusable-workflows-on-github)
(the OIDC `job_workflow_ref` check rejects it). So each repo keeps a **top-level**
`release.yml`. Its canonical form lives in
[`argus-pkg-template`](https://github.com/smk762/argus-pkg-template); run
`copier update` in a repo to re-sync it.

## Versioning

Each release gets an immutable `v1.MINOR.PATCH` tag.
Callers pin a release by commit SHA, with the tag as a comment, and let Dependabot bump it:

```yaml
uses: smk762/argus-ci/.github/workflows/suite-rules.yml@<sha> # v1.6.0
```

Don't call `@v1`. That tag is retired ([ADR-0014](docs/adr/0014-retire-the-moving-v1-tag.md)): it stays at v1.0.0 and gets no fixes.

A reusable workflow reads its scripts
(`branch-rules/`, `adr/`, `import-contracts/`, the suite-rules catalogue) from the commit it was called at
(`job.workflow_sha`), so a pinned caller never runs newer checks than its pin. Breaking changes to inputs get a new
major (`v2.0.0`).

### Signed releases and verifying your pin ([ADR-0013](docs/adr/0013-sign-releases-with-git-bolt-consumers-verify-pins.md))

From `v1.3.0` on, every release tag is made with [git-bolt](https://github.com/servil-software-factory/git-bolt)
(`git bolt tag v1.MINOR.PATCH <sha>`): it is SSH-signed by the key in [`.bolt/release-signers`](.bolt/release-signers)
and carries BLAKE3 digests (`Bolt-Tree:`, `Bolt-Commit:`) of the commit it names. A SHA-1 collision that slips past
Git's detector cannot match them. `release-tag.yml` fails a release tag that is not made this way. It runs after the tag
is pushed, when the commit can already be fetched by SHA, so it does not stop you adopting a bad release: the check
below, in your own CI, does.

Once the tag verifies, `release-tag.yml` creates its [GitHub Release](https://github.com/smk762/argus-ci/releases),
with that version's section of [CHANGELOG.md](CHANGELOG.md) as the notes. It fails when the section is missing.

To check your argus-ci pin (and your third-party pins) in your own CI:

1. Pin argus-ci by commit SHA at `v1.3.0` or later (`@<sha> # v1.3.0`). Earlier tags are not signed, and
   `git bolt verify pins` fails a `@v1` ref with `UNPINNED REF`.
2. Copy [`.bolt/release-signers`](.bolt/release-signers) to `.bolt/argus-ci-release-signers` in your repo. Keep
   your own copy: a check that reads the key from the argus-ci commit it is checking proves nothing.
3. Add `.bolt/policy`, with a `pin` line for each third-party action your workflows use, then run `git bolt lock`
   to write `.bolt/pins.lock`. Commit all three files.

   ```text
   # git-bolt-policy-v2
   unlisted = error
   signed-tag smk762/argus-ci tree
   pin actions/checkout tree
   ```

4. Add a job to your own workflows (not a reusable one from here, for the same reason as step 2):

   ```yaml
   pins:
     runs-on: ubuntu-latest
     permissions:
       contents: read
     env:
       GIT_BOLT_URL: https://github.com/servil-software-factory/git-bolt/releases/download/v2.0.0%2Bblake3-929b0f7553d6b4df867bf0203964b54a742fc7328d7d06317cd391e39277bab0/git-bolt-x86_64-unknown-linux-gnu
       GIT_BOLT_SHA256: dd435290f1fe18f1a8b9b38f45f39a7d21119703d767df23428c5ff44443f8ac
     steps:
       - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
         with:
           persist-credentials: false
       - name: Install git-bolt
         run: |
           curl -sSfL -o "$RUNNER_TEMP/git-bolt" "$GIT_BOLT_URL"
           echo "$GIT_BOLT_SHA256  $RUNNER_TEMP/git-bolt" | sha256sum -c -
           chmod +x "$RUNNER_TEMP/git-bolt"
           echo "$RUNNER_TEMP" >> "$GITHUB_PATH"
       - run: git config --global gpg.ssh.allowedSignersFile "$GITHUB_WORKSPACE/.bolt/argus-ci-release-signers"
       - run: git bolt verify pins
   ```

5. Require code-owner review for `/.bolt/` and `/.github/workflows/`. On a pull request the job reads the key, the
   policy, the lock and its own steps from the PR's tree. It catches an argus-ci commit swapped upstream, not a PR that
   edits what it is checked against.

Dependabot bumps of argus-ci then pass with no edits. A third-party bump fails with `MISSING PIN` (exit 1) until you
check out its branch, read the upstream diff between the two SHAs, and commit the result of `git bolt lock`. Exit 2
means a SHA you already locked now has different contents: stop and investigate.
