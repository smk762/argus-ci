# Architecture decision records

argus-ci's own decisions, one per file, in the MADR format that argus-cortex
[ADR-0001](https://github.com/smk762/argus-cortex/blob/dev/docs/adr/0001-record-architecture-decisions.md) sets out.
Suite-wide decisions about argus-ci live in
[argus-cortex's `docs/adr/`](https://github.com/smk762/argus-cortex/blob/dev/docs/adr/README.md): pinning at `@v1`
(ADR-0006) and the suite-rules catalogue with its shrinking baseline (ADR-0007).

Start a new record from [`0000-template.md`](0000-template.md) with the next free number, and add it to this table. An
accepted ADR is never edited: a change of mind is a new ADR that supersedes it, and only the old one's `status` and
`superseded-by` change.

| ADR | Title | Status | Date |
|---|---|---|---|
| [0001](0001-keep-release-and-publish-out-of-the-reusable-workflows.md) | Keep release and publish out of the reusable workflows | proposed | 2026-07-01 |
| [0002](0002-reusable-workflow-inputs-are-a-public-api-checked-against-v1.md) | A reusable workflow's inputs and secrets are a public API, checked against `v1` | proposed | 2026-11-16 |
| [0003](0003-suite-rules-run-wherever-the-workflow-is-called.md) | Suite rules run wherever the workflow is called, with no per-repo scope | proposed | 2026-11-24 |
| [0004](0004-convention-rules-keep-a-class-visible-guard-rules-eliminate-it.md) | A rule is a guard, which eliminates a finding class, or a convention, which enforces a code shape | proposed | 2026-11-16 |
| [0005](0005-a-new-rules-hits-may-enter-a-baseline-once.md) | A baseline records the rules it was written with, so a new rule's hits may enter it once | proposed | 2026-11-24 |
| [0006](0006-suite-check-reads-the-suite-map-from-cortex-dev.md) | suite-check reads the suite map from argus-cortex `dev` | proposed | 2026-11-12 |
| [0007](0007-demos-deploy-through-pages-deploy-production-from-release-tags.md) | Hosted demos deploy through `pages-deploy`, production from release tags | proposed | 2026-11-30 |
| [0008](0008-docs-check-installs-from-the-consumers-lock.md) | docs-check installs a consumer from its `uv.lock` when it has one | proposed | 2026-11-18 |
| [0009](0009-pin-actions-to-a-major-tag-or-a-commented-sha.md) | Pin third-party actions to a major tag, or to a full SHA with a `# vN` comment | superseded by [0010](0010-pin-third-party-actions-to-commit-shas.md) | 2026-11-15 |
| [0010](0010-pin-third-party-actions-to-commit-shas.md) | Pin every third-party action to a commit SHA; Dependabot bumps the pins | proposed | 2026-12-06 |
| [0011](0011-consumers-pin-a-sha-scripts-follow-the-called-commit.md) | Consumers may pin argus-ci by SHA; reusable workflows read their scripts from the called commit | proposed | 2026-12-06 |
| [0012](0012-python-ci-type-check-is-mypy-with-a-shrinking-baseline.md) | python-ci's opt-in type check is pinned mypy with a file baseline that only shrinks | proposed | 2026-12-12 |
| [0013](0013-sign-releases-with-git-bolt-consumers-verify-pins.md) | Sign release tags with git-bolt; consumers verify their argus-ci pin against their own copy of the key | accepted | 2026-12-15 |
| [0014](0014-retire-the-moving-v1-tag.md) | Retire the moving `v1` tag; callers pin a release by commit SHA | proposed | 2026-12-24 |
| [0015](0015-an-empty-workflow-sha-fails.md) | A reusable workflow that can't tell which commit it was called at fails | proposed | 2026-12-27 |
| [0016](0016-a-baseline-matches-its-catalogue-and-its-scan.md) | A committed baseline records the whole catalogue and holds no fixed hits | proposed | 2026-12-27 |

`0000-template.md` is the template, not a decision.
