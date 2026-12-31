"""How this repo's workflows pick and fetch argus-ci's scripts (stdlib unittest + PyYAML).

The run scripts are read out of the workflow files and run under bash, so these test the shell that CI runs.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml


_PICK = re.compile(r"^( *)(\w+)=\.argus-ci/(\S+)", re.MULTILINE)


def pick_blocks(run: str) -> list[tuple[str, str, str]]:
    """(variable, script path, block) for every ``VAR=.argus-ci/...`` pick in *run*, each on its own.

    A block runs from its pick to the ``fi`` at the pick's indent that closes its guard, and never past the next
    pick, so a second pick in one step is checked as its own block rather than riding on the first one's guard.
    """
    out = []
    picks = list(_PICK.finditer(run))
    for n, m in enumerate(picks):
        segment = run[m.start() : picks[n + 1].start() if n + 1 < len(picks) else len(run)]
        closed = re.match(r".*?^" + m.group(1) + r"fi\n", segment, re.MULTILINE | re.DOTALL)
        out.append((m.group(2), m.group(3), closed.group(0) if closed else segment))
    return out


def pick_problems(var: str, rel: str, block: str) -> list[str]:
    """What a pick's block lacks: the argus-ci-only fallback, and the fail-closed check on what it picked."""
    found = []
    if f'[ "$GITHUB_REPOSITORY" != smk762/argus-ci ] || {var}={rel}' not in block:  # argus-ci: its working copy
        found.append("no argus-ci-only fallback to the working copy")
    if f'if [ ! -f "${var}" ]' not in block:
        found.append(f"no fail-closed `if [ ! -f \"${var}\" ]`")
    if '[ -f "$' in block.split("if [ ! -f")[0] or "if [ -f .argus-ci/" in block:
        found.append("falls back to the caller's own tree")
    return found


class CalledCommitScripts(unittest.TestCase):
    """A caller runs argus-ci's scripts from the commit it called, never a copy in its own (PR-controlled) tree."""

    ROOT = Path(__file__).resolve().parent.parent

    def picks(self):
        """(workflow, step name, variable, script path, block) for every script pick under .argus-ci/."""
        out = []
        for path in sorted((self.ROOT / ".github/workflows").glob("*.y*ml")):
            for job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).values():
                for step in job.get("steps") or []:
                    for var, rel, block in pick_blocks(step.get("run") or ""):
                        out.append((path.name, step.get("name", ""), var, rel, block))
        return out

    def run_script(self, var: str, block: str, repo: str, files: list[str]) -> subprocess.CompletedProcess:
        """Run one script-picking block alone, in a tree holding *files*, as *repo*."""
        with tempfile.TemporaryDirectory() as tmp:
            for f in files:
                (Path(tmp) / f).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / f).write_text("", encoding="utf-8")
            script = f'set -eu\n{block}echo "chose ${var}"\n'
            env = {**os.environ, "GITHUB_REPOSITORY": repo}
            return subprocess.run(["bash", "-c", script], cwd=tmp, env=env, capture_output=True, text=True)

    def test_every_pick_is_guarded(self):
        picks = self.picks()
        self.assertGreaterEqual(len(picks), 9)
        for name, step, var, rel, block in picks:
            with self.subTest(f"{name}: {step}: {var}"):
                self.assertEqual(pick_problems(var, rel, block), [])

    def test_a_second_pick_in_one_step_is_checked_on_its_own(self):
        guarded = (
            "  a=.argus-ci/x.py\n"
            '  [ "$GITHUB_REPOSITORY" != smk762/argus-ci ] || a=x.py\n'
            '  if [ ! -f "$a" ]; then\n    echo "::error::$a is not in the checkout"\n    exit 1\n  fi\n'
        )
        run = guarded + '  b=.argus-ci/y.py\n  [ -f "$b" ] || b=y.py\n  python3 "$b"\n'
        blocks = pick_blocks(run)
        self.assertEqual([(v, r) for v, r, _ in blocks], [("a", "x.py"), ("b", "y.py")])
        self.assertEqual(pick_problems(*blocks[0]), [])
        self.assertTrue(pick_problems(*blocks[1]))

    def test_a_caller_without_the_called_script_fails_closed(self):
        for name, step, var, rel, block in self.picks():
            with self.subTest(f"{name}: {step}: {var}"):
                # The caller's own tree has a same-named script (a PR could have written it): it must not run.
                r = self.run_script(var, block, "smk762/argus-quarry", [rel])
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertIn("is not in the checkout", r.stdout)
                r = self.run_script(var, block, "smk762/argus-quarry", [".argus-ci/" + rel])
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(f"chose .argus-ci/{rel}", r.stdout)
                # argus-ci itself tests its own working copy.
                r = self.run_script(var, block, "smk762/argus-ci", [rel])
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(f"chose {rel}", r.stdout)


