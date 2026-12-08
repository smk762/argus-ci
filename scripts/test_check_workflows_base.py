"""check_workflows._at: reading a workflow at the BASE tag (stdlib unittest + PyYAML)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_workflows import _at  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
