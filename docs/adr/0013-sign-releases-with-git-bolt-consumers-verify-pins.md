---
status: accepted
date: 2026-12-15
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [supply-chain, releases, versioning]
---

# 0013. Sign release tags with git-bolt; consumers verify their argus-ci pin against their own copy of the key

## Context and problem

Consumers pin argus-ci by commit SHA ([ADR-0011](0011-consumers-pin-a-sha-scripts-follow-the-called-commit.md))
and argus-ci pins its third-party actions the same way ([ADR-0010](0010-pin-third-party-actions-to-commit-shas.md)).
Those SHAs are SHA-1. A pin names what runs only as long as nobody can make a second object with the same SHA-1,
and Git's SHA1DC detector is the only guard. Release tags were annotated but unsigned, so nothing ties a pinned
SHA to a release we made.

git-bolt adds a 256-bit BLAKE3 digest of a commit's tree (and history) beside the SHA-1, without changing commits.
We trialled it before adopting it: locally against our real release commits and a consumer's 25 pins, and live
with real Dependabot PRs. Our findings changed its design (servil-software-factory/git-bolt#113, #126, #129), and
its 2.0.0 release covers the workflow we need.

## Decision drivers

- A pin should name the code that runs, even against a SHA-1 collision that evades SHA1DC (git-bolt#113).
- Dependabot must keep working: no edits to `uses:` lines, and routine bumps must not look like attacks
  (git-bolt#113, live trial: inline `# blake3:` comments broke Dependabot's version comments).
- No new server, and nothing that writes to a repo from CI (ADR-0001, `pull_request_target` banned).
- The verifier must not come from the code it verifies.

## Considered options

1. **git-bolt signed release tags; each consumer verifies with its own copy of the key.** Chosen.
2. **The same, with verification as a reusable workflow in argus-ci.** Rejected (smk762, 2026-12-15): argus-ci
   at SHA X would verify itself at SHA X, so a swapped commit brings its own verifier. It would only protect
   third-party pins.
3. **Plain signed tags (`git tag -s`) without git-bolt.** Not chosen: the signature covers the tag's SHA-1 pointer,
   so a colliding tree still verifies (git-bolt#113, "Anchors & Notebook" proposal).
4. **Wait for SHA-256 repositories.** Not chosen as the only measure: GitHub supports them, but converting rewrites
   every object ID that the fleet's pins and Dependabot use. git-bolt's digests carry over a conversion unchanged.

## Decision

- **Releases.** Every `v1.MINOR.PATCH` tag is made with `git bolt tag v1.MINOR.PATCH <sha>`: an SSH-signed tag
  carrying `Bolt-Tree:` and `Bolt-Commit:`. The release key is a dedicated ed25519 key on the maintainer's release
  machine, used for nothing else. Its public half is
  [`.bolt/release-signers`](../../.bolt/release-signers). The floating `v1` stays a plain tag. `release-tag.yml`
  fails a pushed release tag that `git bolt verify tag` rejects, and `v1` moves only after it passes: the check
  runs after the push, so a bad tag is caught before consumers reach it, not refused.
- **argus-ci's own pins.** [`.bolt/policy`](../../.bolt/policy) pins every third-party action in
  `.github/workflows/` and in the composite actions' `.github/actions/*/action.yml` to a digest in
  `.bolt/pins.lock`. `self-check.yml`'s `pins` job runs `git bolt verify pins` over both, with git-bolt 2.0.0,
  downloaded from its release and checked by SHA-256. git-bolt finds the composite actions only when they are named,
  so both commands take the paths. A Dependabot bump fails with `MISSING PIN` (exit 1) until someone runs
  `git bolt lock .github/workflows .github/actions/*/action.yml` on its branch and commits the new entry, after
  reading the upstream diff between the two SHAs. Exit 2 (a locked SHA with different contents) is a stop-and-investigate.
- **Consumers.** A consumer adopts by adding its own `.bolt/policy` with `signed-tag smk762/argus-ci tree`, a
  `.bolt/pins.lock` for its third-party actions, a copy of `.bolt/release-signers`, and a job in its own workflows
  that runs `git bolt verify pins` with `gpg.ssh.allowedSignersFile` pointing at that copy (README "Versioning").
  Only argus-ci releases from `v1.3.0` on are signed, so a consumer bumps to one before it turns this on.

## Consequences

- Good: a swapped argus-ci commit fails a consumer's check, because the digest is signed by a key the consumer
  holds, and the consumer's check runs code from neither argus-ci nor the swapped commit.
- Good: Dependabot bumps of argus-ci pass with no hand edits, and the tree check fetches one commit (about 1 s
  per pin set in the live trial).
- Bad: each third-party Dependabot bump needs a `git bolt lock` commit before it goes green.
- Bad: a `signed-tag` rule accepts any key in the signers file; git-bolt does not bind keys to repositories
  (git-bolt#113, 2.0.0 release notes). That is safe while argus-ci is the only signed publisher a consumer trusts.
  A second one would need its own job and signers file.
- Bad: not covered:
  - the actions argus-ci's reusable workflows call inside a consumer's run. They're checked only at argus-ci's
    own CI time, by `self-check.yml`.
  - the bytes GitHub actually runs. The check covers a separate fetch of the same SHA.
- Bad: the key lives on the maintainer's release machine, so whoever controls that machine can sign releases. To revoke it, replace
  `.bolt/release-signers` here and in every consumer, and re-sign later releases with a new key.

## When to revisit

When a second suite repo signs releases (signer scoping), when the release key changes or leaks, when argus-ci or
its consumers move to SHA-256 repositories, or when git-bolt ships a major version.

## Sources

- servil-software-factory/git-bolt#113 (our evaluation, friction logs, and the maintainers' replies),
  servil-software-factory/git-bolt#126, servil-software-factory/git-bolt#129, git-bolt 2.0.0 release
- ADR-0001, ADR-0010, ADR-0011
