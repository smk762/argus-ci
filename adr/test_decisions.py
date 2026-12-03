"""Tests for adr/decisions.py against the fixture PRs in adr/fixtures/decisions/.

Run: python3 -m unittest adr/test_decisions.py
"""
from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import decisions  # noqa: E402

CASES = HERE / "fixtures" / "decisions"


def expect(case: Path) -> tuple[str, list[str]]:
    lines = (case / "EXPECT").read_text().splitlines()
    verdict = next(line.split(": ", 1)[1] for line in lines if line.startswith("verdict: "))
    return verdict, [line.split(": ", 1)[1] for line in lines if line.startswith("trigger: ")]


class FixturePrs(unittest.TestCase):
    def test_each_fixture_pr(self):
        cases = sorted(p for p in CASES.iterdir() if p.is_dir())
        self.assertGreaterEqual(len(cases), 20)
        for case in cases:
            with self.subTest(case.name):
                verdict, want = expect(case)
                changes = decisions.dir_changes(case / "base", case / "head")
                repo = (case / "REPO").read_text().strip() if (case / "REPO").is_file() else None
                ok, hit, why = decisions.verdict(changes, (case / "BODY").read_text(), repo)
                self.assertEqual("pass" if ok else "fail", verdict, f"{case.name}: {why}; triggers {hit}")
                self.assertEqual(sorted(hit), sorted(want), case.name)

    def test_cli_against_git(self):
        case = CASES / "dependency-added"
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args: str) -> None:
                subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                               check=True, capture_output=True)

            git("init", "-q")
            shutil.copytree(case / "base", tmp, dirs_exist_ok=True)
            Path(tmp, "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff")  # binary files are never read as text
            git("add", ".")
            git("commit", "-qm", "base")
            shutil.copytree(case / "head", tmp, dirs_exist_ok=True)
            Path(tmp, "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x01\xfe")
            git("commit", "-qam", "head")

            def run(body: str) -> tuple[int, str]:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = decisions.main(["--root", tmp, "--base", "HEAD~1", "--body", body])
                return code, out.getvalue()

            code, out = run("Adds httpx.")
            self.assertEqual(code, 1)
            self.assertIn("adds runtime dependency `httpx`", out)
            self.assertIn("::error title=Decision without an ADR::", out)
            code, out = run("Adds httpx.\n\nno-adr: a test fixture")
            self.assertEqual(code, 0)
            self.assertIn("::notice title=No ADR::no-adr: a test fixture", out)


class Library(unittest.TestCase):
    def test_only_cortex_is_a_library(self):
        self.assertTrue(decisions.is_library("smk762/argus-cortex"))
        self.assertTrue(decisions.is_library("argus-cortex"))
        self.assertFalse(decisions.is_library("smk762/argus-curator"))
        self.assertFalse(decisions.is_library(None))


class Yaml(unittest.TestCase):
    def test_flow_lists_and_quoted_keys(self):
        keys, items = decisions.yaml_entries('"on":\n  workflow_call:\n    inputs: {}\nports: ["80:80", 443]\n')
        self.assertIn(("on", "workflow_call", "inputs"), keys)
        self.assertEqual({i for p, i in items if p == ("ports",)}, {"80:80", "443"})


if __name__ == "__main__":
    unittest.main()
