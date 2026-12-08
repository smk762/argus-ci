"""How this repo's workflows pick and fetch argus-ci's scripts (stdlib unittest + PyYAML).

The run scripts are read out of the workflow files and run under bash, so these test the shell that CI runs.
"""
import subprocess
import unittest
from pathlib import Path

import yaml


class CalledCommitScripts(unittest.TestCase):
    """A caller runs argus-ci's scripts from the commit it called, never a copy in its own (PR-controlled) tree."""

    ROOT = Path(__file__).resolve().parent.parent

    def picks(self):
        """(workflow, step name, run script) for every step that picks a script under .argus-ci/."""
        import re
        out = []
        for path in sorted((self.ROOT / ".github/workflows").glob("*.y*ml")):
            for job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).values():
                for step in job.get("steps") or []:
                    run = step.get("run") or ""
                    if re.search(r"^\s*\w+=\.argus-ci/", run, re.MULTILINE):
                        out.append((path.name, step.get("name", ""), run))
        return out

    def run_script(self, run: str, repo: str, files: list[str]) -> subprocess.CompletedProcess:
        """Run the step's script-picking block alone, in a tree holding *files*, as *repo*."""
        import os
        import re
        import tempfile
        block = re.search(r"^( *)(\w+)=\.argus-ci/.*?^\1fi\n", run, re.MULTILINE | re.DOTALL)
        with tempfile.TemporaryDirectory() as tmp:
            for f in files:
                (Path(tmp) / f).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / f).write_text("", encoding="utf-8")
            script = f'set -eu\n{block.group(0)}echo "chose ${block.group(2)}"\n'
            env = {**os.environ, "GITHUB_REPOSITORY": repo}
            return subprocess.run(["bash", "-c", script], cwd=tmp, env=env, capture_output=True, text=True)

    def test_every_pick_is_guarded(self):
        picks = self.picks()
        self.assertGreaterEqual(len(picks), 9)
        for name, step, run in picks:
            with self.subTest(f"{name}: {step}"):
                self.assertIn('[ "$GITHUB_REPOSITORY" != smk762/argus-ci ] ||', run)
                self.assertNotIn('[ -f "$', run.split("if [ ! -f")[0])
                self.assertNotIn("if [ -f .argus-ci/", run)

    def test_a_caller_without_the_called_script_fails_closed(self):
        import re
        for name, step, run in self.picks():
            rel = re.search(r"^\s*\w+=\.argus-ci/(\S+)", run, re.MULTILINE).group(1)
            with self.subTest(f"{name}: {step}"):
                # The caller's own tree has a same-named script (a PR could have written it): it must not run.
                r = self.run_script(run, "smk762/argus-quarry", [rel])
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertIn("is not in the checkout", r.stdout)
                r = self.run_script(run, "smk762/argus-quarry", [".argus-ci/" + rel])
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(f"chose .argus-ci/{rel}", r.stdout)
                # argus-ci itself tests its own working copy.
                r = self.run_script(run, "smk762/argus-ci", [rel])
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(f"chose {rel}", r.stdout)


class SuiteRulesBaseline(unittest.TestCase):
    """The base branch's baseline: absent is first adoption, any other git failure fails the step."""

    ROOT = Path(__file__).resolve().parent.parent

    def step(self) -> str:
        wf = yaml.safe_load((self.ROOT / ".github/workflows/suite-rules.yml").read_text(encoding="utf-8"))
        return next(s for s in wf["jobs"]["suite-rules"]["steps"] if s.get("name") == "The base branch's baseline")["run"]

    def run_in(self, root: Path, base_ref: str) -> tuple[subprocess.CompletedProcess, str]:
        import os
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


if __name__ == "__main__":
    unittest.main()
