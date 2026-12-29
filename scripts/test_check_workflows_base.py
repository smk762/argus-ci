"""check_workflows._at: reading a workflow at the BASE tag (stdlib unittest + PyYAML)."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_workflows import _at, main  # noqa: E402

WF = "on:\n  workflow_call:\n    inputs:\n      a:\n        type: string\n"


class At(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cwd = os.getcwd()
        git = lambda *a: subprocess.run(["git", *a], cwd=self.root, check=True, capture_output=True)  # noqa: E731
        git("init", "-q", "-b", "dev")
        (self.root / ".github/workflows").mkdir(parents=True)
        (self.root / ".github/workflows/w.yml").write_text(WF, encoding="utf-8")
        git("add", ".")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "w")
        git("tag", "v1")
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def test_present_reads_and_absent_is_none(self):
        self.assertEqual(_at("v1", Path(".github/workflows/w.yml"))["inputs"]["a"]["type"], "string")
        self.assertIsNone(_at("v1", Path(".github/workflows/new.yml")))

    def test_a_git_failure_is_not_absence(self):
        # None would skip the compatibility check; a base that does not resolve is an error.
        with self.assertRaises(RuntimeError):
            _at("no-such-tag", Path(".github/workflows/w.yml"))

    def test_an_absolute_path_is_refused(self):
        with self.assertRaises(ValueError):
            _at("v1", (self.root / ".github/workflows/w.yml").resolve())

    def _main(self, base: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return main([base]), out.getvalue()

    def test_a_base_whose_workflows_cannot_be_listed_fails(self):
        # An empty listing would compare nothing and pass.
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "rm", "-rq", "--cached", ".github"], check=True, capture_output=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "none"], check=True, capture_output=True)
        subprocess.run([*git, "tag", "v2"], check=True, capture_output=True)
        code, out = self._main("v2")
        self.assertEqual(code, 2, out)
        self.assertIn("cannot list .github/workflows at v2", out)

    def test_a_base_with_an_empty_workflows_tree_fails(self):
        # git lists an empty tree with exit 0 and no names; that must not pass as "nothing to compare".
        def git(*args: str, stdin: str = "") -> str:
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], input=stdin,
                                  check=True, capture_output=True, text=True).stdout.strip()

        workflows = git("mktree", stdin=f"040000 tree {git('mktree')}\tworkflows\n")
        root = git("mktree", stdin=f"040000 tree {workflows}\t.github\n")
        git("tag", "v3", git("commit-tree", root, "-m", "empty"))
        code, out = self._main("v3")
        self.assertEqual(code, 2, out)
        self.assertIn("cannot list .github/workflows at v3", out)

    def test_a_removed_workflow_with_a_space_in_its_name_is_reported(self):
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        Path(".github/workflows/my flow.yml").write_text(WF, encoding="utf-8")
        subprocess.run([*git, "add", "."], check=True, capture_output=True)
        subprocess.run([*git, "commit", "-q", "-m", "space"], check=True, capture_output=True)
        subprocess.run([*git, "tag", "v1.1.0"], check=True, capture_output=True)
        Path(".github/workflows/my flow.yml").unlink()
        code, out = self._main("v1.1.0")
        self.assertEqual(code, 1, out)
        self.assertIn("my flow.yml: a reusable workflow at v1.1.0 was removed", out)

    def test_a_base_that_is_not_a_release_tag_is_refused(self):
        # A breaking change compared with the commit or branch that holds it would find nothing to report.
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        Path(".github/workflows/w.yml").write_text(
            "on:\n  workflow_call:\npermissions:\n  contents: read\n", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "drop input a"], check=True, capture_output=True)
        code, out = self._main("v1")
        self.assertEqual(code, 1, out)
        subprocess.run([*git, "branch", "v2"], check=True, capture_output=True)
        subprocess.run([*git, "tag", "wip"], check=True, capture_output=True)
        for base in ("HEAD", "dev", "wip", "v2"):  # v2 is only a branch here
            with self.subTest(base):
                code, out = self._main(base)
                self.assertEqual(code, 2, out)

    def test_default_base_resolves_to_latest_semver_release_tag(self):
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        wf_with_b = WF + "      b:\n        type: string\n"
        Path(".github/workflows/w.yml").write_text(wf_with_b, encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "add input b"], check=True, capture_output=True)
        subprocess.run([*git, "tag", "v1.2.0"], check=True, capture_output=True)
        # Drop input b; comparing against v1 would miss it, comparing against v1.2.0 catches it.
        Path(".github/workflows/w.yml").write_text(
            "on:\n  workflow_call:\n    inputs:\n      a:\n        type: string\npermissions:\n  contents: read\n",
            encoding="utf-8",
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([])
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn("input `b` was removed", out.getvalue())


if __name__ == "__main__":
    unittest.main()