class DecisionsBody(unittest.TestCase):
    """The ADR `decisions` job reads the PR's current body, and says so when it can't."""

    ROOT = Path(__file__).resolve().parent.parent

    def run_step(self, gh: str) -> tuple[subprocess.CompletedProcess, str]:
        """Run the job's scripts with *gh* as the `gh` command's script, each step with only the token its own `env:`
        gives it. Returns the result (output of every step) and the body decisions.py was given."""
        wf = yaml.safe_load((self.ROOT / ".github/workflows/suite-check.yml").read_text(encoding="utf-8"))
        steps = [s for s in wf["jobs"]["decisions"]["steps"] if "run" in s]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bin").mkdir()
            for name, body in (("gh", gh), ("git", "echo base")):
                (root / "bin" / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
                (root / "bin" / name).chmod(0o755)
            (root / "adr").mkdir()
            (root / "adr/decisions.py").write_text(
                "import os\nprint('decisions.py sees:', sorted(k for k, v in os.environ.items() if v == 'the-token'))\n",
                encoding="utf-8")
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "RUNNER_TEMP": tmp,
                   "GITHUB_REPOSITORY": "smk762/argus-ci", "REPO": "smk762/argus-ci", "PR_NUMBER": "1",
                   "BASE_REF": "dev", "EVENT_BODY": "as opened"}
            env = {k: v for k, v in env.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}  # the host's own
            out = err = ""
            injected = 0
            for step in steps:
                token = {
                    k: "the-token"
                    for k, v in (step.get("env") or {}).items()
                    if any(tok in str(v).lower() for tok in ("github.token", "github_token"))
                }
                injected += len(token)
                r = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp, env={**env, **token},
                                   capture_output=True, text=True)
                out, err = out + r.stdout, err + r.stderr
                if r.returncode:
                    break
            self.assertGreater(injected, 0, "expected at least one step to receive the job token")
            r = subprocess.CompletedProcess(r.args, r.returncode, out, err)
            return r, (root / "pr-body.md").read_text(encoding="utf-8")

    def test_only_gh_gets_the_token(self):
        # decisions.py is fetched from argus-ci at the called ref: it must not run with the job's token.
        r, body = self.run_step('echo "gh has ${GH_TOKEN:-nothing}"')
        self.assertEqual((r.returncode, body), (0, "gh has the-token\n"), r.stderr)
        self.assertIn("decisions.py sees: []", r.stdout)

    def test_the_fetched_scripts_checkout_keeps_no_credentials(self):
        wf = yaml.safe_load((self.ROOT / ".github/workflows/suite-check.yml").read_text(encoding="utf-8"))
        for job in ("adr", "decisions"):
            fetched = [s["with"] for s in wf["jobs"][job]["steps"] if (s.get("with") or {}).get("path") == ".argus-ci"]
            with self.subTest(job):
                self.assertEqual([w.get("persist-credentials") for w in fetched], [False])

    def test_the_current_body_is_used(self):
        r, body = self.run_step("echo 'no-adr: a typo'")
        self.assertEqual((r.returncode, body), (0, "no-adr: a typo\n"), r.stderr)
        self.assertNotIn("::warning::", r.stdout)

    def test_a_failed_read_warns_before_it_falls_back(self):
        r, body = self.run_step("echo 'gh: Resource not accessible by integration (HTTP 403)' >&2; exit 1")
        self.assertEqual((r.returncode, body), (0, "as opened\n"), r.stderr)
        self.assertIn("::warning::", r.stdout)
        self.assertIn("HTTP 403", r.stdout)
        self.assertIn("push a commit", r.stdout)
        # suite-check.yml's own `permissions:` caps the token, so a caller's grant can't be the way out.
        self.assertNotIn("grant", r.stdout)


class Actionlint(unittest.TestCase):
    """self-check.yml runs only an actionlint download whose SHA-256 matches."""

    ROOT = Path(__file__).resolve().parent.parent

    def test_a_download_that_does_not_match_its_checksum_never_runs(self):
        wf = yaml.safe_load((self.ROOT / ".github/workflows/self-check.yml").read_text(encoding="utf-8"))
        step = next(s for s in wf["jobs"]["actionlint"]["steps"] if s.get("name") == "actionlint")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bin").mkdir()
            # A tampered download, saved with `-o FILE` or printed: running it leaves a file called `ran`.
            (root / "bin/curl").write_text(
                f"#!/bin/sh\nout=/dev/stdout\nwhile [ $# -gt 0 ]; do [ \"$1\" != -o ] || out=$2; shift; done\n"
                f"echo 'touch \"{tmp}/ran\"' > \"$out\"\n", encoding="utf-8")
            (root / "bin/curl").chmod(0o755)
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "RUNNER_TEMP": tmp,
                   **{k: str(v) for k, v in (step.get("env") or {}).items()}}
            r = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp, env=env, capture_output=True, text=True)
            self.assertFalse((root / "ran").exists(), "the unverified download was run")
            self.assertNotEqual(r.returncode, 0, r.stdout)
            self.assertIn("actionlint.tar.gz: FAILED", r.stdout)


_OWNER_TOKEN = re.compile(
    r"^@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:/[A-Za-z0-9_.-]+)?$|^[^@\s]+@[^@\s]+\.[^@\s]+$"
)
_PINNED_SECRET_REF = re.compile(r"@(?:<sha>|[0-9a-f]{40}|v\d+\.\d+\.\d+)$")


