# Changelog

Notable changes to argus-ci for the repos that call it: workflow inputs and defaults, the suite rules, the
suite-check jobs and the composite actions.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). A new or wider suite rule is not marked breaking, though it
can fail a caller that has hits: a baseline takes a new rule's hits once
([ADR-0005](docs/adr/0005-a-new-rules-hits-may-enter-a-baseline-once.md)). A changed input default is not marked
breaking either: a caller keeps working but behaves differently (`scripts/check_workflows.py` warns on one and fails
only an input that is removed, retyped or newly required), and the entry under Changed says what a caller that
relied on the old value must set.

Before tagging `v1.MINOR.PATCH`, move the Unreleased notes under `## [1.MINOR.PATCH] - YYYY-MM-DD`: the tag's GitHub
Release takes its notes from that section, and `release-tag.yml` fails without one. Links in a section are absolute, since
the Release page does not resolve relative ones.

## [Unreleased]

### Added

- `suite-rules.yml` also scans the commits a change adds for secrets, with gitleaks
  ([Secrets in new commits](https://github.com/smk762/argus-ci/blob/dev/README.md#secrets-in-new-commits)). What a repo's
  history already holds does not fail it, and a checksum of a file in the same commit is left out. For a false alarm, put
  `gitleaks:allow` and the reason in a comment on the line, or add the printed fingerprint to `.gitleaksignore`.
- `runners/bombadil/Dockerfile`, `runners/bombadil/compose.example.yml` and `.github/workflows/runner-image.yml`
  to publish an ephemeral non-root Bombadil self-hosted runner image (`ghcr.io/smk762/argus-ci-bombadil-runner`)
  for private repos.
- `bombadil.yml`: optional `runs-on` input (JSON array, default `'["ubuntu-latest"]'`) so private repos can target
  a self-hosted runner, plus an `if: always()` step that stops the local static server cleanly.

### Changed

- Suite rule `predictable-tmp` no longer reports test files (`tests/`, `test_*.py`, `*_test.py`, `conftest.py`),
  whether the whole repo is scanned or a file is named.
- Suite rule `cortex-copy` also reports a local copy of `argus_cortex.limits.read_upload`. A wrapper that calls
  cortex's is left alone. A baseline already covers this rule, so a new hit can't enter it: import cortex's helper
  ([agent-composer#267](https://github.com/smk762/agent-composer/issues/267)).

### Fixed

- `adr/decisions.py`: `_schema_stem` now strips version suffixes before `schema` markers iteratively and handles
  case-insensitive `.json` extensions; `wire_schema_renames` no longer pairs cross-directory schemas by basename alone
  when identities differ or multiple candidates match.
- Suite rule `inter-path-join` only treats `.sep`/`.altsep` attributes on `os`, `os.path`, `posixpath`, or `ntpath`
  as path separators in f-strings.
- Suite rule `credential-plain-http` no longer accepts `if scheme == "https": raise`, or another test that is true
  for https and doesn't end in `return`, as a check. A caller with that shape sees a new hit.
- Suite rule `http-middleware` no longer looks for `fastapi.middleware.base`, a module that doesn't exist.
- Suite rule `subprocess-timeout` also reports a `Popen` kept on `self` and waited on with no timeout in another method. A caller with that shape sees a new hit.
- A quoted value after a `---` document marker is read as YAML by `adr/decisions.py`, the image pin check and the Dependabot check.
- The fleet check finds a release tag that shares its name with a branch.
- The fleet check and the workflow checker report a workflow whose `jobs` is not a mapping instead of crashing.
- The release-notes check no longer crashes on an empty path.
- `inter-path-join` no longer reports a name checked by `fullmatch(..., string=name)`.
- `inter-path-join` treats `case None`, `case True` and `case False` as literal cases.
- A suite rule's comment waiver is read from anywhere in a comma-separated `noqa:` or `nosemgrep:` list.
- `check.py scan` and `check` exit 2 on a named path outside `--root`, where some rules skipped it and reported no hits.

## [1.6.0] - 2026-12-28

### Added

- Suite rule `credential-plain-http` reports a credential header written by hand on a request whose URL may be plain
  `http://`. A caller can see new hits: they may enter its baseline once
  ([#164](https://github.com/smk762/argus-ci/issues/164)).
- `python-ci.yml`: optional input `base-import` installs the package with no extras and imports the modules you list, so
  an optional dependency that isn't imported lazily fails. Empty, the default, skips the job
  ([#237](https://github.com/smk762/argus-ci/issues/237)).
- Suite rules `cortex-read-copy` (a local timestamp parser or JSON Lines reader), `jsonl-splitlines`,
  `inline-atomic-write`, `http-middleware` and `insightface-import`. A caller can see new hits: they may enter its
  baseline once ([#237](https://github.com/smk762/argus-ci/issues/237)).

### Changed

- `suite-rules.yml`: the check fails when `.suite-rules-baseline.json` doesn't record every rule in the catalogue, or
  holds a hit that is fixed. Run `check.py baseline` in the pull request that bumps this pin. A repo with no baseline
  file gets a warning ([#237](https://github.com/smk762/argus-ci/issues/237)).
- `suite-check.yml`: an action that isn't pinned to a commit SHA, and a Dependabot entry with no `cooldown:`, now fail
  the job. Both were warnings ([#237](https://github.com/smk762/argus-ci/issues/237)).
- `suite-check.yml`: the image `latest` check accepts `enable=${{ needs.release-tag.outputs.latest == 'true' }}`
  ([#237](https://github.com/smk762/argus-ci/issues/237)).
- Every reusable workflow fails if GitHub doesn't say which commit it was called at. It used to run the scripts of
  v1.0.0 ([#237](https://github.com/smk762/argus-ci/issues/237)).

### Fixed

- `suite-rules.yml`: `inter-path-join` counts a check only on the paths it runs on, so one inside an `if`, a loop, a
  `with suppress(...)` or a `try` whose handler goes on no longer clears the value ([#142](https://github.com/smk762/argus-ci/issues/142)).
  It also sees helpers called by keyword, `enumerate` and `zip`, f-string paths, `.with_suffix(...)`, and a helper that
  replaces a temp file onto its parameter ([#143](https://github.com/smk762/argus-ci/issues/143)). A caller can see new hits.
- `suite-rules.yml`: `inter-path-join` no longer reports a path used inside `if name in ALLOWED:`,
  `if RE.fullmatch(name):` or a conditional expression that checks it, names from a literal tuple of tuples, or a path
  checked by the repo's own containment helper in the same file ([#144](https://github.com/smk762/argus-ci/issues/144)).
- `suite-rules.yml`: `inter-path-join` reports each unsafe path on a line instead of only the first, so a caller with
  several on one line can see new hits. It no longer flags data loaded from a constant, such as `json.loads('{}')`
  ([#214](https://github.com/smk762/argus-ci/pull/214)).
- `suite-check.yml`: the Dependabot check reads the top-level `updates:` list even when a nested key above it is also
  called `updates` ([#214](https://github.com/smk762/argus-ci/pull/214)).
- `suite-rules.yml`: `data-path-join` and `request-path-to-fs` no longer take a two-argument `text.replace(old, new)`
  for a file move, and a baseline file that is not a JSON object fails with a message that says so
  ([#216](https://github.com/smk762/argus-ci/pull/216)).
- `suite-rules.yml`: `subprocess-timeout` reports `timeout=None`, and a wait on a parameter annotated `Popen | None`,
  `Optional[Popen]` or `"Popen"`. A caller that has either can see new hits
  ([#145](https://github.com/smk762/argus-ci/issues/145)).
- `suite-check.yml`: the non-root image check expands a `useradd` uid or username given as an `ARG` or `ENV` variable,
  so a default of 0 is reported and `USER $APP` matches `useradd "$APP"`
  ([#148](https://github.com/smk762/argus-ci/issues/148)).
- `branch-rules.yml`: a pull request from a repo's own `main` into `dev` no longer fails the main-only commit check
  ([#217](https://github.com/smk762/argus-ci/issues/217)).
- `suite-rules.yml`: `request-path-to-fs` and `data-path-join` no longer treat `relative_to()` as a sanitizer when a
  `try`/`except` swallows its error without leaving; `urllib-scheme-allowlist` requires a same-file validator to raise
  or exit and no longer exempts a literal URL that is later reassigned; `unbounded-read` narrows stream-loop `if`
  exemptions to size checks and catches `extractfile().read(None)` and negative sizes.
- `suite-rules.yml`: `token-compare` also reports a digest from `hmac.HMAC(...)` or `hmac.digest(...)` compared with `==`
  or `!=`, so a caller that does this can see new hits.
- `suite-rules.yml`: `inter-path-join` no longer takes a membership check against a deny list (`DENYLIST_NAMES`,
  `BLACKLIST`, `EXCLUDED_DIRS`, `NOT_ALLOWED`) for an allow list, and it follows a helper that returns another helper's
  result, so a caller with either can see new hits. `agent-instruction-owners` reports an ownerless CODEOWNERS pattern
  once, not once per file it matches, and `dockerfile-user-copy` ignores a path that leads outside the repository.
- `suite-check.yml`: the ADR check reads front matter such as `[WIP] Rework [v2]` as text, not a list, and the
  decision check sees a name added to `__all__` inside an `if`, `try`, `with` or loop, so removing it later is flagged.
- `suite-rules.yml`: `request-path-to-fs`, `data-path-join` and `request-url-outbound` count a `commonpath()` check only
  over `os.path.realpath()`, since `abspath()` and `normpath()` do not follow symlinks, and no longer take Werkzeug's
  `safe_join(x, ...) is None` as a check of `x`, its base directory. A caller with either can see new hits.
- `suite-rules.yml`: `request-path-to-fs` and `data-path-join` no longer clear the `else` or `elif` of
  `if is_within(root, p) and ...:`, where the containment check may have failed, so a caller with one can see new hits.
  `agent-instruction-owners` reads a character class in a CODEOWNERS pattern (`[0-9]`, `[!a]`) as a range or a negation.
- `suite-check.yml`: the Dockerfile user check expands `${VAR-x}`, `${VAR+x}` and `${VAR:?message}` as Docker does, and
  fails a `USER` or a final `FROM` whose expansion Docker does not have, such as `${VAR:=x}`. It used to let these pass.
- `python-ci.yml`: the type check says mypy is not installed only when mypy itself is missing. A missing dependency of
  mypy now shows mypy's own error.
- `actions/pages-deploy`: a pre-release tag (`v1.2.0-rc1`) no longer counts as the newest release, which kept `v1.2.0`
  itself from deploying, and deploys nothing itself. A failed read of the repo's tags now fails the job instead of
  skipping the deploy.
- `bombadil.yml`: with `continue-on-error: true`, the job fails when Bombadil fails without recording a violation (a
  crash, a bad `bombadil-version`, a spec that does not load). It used to stay green, so a caller whose Bombadil never
  ran can now go red. The replay steps are written only for a real violation.
- `suite-rules.yml`: `request-path-to-fs` and `data-path-join` no longer take `argus_cortex.fs.safe_join(x, ...)` as a
  check of `x`, its root, so a caller with one can see new hits. A `#` after an escaped space in a CODEOWNERS pattern is
  part of the pattern.
- `suite-rules.yml`: baseline entries whose path or text contains `|` no longer stand in for each other, and an entry
  listed twice counts both times.
- `suite-check.yml`: the `latest` image tag check reads a quoted value right after a quoted key (`{"a":"b"}`) and one
  that starts a list item on the line below its key.
- `suite-rules.yml`: `inter-path-join` takes `is_relative_to(x)` for a check only when `x` is named like a root (`root`,
  `ROOT`, `jobs_dir`) or is a resolved local, follows untrusted data through a dict comprehension, and drops a check when
  a loop, `with ... as` or `case` rebinds the name, so a caller with one can see new hits. It no longer flags a path
  checked in a `try` and used in its `else`, or a name a comprehension's `if` has checked.
- `suite-rules.yml`: `inter-path-join` follows untrusted data through `d.get(key, default)`, lists, tuples, sets and
  `*parts`. A check no longer covers the `except` and `finally` of the `try` it runs in, nor, in a helper that returns
  its argument, a name rebound by unpacking, `+=` or `:=`. `"/" in Path(x).parts` counts only as a check for an absolute
  path. A caller with one of these can see new hits.

## [1.5.1] - 2026-12-25

### Fixed

- `suite-rules.yml`: a semgrep rule gets 60 seconds per file, up from 5, and a file is no longer dropped after three
  rules time out on it. Rules were skipped on large files with only a warning, so a caller with such files can see new
  hits ([#208](https://github.com/smk762/argus-ci/pull/208)).
- `suite-check.yml`: the non-root image check finds users created inside a shell-form `sh -c`, in a `RUN` that starts
  with `[ ... ]`, and after flags such as `-euo pipefail -c`, and it no longer reads an `ADD` heredoc as instructions
  ([#209](https://github.com/smk762/argus-ci/pull/209)).
- `suite-check.yml`: a link to an ADR above the index table no longer hides a wrong status in that ADR's row
  ([#211](https://github.com/smk762/argus-ci/pull/211)).
- `suite-rules.yml`: `entrypoints-on-top` reports missing entry points even when a layer line can't be parsed,
  `agent-instruction-owners` keeps an escaped trailing space in a CODEOWNERS path, and `unbounded-read`'s message says
  which cap to use for archive members ([#211](https://github.com/smk762/argus-ci/pull/211)).

### Deprecated

- The moving `v1` tag. It stays at v1.0.0 and gets no fixes: pin a release by commit SHA
  ([ADR-0014](https://github.com/smk762/argus-ci/blob/v1.5.1/docs/adr/0014-retire-the-moving-v1-tag.md)).

## [1.5.0] - 2026-12-24

### Added

- `python-ci.yml`: optional input `test-workers` runs pytest in that many processes (pytest-xdist). The default, 0,
  keeps one process ([#202](https://github.com/smk762/argus-ci/pull/202)).

### Changed

- `python-ci.yml`: `build` starts at once instead of waiting for `lint` and `test`. A failing lint or test job still
  fails the run, but the `dist` artifact is now uploaded even then
  ([#202](https://github.com/smk762/argus-ci/pull/202)).
- `docs-check.yml`: `allow-pattern` is matched against the text a finding matched (the IP, path or address), no longer
  against the whole line, and never clears a `denylist` hit. A pattern written for other text on the line no longer
  silences the finding: match the finding itself.
- Suite rule `token-compare` sees a secret compared with a `.type` or `.kind` attribute, or with a field of an object
  named `token` (`provided == token.value`). Only lexer and enum constants are still left alone: `token.OP`,
  and `Token.COMMA`, `TOKEN_COMMA` or `AuthMethod.BEARER` compared with a `.type` or `.kind`.
- Suite rule `urllib-scheme-allowlist` no longer takes `scheme not in (...)` for a check when the literal collection
  holds anything but `http` and `https`.
- Suite rule `entrypoints-on-top`: an `ignore_imports` line for a submodule (`widget.lib -> widget.cli.fmt`) no longer
  ignores an import of its package (`widget.cli`).
- Suite rule `admin-fail-open` leaves alone an `if not <token>:` branch that holds only an `if opt_out():` that returns
  and then a `raise`: it is closed by default. The opt-out function's name must hold `insecure` or `opt_out`; the rule
  does not check what it allows.
- Suite rule `request-path-to-fs` treats filesystem probes and listings (`os.stat`, `os.listdir`, `Path.is_file`,
  `exists`, …) as sinks. An allow-list membership check must name an allow-list (`ALLOWED`, `allowed_hosts`,
  `SAFE_NAMES`) or a local literal; `KNOWN` and `SEEN` no longer clear taint.
- Suite rule `request-url-outbound` keeps taint through helper calls (`taint_assume_safe_functions: false`). An
  `if url not in cache: raise` guard no longer clears taint unless the container is an allow-list or a local literal.
- Suite rule `data-path-join` uses the same allow-list constraint on `if x not in C: raise`.
- `suite-rules.yml` checks that the baseline only shrinks on every event, not only on pull requests: a push compares
  with the previous commit, and a first push, schedule or manual run with the merge base with the default branch.
- `suite-rules.yml` fails when a change deletes `.suite-prompts-allowlist.txt`, and when the prompt check meets a Python
  file it cannot parse, instead of passing.
- The ADR `decisions` check asks for a decision when a module's whole `__all__` is removed.
- Suite rule `inter-path-join`: a check inside a `try` body (`if not inside(p): raise`, `safe_name(name)`) no longer
  holds in an `except` block, or after the `try` when a handler falls through (`except ValueError: pass`).
- Suite rule `urllib-scheme-allowlist`: a same-file helper counts only when it returns the URL whose scheme it
  checked (or something built from it), and a named constant in `scheme not in SCHEMES` no longer counts when the
  same file sets it, above the check, to anything but a literal of only `http` and `https`.
- Suite rule `token-compare` sees a `.type` or `.kind` compared with a constant read from settings, config, secrets or
  the environment (`tok.type == settings.tokens.ADMIN`, `auth.kind != Config.API_TOKEN`).
- Suite rule `request-url-outbound`: a call named `*_or_404` clears its argument only when it is a lookup
  (`get_or_404`, `get_object_or_404`, `find_*_or_404`, `lookup_*_or_404`, `first_or_404`, `one_or_404`), not
  `fetch_or_404(url)`.
- Suite rules `request-path-to-fs`, `request-url-outbound` and `data-path-join`: `if x in names:` with a local literal
  `names` clears `x` only when the literal is assigned ahead of the check and not added to (`+=`, `|=`), deleted or
  assigned something else since, in a branch or a loop too. A reassignment after the literal counts in any
  statement, at any depth.
- Suite rule `cortex-util-copy` no longer takes `dataclasses.replace(obj)`, `copy.replace(obj)` or
  `obj.replace(**changes)` in a `write_*_atomic` / `atomic_*` function for a file rename.
- The ADR `decisions` check names the ports of a new compose service, and reads `__all__ = __all__ + ["x"]` and
  `[*__all__, "x"]` as adding `x`.
- `suite-check.yml` reports a Dependabot `updates: [...]` flow list, which its cooldown check cannot read, and a
  Dockerfile it cannot read, instead of passing the one and stopping at the other.
- `python-ci.yml`'s type check says so when it runs with no base branch to compare with (a push), so its ratchet did not
  run.
- `actions/indexnow` leaves out a page with a `noindex` for one search engine's crawler (`googlebot`, `bingbot`).
- Suite rule `inter-path-join`: `is_within(root, p)` and the like clear only `p`, not the base it is held to, and
  `p.resolve().parent != d` clears `p` only when `d` is a directory by name (`root`, `*_dir`), a constant or a local
  assigned from a `.resolve()`, not another caller-supplied path.
- Suite rule `unbounded-read` sees `await request.json()`, `await request.form()` and a `request.stream()` that is
  joined or added up with no check in the loop, in a route handler, and a `Request` parameter under any name.
- Suite rule `urllib-scheme-allowlist`: a scheme check counts only when it leaves (`raise`, `return`, `continue`,
  `break`, `sys.exit`) ahead of the call, in the call's block or one around it, not anywhere in the function.

### Fixed

- `python-ci.yml`'s type check fails when mypy exits 1 without naming a type error, instead of passing.
- Suite rule `inter-path-join` no longer reports an earlier join for a comprehension's loop variable of the same name
  (`p = os.path.join(root, name)`, then `[open(p) for p in files]`).
- `release-tag.yml` checks a release tag's `Bolt-Commit` digest as well as its `Bolt-Tree`: it verified with
  `--tree-only`, which skips the commit digest ADR-0013 asks for. The job now fetches the tag's history to do it.
- `suite-check.yml`'s image `latest` check finds a `push: {tags: ...}` trigger behind another inline event that has a
  `push` key of its own.
- `suite-check.yml`'s ADR `decisions` job warns when it cannot read the pull request's current description (always so
  in a private repo) and checks the one from the event, instead of doing so silently.

## [1.4.0] - 2026-12-21

### Added

- Suite rule `inter-path-join` (`path_traversal`): a path built from data and joined under a root in another function
  of the same module, which `data-path-join` cannot see (#135). A resolved path checked against the root
  (`is_relative_to`, `relative_to`, `root not in p.parents`) and `p.with_name(p.name + ".tmp")` are accepted.
- Suite rule `unbounded-read` (`unbounded_resource`): a request body, upload, URL response or archive member read with
  no size cap (#136).
- Suite rule `subprocess-timeout` (`missing_timeout`): a wait on a child process with no timeout (#138).
- Suite rule `cortex-util-copy` (convention): a local copy of a utility argus-cortex ships, such as `utc_now`,
  `clamp01`, `sha256_file` or `write_atomic` (#128).
- Suite rule `cortex-private-import` (convention): an import of a private module or name of `argus_cortex` (#139).
- `bombadil.yml`: an optional `instrument-javascript` input. Set it to `files` for a page with a hash-based CSP, where
  rewriting the inline scripts makes the browser block them (#137).
- A GitHub Release for each `v1.MINOR.PATCH` tag, with its section of this file as the notes (#133, #134).

### Changed

- `python-ci.yml`: the default `python-versions` is `["3.12", "3.13"]`; it was `["3.11", "3.12"]`. A caller that still
  supports 3.11 and uses the default must now list it (#129, #131).
- `docs-check.yml`: the default `python-version` is 3.13; it was 3.12. A caller that still needs 3.12 must set `python-version: "3.12"` (#131).

### Fixed

- `dockerfile-user`: a `useradd` or `adduser` with options after the username creates that user. The check reported
  `useradd --uid 1000 proof --shell /bin/sh` as creating none. It also reads a shortened long option (`--ui 0`) (#132).
- `indexnow`: the http(s) check on the endpoint is now in the function that opens the URL (#130).

## [1.3.0] - 2026-12-15

### Added

- Release tags are signed with git-bolt and carry BLAKE3 digests of the commit they name, so a caller can verify its
  argus-ci pin (README, "Versioning";
  [ADR-0013](https://github.com/smk762/argus-ci/blob/v1.3.0/docs/adr/0013-sign-releases-with-git-bolt-consumers-verify-pins.md)) (#124).

### Changed

- Suite rule `data-path-join` skips files under `scripts/` (#123).

## [1.2.0] - 2026-12-13

### Added

- Suite rule `data-path-join` (`path_traversal`): a path built from data (JSON, YAML, TOML, database rows, process
  output), joined under a root and reaching the filesystem (#121).
- Suite rule `cortex-fs-copy` (convention): a hand-written copy of cortex's `safe_join` (#121).

### Changed

- Suite rule `request-path-to-fs` accepts only `argus_cortex.fs` and real containment checks as a guard. A function
  named like a validator (`validate_*`) no longer counts, so a caller may see new hits (#121).

### Fixed

- The ADR check reads a wire schema's major version of any length instead of stopping with an error (#122).

## [1.1.0] - 2026-12-12

### Added

- `python-ci.yml`: an opt-in type check (`typecheck`, `typecheck-paths`), which is pinned mypy with a baseline that only
  shrinks ([ADR-0012](https://github.com/smk762/argus-ci/blob/v1.1.0/docs/adr/0012-python-ci-type-check-is-mypy-with-a-shrinking-baseline.md)), and an opt-in coverage
  floor (`cov-fail-under`) (#118).
- Suite rules `urllib-scheme-allowlist` (`ssrf`) (#92) and `admin-fail-open` (`fail_open`) (#112).
- Convention suite rules `compose-loopback` (#107), `dockerfile-user-copy` (#110), `agent-instruction-owners` and
  `entrypoints-on-top` (#111).
- `suite-check.yml`: four checks that only warn. They report a third-party action not pinned to a commit SHA (#91), a
  Dependabot update with no cooldown (#89), an image whose final stage runs as root (#90, #110), and a pre-release that
  can move an image's `latest` tag (#96).

### Changed

- Suite rules `request-url-outbound` and `request-path-to-fs` count `if X in C:` as a guard only when `C` is an
  allow-list, and `request-path-to-fs` covers the destination of a rename, replace or link. A caller may see new hits
  (#102, #106).

### Fixed

- `python-ci.yml`: inputs reach the run scripts through the environment, so a value can't run as shell code (#99).
- `suite-check.yml`, `branch-rules.yml` and `import-contracts.yml` fail when the called commit's script is missing,
  instead of running the caller's own copy (#99). `branch-rules.yml` also fails on a git error instead of passing
  (#94).
- `suite-rules.yml`: a base branch that can't be resolved, or a baseline count below 1, is an error (#99).
- Suite rule `token-compare` no longer reports a comparison of tokenizer token types (#115).
- `indexnow`: more than 10,000 URLs are sent in batches instead of being cut off (#99), and `noindex` is found whatever
  the order of the tag's attributes (#105).
- The ADR checks read quoted values, long-form compose ports, nested lists and escaped pipes correctly
  (#94, #100, #101, #105).

## [1.0.0] - 2026-12-06

The first immutable release tag. Before it, callers could only follow the moving `v1`.

### Added

- The reusable workflows `python-ci.yml`, `suite-check.yml`, `suite-rules.yml`, `docs-check.yml`, `bombadil.yml`,
  `branch-rules.yml` and `import-contracts.yml`, and the composite actions `pages-deploy` and `indexnow`.

### Changed

- Every third-party action is pinned to a commit SHA
  ([ADR-0010](https://github.com/smk762/argus-ci/blob/v1.0.0/docs/adr/0010-pin-third-party-actions-to-commit-shas.md)) (#86).
- A reusable workflow reads its scripts from the commit it was called at, so a caller can pin argus-ci by SHA
  ([ADR-0011](https://github.com/smk762/argus-ci/blob/v1.0.0/docs/adr/0011-consumers-pin-a-sha-scripts-follow-the-called-commit.md)) (#88).

[Unreleased]: https://github.com/smk762/argus-ci/compare/v1.6.0...dev
[1.6.0]: https://github.com/smk762/argus-ci/compare/v1.5.1...v1.6.0
[1.5.1]: https://github.com/smk762/argus-ci/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/smk762/argus-ci/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/smk762/argus-ci/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/smk762/argus-ci/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/smk762/argus-ci/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/smk762/argus-ci/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/smk762/argus-ci/releases/tag/v1.0.0
