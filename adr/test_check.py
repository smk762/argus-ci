"""Tests for adr/check.py against adr/fixtures/. Run: python3 -m unittest adr/test_check.py"""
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
import check  # noqa: E402

FIXTURES = HERE / "fixtures"


def cases(kind: str) -> list[Path]:
    return sorted(p for p in (FIXTURES / kind).iterdir() if p.is_dir() and p.name != "base")


def expected(case: Path) -> list[str]:
    f = case / "EXPECT"
    return [line for line in f.read_text().splitlines() if line] if f.is_file() else []


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = check.main(list(argv))
    return code, out.getvalue()


class Lint(unittest.TestCase):
    def test_the_good_set_passes(self):
        self.assertEqual(check.lint(check.read_tree(FIXTURES / "lint" / "good")), [])

    def test_every_bad_set_fails_with_its_message(self):
        bad = [c for c in cases("lint") if c.name != "good"]
        self.assertGreaterEqual(len(bad), 10)
        for case in bad:
            with self.subTest(case.name):
                want = expected(case)
                self.assertTrue(want, f"{case.name} has no EXPECT file")
                errors = check.lint(check.read_tree(case))
                for w in want:
                    self.assertTrue(any(w in e for e in errors), f"{case.name}: no error contains {w!r}: {errors}")

    def test_cli_exit_codes_and_annotations(self):
        self.assertEqual(run("lint", "--root", str(FIXTURES / "lint" / "good"))[0], 0)
        code, out = run("lint", "--root", str(FIXTURES / "lint" / "bad-status"))
        self.assertEqual(code, 1)
        self.assertIn("::error file=docs/adr/0001-pin-reusable-workflows-at-v1.md::status `approved`", out)

    def test_a_repo_with_no_adrs_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("lint", "--root", tmp), (0, "No docs/adr/: nothing to check.\n"))

    def test_the_template_comment_is_not_part_of_the_value(self):
        adr, errors = check.parse("docs/adr/0001-x.md", "---\nstatus: accepted  # proposed | accepted\n---\n# 0001. X\n")
        self.assertEqual((adr.meta["status"], errors), ("accepted", []))


class Immutable(unittest.TestCase):
    def test_each_case(self):
        base = check.read_tree(FIXTURES / "immutable" / "base")
        for case in cases("immutable"):
            with self.subTest(case.name):
                errors = check.immutable(base, check.read_tree(case))
                want = expected(case)
                if not want:
                    self.assertEqual(errors, [], case.name)
                for w in want:
                    self.assertTrue(any(w in e for e in errors), f"{case.name}: no error contains {w!r}: {errors}")

    def test_against_a_git_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args: str) -> None:
                subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True)

            def checkout(case: str) -> None:
                shutil.rmtree(root / "docs", ignore_errors=True)
                shutil.copytree(FIXTURES / "immutable" / case / "docs", root / "docs")

            git("init", "-q")
            checkout("base")
            git("add", ".")
            git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base")
            checkout("supersede")
            self.assertEqual(run("immutable", "--base", "HEAD", "--root", tmp)[0], 0)
            checkout("body-edit")
            code, out = run("immutable", "--base", "HEAD", "--root", tmp)
            self.assertEqual(code, 1)
            self.assertIn("::error file=docs/adr/0003-lint-with-ruff.md::an accepted ADR changed", out)

    def test_a_base_with_no_adrs_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "-C", tmp, "init", "-q"], check=True)
            subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                            "-q", "--allow-empty", "-m", "empty"], check=True)
            self.assertEqual(run("immutable", "--base", "HEAD", "--root", tmp)[0], 0)


if __name__ == "__main__":
    unittest.main()