def _parse_codeowners(text: str) -> dict[str, list[str]]:
    owned: dict[str, list[str]] = {}
    for raw in text.splitlines():
        stripped = raw.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        # Strip inline comment starting at the first unescaped '#'.
        line = re.split(r"(?<!\\)#", stripped, maxsplit=1)[0].strip()
        if not line:
            continue
        parts = line.split()
        owners = [tok for tok in parts[1:] if _OWNER_TOKEN.match(tok)]
        owned[parts[0]] = owners
    return owned


class Codeowners(unittest.TestCase):
    """The review gate covers itself: a PR can't drop an owner, or change a workflow, without asking one."""

    def test_the_gate_and_the_workflows_have_an_owner(self):
        text = (Path(__file__).resolve().parent.parent / ".github/CODEOWNERS").read_text(encoding="utf-8")
        owned = _parse_codeowners(text)
        for path in ("/.github/", "/.github/CODEOWNERS", "/AGENTS.md", "/CLAUDE.md",
                     "/.bolt/", "/scripts/", "/adr/", "/typecheck/", "/INVARIANTS.md"):
            self.assertTrue(owned.get(path), path)

    def test_inline_comments_and_non_owners_do_not_satisfy_gate(self):
        base_paths = ("/.github/CODEOWNERS", "/AGENTS.md", "/CLAUDE.md",
                      "/.bolt/", "/scripts/", "/adr/", "/typecheck/", "/INVARIANTS.md")
        valid_rest = "\n".join(f"{p} @smk762" for p in base_paths)
        for bad_line in (
            "/.github/ # owner removed",
            "/.github/ placeholder",
            "  # /.github/ @smk762",
        ):
            with self.subTest(bad_line=bad_line):
                fake = f"{bad_line}\n{valid_rest}\n"
                with mock.patch.object(Path, "read_text", return_value=fake):
                    with self.assertRaises(AssertionError):
                        self.test_the_gate_and_the_workflows_have_an_owner()


class ReadmeExamples(unittest.TestCase):
    """An example that hands argus-ci a secret pins it: moving refs change what runs with the secret."""

    def test_no_example_passes_a_secret_to_a_moving_tag(self):
        readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        checked = 0
        for block in re.findall(r"```yaml\n(.*?)```", readme, re.DOTALL):
            # Each `uses:` with what it is given: up to the next `uses:`.
            for ref, given in re.findall(r"uses: (smk762/argus-ci/\S+)(.*?)(?=\buses:|\Z)", block, re.DOTALL):
                if re.search(r"\bsecrets\s*:|secrets\.", given):
                    checked += 1
                    self.assertRegex(ref, _PINNED_SECRET_REF, ref)
        self.assertGreaterEqual(checked, 3)

    def test_rejects_any_moving_ref_not_only_v1(self):
        for bad_ref in ("@main", "@dev", "@v2", "@v1.2", "@v1"):
            with self.subTest(bad_ref=bad_ref):
                fake = (
                    "```yaml\n"
                    f"uses: smk762/argus-ci/.github/workflows/docs-check.yml{bad_ref}\n"
                    "secrets: inherit\n"
                    "```\n"
                ) * 3
                with mock.patch.object(Path, "read_text", return_value=fake):
                    with self.assertRaises(AssertionError):
                        self.test_no_example_passes_a_secret_to_a_moving_tag()


