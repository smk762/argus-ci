---
status: proposed
date: 2026-12-12
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [python-ci, typing, coverage, ratchet]
---

# 0012. python-ci's opt-in type check is pinned mypy with a file baseline that only shrinks

## Context and problem

No Python in the suite was type-checked, and only argus-lens enforced a coverage threshold (argus-ci#97). Type
errors and untested paths in an agent's change were found after merge by the nightly LLM review, or not at all.
About 20 repos call `python-ci.yml`, so a check added there reaches all of them, and most have type errors today:
ai-code-auditor's readiness report fails 23 of 32 repos on "type checker runs in CI".

## Decision drivers

- No caller may break: new inputs are optional and off (ADR-0002).
- A repo with errors today must be able to turn the check on today, and must not get worse.
- The pin must change only with an argus-ci release, like the other checkers' pins.

## Considered options

1. **mypy, pinned in `typecheck/check.py`, with a per-file baseline that only shrinks.**
2. **pyright.** Faster, but no repo in the suite uses it, and ai-code-auditor's working ratchet
   (`tests/test_typecheck.py`) is mypy. Two checkers would mean two configs per repo.
3. **A per-error baseline.** It's exact, but line moves churn it, and a file stays listed as long as one error in it
   does either way.
4. **The pin in the suite-rules catalogue's `[tools]`.** The type check isn't a suite rule, and the auditor doesn't
   read it. `import-contracts` pins import-linter in its script, and this follows that.

## Decision

Option 1. `typecheck: true` runs mypy (`MYPY` in `typecheck/check.py`) on `typecheck-paths` (default `src/`) with the
test venv's Python, once on the first `python-versions` entry and after pytest. The repo's own mypy config applies.
A file with an error fails the job unless `.typecheck-baseline.txt` lists it; a listed file that passes fails until
it's removed; on a PR the baseline may not gain an entry the base branch lacks, except on first adoption.
First adoption is a PR whose base branch has no `.typecheck-baseline.txt`: that PR's entries start the list, and once
the file is on the base branch no later PR is one. A base baseline git can't read is an error, not first adoption.
`cov-fail-under` passes pytest-cov's `--cov-fail-under`, with `0` as off; each repo sets today's figure and raises it.

## Consequences

- Good: a repo adopts the check at its current state, and every file that becomes clean stays clean.
- Good: one pin and one ratchet across the suite, so the auditor's readiness check reads the same signal everywhere.
- Bad: a listed file can gain new errors unnoticed until it's fixed and leaves the list.
- Bad: a mypy bump is a release of argus-ci that may fail callers whose code it now reads differently.

## When to revisit

If a repo needs pyright (a framework mypy can't follow), or if per-file granularity hides too much in large files.

## Sources

- argus-ci#97, smk762/ai-code-auditor#545 (task 5), ai-code-auditor `tests/test_typecheck.py`, ADR-0002