class SuiteRulesBaseline(unittest.TestCase):
    """The base branch's baseline: absent is first adoption, any other git failure fails the step."""

    ROOT = Path(__file__).resolve().parent.parent

    def step(self) -> str:
        wf = yaml.safe_load((self.ROOT / ".github/workflows/suite-rules.yml").read_text(encoding="utf-8"))
        return next(s for s in wf["jobs"]["suite-rules"]["steps"] if s.get("name") == "The base branch's baseline")["run"]

    def run_in(self, root: Path, base_ref: str) -> tuple[subprocess.CompletedProcess, str]:
        env_file = root / "github_env"
        env_file.write_text("", encoding="utf-8")
        env = {**os.environ, "BASE_REF": base_ref, "RUNNER_TEMP": str(root), "GITHUB_ENV": str(env_file)}
        r = subprocess.run(["bash", "-e", "-c", self.step()], cwd=root / "repo", env=env, capture_output=True, text=True)
        return r, env_file.read_text(encoding="utf-8")

    def test_absent_is_adoption_present_is_read_and_unresolved_fails(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
            g("init", "-q", "-b", "dev")
            g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
            g("update-ref", "refs/remotes/origin/dev", "HEAD")
            r, env = self.run_in(root, "dev")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("first adoption", r.stdout)
            self.assertNotIn("BASE_BASELINE", env)
            (repo / ".suite-rules-baseline.json").write_text('{"entries": []}\n', encoding="utf-8")
            g("add", ".")
            g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "baseline")
            g("update-ref", "refs/remotes/origin/dev", "HEAD")
            r, env = self.run_in(root, "dev")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("BASE_BASELINE=", env)
            # A base that did not fetch is not first adoption: the ratchet must not be skipped.
            r, env = self.run_in(root, "no-such-branch")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("does not resolve", r.stdout)
            self.assertNotIn("BASE_BASELINE", env)

    def test_a_push_compares_against_the_previous_commit(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
            g("init", "-q", "-b", "dev")
            (repo / ".suite-rules-baseline.json").write_text('{"entries": []}\n', encoding="utf-8")
            g("add", ".")
            g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
            before = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                                    capture_output=True, text=True).stdout.strip()
            env_file = root / "github_env"
            env_file.write_text("", encoding="utf-8")
            env = {**os.environ, "BASE_REF": "", "EVENT_BEFORE": before, "DEFAULT_BRANCH": "dev",
                   "RUNNER_TEMP": str(root), "GITHUB_ENV": str(env_file)}
            r = subprocess.run(["bash", "-e", "-c", self.step()], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("BASE_BASELINE=", env_file.read_text(encoding="utf-8"))

    def test_a_force_push_and_a_run_on_an_older_ref_find_their_base(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            up, repo, env_file = root / "up", root / "repo", root / "github_env"
            up.mkdir()

            def g(cwd, *a):
                return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                      check=True, capture_output=True, text=True).stdout.strip()

            def commit(entries):
                (up / ".suite-rules-baseline.json").write_text(f'{{"entries": [{entries}]}}\n', encoding="utf-8")
                g(up, "add", ".")
                g(up, "commit", "-q", "-m", "c")
                return g(up, "rev-parse", "HEAD")

            def run(before):
                env_file.write_text("", encoding="utf-8")
                env = {**os.environ, "BASE_REF": "", "EVENT_BEFORE": before, "DEFAULT_BRANCH": "dev",
                       "RUNNER_TEMP": str(root), "GITHUB_ENV": str(env_file)}
                r = subprocess.run(["bash", "-e", "-c", self.step()], cwd=repo, env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
                return (root / "base-baseline.json").read_text(encoding="utf-8")

            g(up, "init", "-q", "-b", "dev")
            g(up, "config", "uploadpack.allowAnySHA1InWant", "true")
            older = commit("1, 2")
            replaced = commit("3")
            g(up, "reset", "-q", "--hard", older)
            commit("1")
            # file:// so the clone holds only what the branches reach, as actions/checkout's does.
            g(root, "clone", "-q", up.as_uri(), str(repo))
            self.assertIn("[3]", run(replaced))
            # A manual run on the older commit is held to that commit, not to the smaller baseline on dev's tip.
            g(repo, "checkout", "-q", older)
            self.assertIn("[1, 2]", run(""))

    def test_deleting_the_prompt_allowlist_fails_when_the_base_has_it(self):
        import tempfile
        wf = yaml.safe_load((self.ROOT / ".github/workflows/suite-rules.yml").read_text(encoding="utf-8"))
        step = next(s for s in wf["jobs"]["suite-rules"]["steps"] if s.get("name") == "Test prompts")["run"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
            g("init", "-q", "-b", "dev")
            (repo / ".suite-prompts-allowlist.txt").write_text("# empty\n", encoding="utf-8")
            g("add", ".")
            g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "allow")
            g("update-ref", "refs/remotes/origin/dev", "HEAD")
            (repo / ".suite-prompts-allowlist.txt").unlink()
            env = {**os.environ, "BASE_REF": "dev", "EVENT_BEFORE": "", "DEFAULT_BRANCH": "dev",
                   "RUNNER_TEMP": str(root)}
            r = subprocess.run(["bash", "-e", "-c", step], cwd=repo, env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("missing here", r.stdout)

    def test_generated_rules_drift_check_sees_untracked_files(self):
        import tempfile
        wf = yaml.safe_load((self.ROOT / ".github/workflows/suite-rules-self-test.yml").read_text(encoding="utf-8"))
        step = next(
            s for s in wf["jobs"]["self-test"]["steps"] if s.get("name") == "Generated rules are up to date"
        )["run"]
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            semgrep_dir = repo / "suite-rules" / "semgrep"
            semgrep_dir.mkdir(parents=True)
            (semgrep_dir / "_generate.py").write_text(
                "from pathlib import Path\n"
                "(Path(__file__).parent / 'new-rule.yml').write_text('rules: []\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )
            g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
            g("init", "-q", "-b", "dev")
            g("add", ".")
            g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
            r = subprocess.run(["bash", "-e", "-c", step], cwd=repo, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("new-rule.yml", r.stdout)


class ReleaseNotes(unittest.TestCase):
    """release-tag.yml: a verified tag gets a GitHub Release whose notes are its CHANGELOG.md section."""

    ROOT = Path(__file__).resolve().parent.parent
    JOBS = yaml.safe_load((ROOT / ".github/workflows/release-tag.yml").read_text(encoding="utf-8"))["jobs"]

    def notes(self, changelog: str, tag: str) -> tuple[int, str]:
        step = next(s for s in self.JOBS["github-release"]["steps"] if "notes" in s.get("name", ""))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
            run = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=d, capture_output=True, text=True, timeout=30,
                                 env={"PATH": os.environ["PATH"], "GITHUB_REF_NAME": tag, "RUNNER_TEMP": d})
            notes_text = (Path(d) / "notes.md").read_text(encoding="utf-8") if run.returncode == 0 else ""
            return run.returncode, notes_text

    def test_notes_returns_empty_string_when_step_fails_before_writing_notes(self):
        failed = subprocess.CompletedProcess(args=["bash"], returncode=1, stdout="", stderr="err")
        with mock.patch.object(subprocess, "run", return_value=failed):
            self.assertEqual(self.notes("", "v1.4.0"), (1, ""))

    def test_readme_pages_deploy_example_pins_checkout_by_sha(self):
        readme = (self.ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("## `actions/pages-deploy`", 1)[1].split("## `actions/indexnow`", 1)[0]
        self.assertRegex(section, r"uses:\s+actions/checkout@[0-9a-f]{40}\b")
        self.assertNotRegex(section, r"uses:\s+actions/checkout@v\d+\b")

    def test_claude_md_branches_does_not_prescribe_direct_push_to_main(self):
        claude = (self.ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        branches = claude.split("## Branches", 1)[1]
        self.assertNotIn("origin/dev:main", branches)

    def test_only_a_verified_tag_is_released_and_only_that_job_writes(self):
        self.assertEqual(self.JOBS["github-release"]["needs"], "signed")
        self.assertEqual([n for n, j in self.JOBS.items() if "permissions" in j], ["github-release"])

    def test_the_tag_is_verified_in_full_over_its_whole_history(self):
        # `--tree-only` checks Bolt-Tree and skips Bolt-Commit. The full check reads the commit's ancestors, so
        # the tag's history has to be fetched: git-bolt refuses a shallow clone.
        steps = self.JOBS["signed"]["steps"]
        verify = next(s["run"] for s in steps if s.get("name") == "git bolt verify tag")
        self.assertIn('git bolt verify tag "$TAG"', verify)
        self.assertNotIn("--tree-only", verify)
        self.assertNotIn("--allow-unsigned", verify)
        fetch = next(s["run"] for s in steps if s.get("name", "").startswith("Fetch the tag"))
        self.assertIn("--unshallow", fetch)
        self.assertNotIn("--depth", fetch)
        self.assertLess(steps.index(next(s for s in steps if s.get("run") == fetch)),
                        steps.index(next(s for s in steps if s.get("run") == verify)))

    def test_the_notes_are_that_versions_section(self):
        log = "# Changelog\n\n## [Unreleased]\n\n- next\n\n## [1.10.0] - 2026-01-02\n\n- ten\n\n## [1.1.0] - 2026-01-01\n\n- one\n"
        self.assertEqual(self.notes(log, "v1.10.0"), (0, "\n- ten\n\n"))
        self.assertEqual(self.notes(log, "v1.1.0"), (0, "\n- one\n"))

    def test_a_missing_or_empty_section_fails(self):
        self.assertEqual(self.notes("## [Unreleased]\n\n- next\n", "v1.4.0")[0], 1)
        self.assertEqual(self.notes("## [1.4.0] - 2026-01-01\n\n## [1.3.0] - 2026-01-01\n\n- x\n", "v1.4.0")[0], 1)

    def publish(self, *, exists: bool) -> list[str]:
        """The `gh release` commands the publish step runs when a Release for the tag does or does not exist."""
        step = next(s for s in self.JOBS["github-release"]["steps"] if s.get("name") == "Create or update the GitHub Release")
        sha = "a" * 40
        with tempfile.TemporaryDirectory() as d:
            gh = Path(d) / "gh"
            gh.write_text(
                f'#!/bin/sh\n'
                f'if [ "$1" = api ]; then echo "commit {sha}"; exit 0; fi\n'
                f'[ "$2" != view ] || exit {0 if exists else 1}\n'
                f'echo "$*" >> "{d}/calls"\n',
                encoding="utf-8",
            )
            gh.chmod(0o755)
            subprocess.run(
                ["bash", "-e", "-c", step["run"]], cwd=d, check=True, capture_output=True, timeout=30,
                env={"PATH": f"{d}:{os.environ['PATH']}", "GITHUB_REF_NAME": "v1.4.0",
                     "GITHUB_REPOSITORY": "smk762/argus-ci", "VERIFIED_SHA": sha, "RUNNER_TEMP": d},
            )
            return (Path(d) / "calls").read_text(encoding="utf-8").splitlines()

    def test_an_existing_draft_release_is_published(self):
        [call] = self.publish(exists=True)
        self.assertTrue(call.startswith("release edit v1.4.0 "), call)
        self.assertIn("--draft=false", call)
        [call] = self.publish(exists=False)
        self.assertTrue(call.startswith("release create v1.4.0 "), call)

    def test_every_released_version_has_a_section(self):
        log = (self.ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        for version in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"):
            self.assertEqual(self.notes(log, f"v{version}")[0], 0, version)


    def test_suite_rules_disables_globbing_for_paths_and_branch_rules_fetches_full_history(self):
        sr = yaml.safe_load((self.ROOT / ".github/workflows/suite-rules.yml").read_text(encoding="utf-8"))
        check_step = next(s for s in sr["jobs"]["suite-rules"]["steps"] if s.get("name") == "Check")
        self.assertIn("set -f", check_step["run"])
        br = yaml.safe_load((self.ROOT / ".github/workflows/branch-rules.yml").read_text(encoding="utf-8"))
        co = br["jobs"]["pr-base"]["steps"][0]
        self.assertEqual((co.get("with") or {}).get("fetch-depth"), 0)


class AgentStub(unittest.TestCase):
    """The command that fetches an agent's instructions refuses a base that isn't https itself, not only in prose."""

    ROOT = Path(__file__).resolve().parent.parent

    def fetch(self, stub: str, base: str) -> tuple[int, str]:
        """(exit code, the arguments curl got) from running *stub*'s fetch command with *base*. curl is a fake."""
        command = re.search(r"^`(.*/audit/agent-flow\?repo=argus-ci\")`", (self.ROOT / stub).read_text(encoding="utf-8"), re.M)
        self.assertIsNotNone(command, stub)
        with tempfile.TemporaryDirectory() as tmp:
            curl = Path(tmp) / "curl"
            curl.write_text(f'#!/bin/sh\necho "$@" > "{tmp}/args"\n', encoding="utf-8")
            curl.chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "AI_AUDIT_PUBLIC_BASE_URL": base}
            code = subprocess.run(["bash", "-c", command.group(1)], env=env, capture_output=True, timeout=30).returncode
            args = Path(tmp) / "args"
            return code, args.read_text(encoding="utf-8") if args.exists() else ""

    def test_only_an_https_host_is_fetched_and_redirects_stay_on_https(self):
        for stub in ("AGENTS.md", ".cursor/rules/agent-coding-packs.mdc"):
            for base in ("https://audit.example.com", "https://audit.example.com:8443"):
                with self.subTest(stub=stub, base=base):
                    code, args = self.fetch(stub, base)
                    self.assertEqual(code, 0)
                    self.assertIn("--proto =https --proto-redir =https", args)
                    self.assertIn(f"{base}/audit/agent-flow?repo=argus-ci", args)
            for base in ("", "http://audit.example.com", "file:///etc", "https://audit.example.com@evil.example",
                         "https://evil.example/x?y="):
                with self.subTest(stub=stub, base=base):
                    code, args = self.fetch(stub, base)
                    self.assertNotEqual(code, 0)
                    self.assertEqual(args, "", "curl ran")


class PagesDeployNewestTag(unittest.TestCase):
    """pages-deploy's check step, run against a fake `gh` that lists tags."""

    ACTION = Path(__file__).resolve().parent.parent / ".github/actions/pages-deploy"

    def check(self, tag: str, gh: str) -> tuple[int, str]:
        steps = yaml.safe_load((self.ACTION / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
        run = next(s["run"] for s in steps if s.get("id") == "check")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            Path(tmp, "gh").write_text(f"#!/bin/sh\n{gh}\n", encoding="utf-8")
            Path(tmp, "gh").chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "GITHUB_ACTION_PATH": str(self.ACTION),
                   "GITHUB_OUTPUT": str(out), "EVENT": "push", "REF": f"refs/tags/{tag}", "SHA": "a" * 40,
                   "PROD_FROM": "tag", "HAS_TOKEN": "true", "REPO": "o/r"}
            # `shell: bash` in an action is `bash --noprofile --norc -eo pipefail {0}`
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                               env=env, capture_output=True, text=True)
            return r.returncode, out.read_text(encoding="utf-8") if out.exists() else ""

    def test_a_pre_release_neither_blocks_the_release_nor_deploys(self):
        tags = "printf '%s\\n' v1.1.0 v1.2.0-rc1 v1.2.0 v1.2.0rc2 v1 tiles-1 v1.10.0-beta"
        for tag, go in (("v1.2.0", "true"), ("v1.1.0", "false"), ("v1.2.0-rc1", "false"), ("v1.10.0-beta", "false")):
            with self.subTest(tag=tag):
                rc, out = self.check(tag, tags)
                self.assertEqual(rc, 0)
                self.assertIn(f"go={go}\n", out)

    def test_an_unreadable_tag_list_fails_the_step(self):
        rc, out = self.check("v1.2.0", "echo v1.1.0; exit 1")
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")

    def test_branch_moved_reason_handles_sed_metacharacters(self):
        steps = yaml.safe_load((self.ACTION / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
        run = next(s["run"] for s in steps if s.get("id") == "check")
        # Override plan.py output indirectly by testing a branch with & and | via a fake plan.py?
        # Even better: test the exact check step with a fake plan.py wrapper or special branch name.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            # Stub python3 to emit a branch head containing '&' and '|' (valid git branch chars)
            Path(tmp, "python3").write_text(
                "#!/bin/sh\nprintf 'go=true\\nhead=branch:feat/a&b|c\\nreason=\\n'\n",
                encoding="utf-8",
            )
            Path(tmp, "python3").chmod(0o755)
            Path(tmp, "gh").write_text("#!/bin/sh\necho bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n", encoding="utf-8")
            Path(tmp, "gh").chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "GITHUB_ACTION_PATH": str(self.ACTION),
                   "GITHUB_OUTPUT": str(out), "EVENT": "push", "REF": "refs/heads/feat/a&b|c", "SHA": "a" * 40,
                   "PROD_FROM": "tag", "HAS_TOKEN": "true", "REPO": "o/r"}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn("go=false\n", text)
            self.assertIn("reason=feat/a&b|c has moved past aaaaaaa; its own run deploys\n", text)

    def test_deploy_step_skips_upload_when_branch_or_tag_moved(self):
        steps = yaml.safe_load((self.ACTION / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
        deploy_step = next(s for s in steps if s.get("id") == "deploy")
        run = deploy_step["run"]
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp, "dist")
            dist.mkdir()
            ran = Path(tmp, "npx_ran")
            Path(tmp, "gh").write_text("#!/bin/sh\necho bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n", encoding="utf-8")
            Path(tmp, "gh").chmod(0o755)
            Path(tmp, "npx").write_text(f"#!/bin/sh\ntouch {ran}\necho https://x.y.pages.dev\n", encoding="utf-8")
            Path(tmp, "npx").chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{tmp}:{os.environ['PATH']}",
                "GITHUB_ACTION_PATH": str(self.ACTION),
                "GITHUB_OUTPUT": str(Path(tmp, "out")),
                "GITHUB_STEP_SUMMARY": str(Path(tmp, "summary")),
                "RUNNER_TEMP": tmp,
                "EVENT": "push",
                "REF": "refs/heads/dev",
                "PROD_FROM": "tag",
                "REPO": "o/r",
                "GH_TOKEN": "tok",
                "ENVIRONMENT": "staging",
                "BRANCH": "dev",
                "DIR": str(dist),
                "PROJECT": "demo",
                "SITE": "https://demo.example",
                "SHA": "a" * 40,
                "KEY": "k",
                "INDEXNOW": "false",
                "WRANGLER": "4.162.0",
            }
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(ran.exists(), "wrangler was invoked even though branch moved past SHA")
            self.assertIn("skipping upload", r.stdout)

    def test_workflow_run_tag_release_passes_newest_check(self):
        steps = yaml.safe_load((self.ACTION / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
        run = next(s["run"] for s in steps if s.get("id") == "check")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            gh = (
                "#!/bin/sh\n"
                'case "$*" in\n'
                '  *"git/ref/tags/v1.2.0"*) exit 0 ;;\n'
                '  *"repos/o/r/tags"*) printf "%s\\n" v1.1.0 v1.2.0 ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n'
            )
            Path(tmp, "gh").write_text(gh, encoding="utf-8")
            Path(tmp, "gh").chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "GITHUB_ACTION_PATH": str(self.ACTION),
                   "GITHUB_OUTPUT": str(out), "EVENT": "workflow_run", "REF": "refs/heads/v1.2.0", "SHA": "a" * 40,
                   "PROD_FROM": "tag", "HAS_TOKEN": "true", "REPO": "o/r"}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            text = out.read_text(encoding="utf-8")
            self.assertIn("go=true\n", text)
            self.assertIn("environment=production\n", text)
            self.assertIn("head=tag\n", text)

    def test_deploy_step_prefers_deployment_url_over_branch_alias(self):
        steps = yaml.safe_load((self.ACTION / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
        run = next(s["run"] for s in steps if s.get("id") == "deploy")
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp, "dist")
            dist.mkdir()
            out = Path(tmp, "out")
            Path(tmp, "gh").write_text("#!/bin/sh\necho aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n", encoding="utf-8")
            Path(tmp, "gh").chmod(0o755)
            npx = (
                "#!/bin/sh\n"
                "echo 'Deployment alias URL: https://dev.demo.pages.dev'\n"
                "echo 'Deployment complete! Take a peek over at https://deadbeef.demo.pages.dev'\n"
            )
            Path(tmp, "npx").write_text(npx, encoding="utf-8")
            Path(tmp, "npx").chmod(0o755)
            curl = (
                "#!/bin/sh\n"
                'case "$*" in\n'
                '  *-I*) printf "HTTP/2 200\\nx-robots-tag: noindex\\n" ;;\n'
                '  *) printf "%s" aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa ;;\n'
                'esac\n'
            )
            Path(tmp, "curl").write_text(curl, encoding="utf-8")
            Path(tmp, "curl").chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{tmp}:{os.environ['PATH']}",
                "GITHUB_ACTION_PATH": str(self.ACTION),
                "GITHUB_OUTPUT": str(out),
                "GITHUB_STEP_SUMMARY": str(Path(tmp, "summary")),
                "RUNNER_TEMP": tmp,
                "EVENT": "push",
                "REF": "refs/heads/dev",
                "PROD_FROM": "tag",
                "REPO": "o/r",
                "GH_TOKEN": "tok",
                "ENVIRONMENT": "staging",
                "BRANCH": "dev",
                "DIR": str(dist),
                "PROJECT": "demo",
                "SITE": "https://demo.example",
                "SHA": "a" * 40,
                "KEY": "k",
                "INDEXNOW": "false",
                "WRANGLER": "4.162.0",
            }
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("url=https://deadbeef.demo.pages.dev\n", out.read_text(encoding="utf-8"))


class ReleaseTagPublish(unittest.TestCase):
    """release-tag.yml verifies the tag still points to the verified commit before creating a Release."""

    WF = Path(__file__).resolve().parent.parent / ".github/workflows/release-tag.yml"

    def test_release_job_refuses_moved_tag(self):
        wf = yaml.safe_load(self.WF.read_text(encoding="utf-8"))
        self.assertIn("sha", wf["jobs"]["signed"].get("outputs") or {})
        steps = wf["jobs"]["github-release"]["steps"]
        publish = next(s for s in steps if s.get("name") == "Create or update the GitHub Release")
        self.assertIn("VERIFIED_SHA", publish.get("env") or {})
        with tempfile.TemporaryDirectory() as tmp:
            created = Path(tmp, "created")
            Path(tmp, "notes.md").write_text("notes\n", encoding="utf-8")
            gh_script = (
                "#!/bin/sh\n"
                'if [ "$1" = "api" ]; then\n'
                '  echo "commit bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"\n'
                '  exit 0\n'
                'fi\n'
                f'if [ "$1" = "release" ] && [ "$2" = "create" ]; then touch {created}; exit 0; fi\n'
                'exit 1\n'
            )
            Path(tmp, "gh").write_text(gh_script, encoding="utf-8")
            Path(tmp, "gh").chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{tmp}:{os.environ['PATH']}",
                "RUNNER_TEMP": tmp,
                "GITHUB_REF_NAME": "v1.6.0",
                "GITHUB_REPOSITORY": "smk762/argus-ci",
                "GH_TOKEN": "tok",
                "VERIFIED_SHA": "a" * 40,
            }
            r = subprocess.run(["bash", "-e", "-c", publish["run"]], env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0, r.stdout)
            self.assertFalse(created.exists(), "gh release create ran even though tag moved")
            self.assertIn("not verified commit", r.stdout)


class BombadilViolatedStep(unittest.TestCase):
    """bombadil.yml's `Violated properties` step, which runs only after Bombadil failed."""

    WF = Path(__file__).resolve().parent.parent / ".github/workflows/bombadil.yml"

    def violated(self, trace: str | None) -> tuple[int, str]:
        steps = [s for job in yaml.safe_load(self.WF.read_text(encoding="utf-8"))["jobs"].values() for s in job["steps"]]
        run = next(s["run"] for s in steps if s.get("id") == "violated")
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "bombadil-output").mkdir()
            if trace is not None:
                Path(tmp, "bombadil-output/trace.jsonl").write_text(trace, encoding="utf-8")
            out = Path(tmp, "out")
            env = {**os.environ, "RUNNER_TEMP": tmp, "GITHUB_WORKSPACE": tmp, "GITHUB_OUTPUT": str(out)}
            r = subprocess.run(
                ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                env=env,
                capture_output=True,
                text=True,
            )  # GitHub's default bash shell: bash --noprofile --norc -eo pipefail {0}
            return r.returncode, out.read_text(encoding="utf-8") if out.exists() else ""

    def test_violated_uses_github_default_bash_flags(self):
        from unittest import mock

        seen: list[list[str]] = []

        def fake_run(argv, **kwargs):
            seen.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        with mock.patch.object(subprocess, "run", fake_run):
            self.violated("")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][:6], ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c"])

    # GitHub's runner has jq, and must run this; a sandbox without it can't.
    @unittest.skipUnless(shutil.which("jq") or os.environ.get("GITHUB_ACTIONS"), "needs jq")
    def test_violations_are_named_once_each(self):
        trace = '{"violations":[{"name":"b"},{"name":"a"}]}\n{"violations":[]}\n{"violations":[{"name":"a"}]}\n'
        self.assertEqual(self.violated(trace), (0, "names=a b\n"))
        self.assertEqual(self.violated(trace + '{"viol'), (0, "names=a b\n"))  # cut off mid-write

    def test_a_failure_with_no_violation_fails_the_step(self):
        for trace in (None, "", '{"violations":[]}\n', "{}\n", "not json\n"):
            with self.subTest(trace=trace):
                rc, out = self.violated(trace)
                self.assertEqual((rc, out), (1, ""))


class SuiteRulesPromptsStep(unittest.TestCase):
    """suite-rules.yml's `Test prompts` step must fail closed when the base ref does not resolve."""

    WF = Path(__file__).resolve().parent.parent / ".github/workflows/suite-rules.yml"

    def test_unresolved_base_fails_instead_of_skipping_prompt_allowlist_guard(self):
        steps = [s for job in yaml.safe_load(self.WF.read_text(encoding="utf-8"))["jobs"].values() for s in job["steps"]]
        run = next(s["run"] for s in steps if s.get("name") == "Test prompts")
        with tempfile.TemporaryDirectory() as tmp:
            git_env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@e",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@e",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_NOSYSTEM": "1",
            }
            subprocess.run(["git", "-C", tmp, "init", "-q", "-b", "dev"], check=True, env=git_env)
            Path(tmp, "x.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", tmp, "add", "x.py"], check=True, env=git_env)
            subprocess.run(["git", "-C", tmp, "commit", "-qm", "init"], check=True, env=git_env)
            env = {**git_env, "BASE_REF": "nonexistent-branch", "EVENT_BEFORE": "", "DEFAULT_BRANCH": "dev"}
            r = subprocess.run(
                ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("::error::", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
