"""import-contracts/check.py. Lint fixtures are real packages; ratchet fixtures are the
.importlinter pair. Run: python3 -m unittest import-contracts/test_check.py
"""
from __future__ import annotations

import importlib.util
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("import_contracts_check", HERE / "check.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

FIXTURES = HERE / "fixtures"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@e",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@e",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "PATH": "/usr/bin:/bin:/usr/local/bin:/home/ubuntu/.local/bin",
}


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = check.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=GIT_ENV)


class LintFixtures(unittest.TestCase):
    def test_each_fixture_matches_its_expect_file(self):
        cases = [p for p in sorted(FIXTURES.iterdir()) if (p / ".importlinter").is_file()]
        self.assertGreaterEqual(len(cases), 4)
        for case in cases:
            expect = (case / "EXPECT").read_text(encoding="utf-8").strip()
            with self.subTest(case.name):
                code, out, err = run("lint", "--root", str(case))
                if expect == "kept":
                    self.assertEqual(code, 0, out + err)
                elif expect == "broken":
                    self.assertEqual(code, 1, out + err)
                    self.assertIn("BROKEN", out)
                else:
                    self.fail(f"{case.name}: EXPECT {expect!r}")

    def test_a_missing_config_is_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run("lint", "--root", tmp)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("opt-in", out)

    def test_the_path_fallback_runs_only_the_pinned_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "lint-imports"
            config = Path(tmp) / ".importlinter"
            for version, ok in (("2.0", False), (check.IMPORT_LINTER, True)):
                fake.write_text(f"#!/bin/sh\necho 'import-linter {version}'\n", encoding="utf-8")
                fake.chmod(0o755)
                with mock.patch.dict(os.environ, {"PATH": tmp}):  # no uvx: the fallback is taken
                    if ok:
                        self.assertEqual(check._lint_argv(config), [str(fake), str(config)])
                    else:
                        with self.assertRaisesRegex(ValueError, "not " + check.IMPORT_LINTER):
                            check._lint_argv(config)

    def test_forbidding_an_uninstalled_package_needs_include_external_packages(self):
        # Without the setting, import-linter refuses the contract instead of seeing the import.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(FIXTURES / "external-forbidden", root, dirs_exist_ok=True)
            config = root / ".importlinter"
            config.write_text(config.read_text(encoding="utf-8").replace("True", "False"), encoding="utf-8")
            code, out, err = run("lint", "--root", str(root))
        self.assertNotEqual(code, 0)
        self.assertIn("include_external_packages=True", out + err)


class RatchetFixtures(unittest.TestCase):
    def test_each_pair_matches_its_expect_file(self):
        cases = [p for p in sorted(FIXTURES.iterdir()) if (p / "head.importlinter").is_file()]
        self.assertGreaterEqual(len(cases), 4)
        for case in cases:
            expect = (case / "EXPECT").read_text(encoding="utf-8").strip()
            head = check.ignore_imports((case / "head.importlinter").read_text(encoding="utf-8"))
            base_path = case / "base.importlinter"
            base = None if not base_path.is_file() else check.ignore_imports(base_path.read_text(encoding="utf-8"))
            with self.subTest(case.name):
                extra = check.added(head, base)
                if expect == "pass":
                    self.assertEqual(extra, [])
                elif expect == "fail":
                    self.assertTrue(extra, "a growing baseline must be reported")
                else:
                    self.fail(f"{case.name}: EXPECT {expect!r}")

    def test_a_broken_file_is_a_usage_error(self):
        with self.assertRaises(ValueError):
            check.ignore_imports("[importlinter\nno-section-end")

    def test_first_adoption_is_not_ratcheted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q", "-b", "dev")
            (root / "readme").write_text("x\n", encoding="utf-8")
            git(root, "add", "readme")
            git(root, "commit", "-q", "-m", "no contracts yet")
            shutil.copy(FIXTURES / "ratchet-adopt" / "head.importlinter", root / ".importlinter")
            code, out, err = run("ratchet", "--root", str(root), "--base", "HEAD")
        self.assertEqual(code, 0, out + err)
        self.assertIn("first adoption", out)

    def test_cli_compares_against_the_base_ref_and_a_missing_ref_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q", "-b", "dev")
            shutil.copytree(FIXTURES / "forbidden-kept" / "widget", root / "widget")
            (root / ".importlinter").write_text(
                (FIXTURES / "forbidden-kept" / ".importlinter").read_text(encoding="utf-8"), encoding="utf-8")
            git(root, "add", ".")
            git(root, "commit", "-q", "-m", "base, no ignores")
            # The new ignore is what keeps the contract. Lint passes; the ratchet must not.
            (root / "widget" / "api.py").write_text(
                "from widget.storage import load\n\ndef read():\n    return load()\n", encoding="utf-8")
            (root / ".importlinter").write_text(
                (FIXTURES / "forbidden-broken" / ".importlinter").read_text(encoding="utf-8")
                + "ignore_imports =\n    widget.api -> widget.storage\n",
                encoding="utf-8")
            code, out, err = run("check", "--root", str(root), "--base", "HEAD")
            self.assertEqual(code, 1, out + err)
            self.assertIn("KEPT", out)
            self.assertIn("widget.api -> widget.storage", err)
            self.assertIn("only shrinks", err)
            # Once that ignore is on the base, the same tree passes.
            git(root, "add", ".")
            git(root, "commit", "-q", "-m", "ignored")
            code, out, err = run("check", "--root", str(root), "--base", "HEAD")
            self.assertEqual(code, 0, out + err)
            code, _out, err = run("ratchet", "--root", str(root), "--base", "no-such-ref")
            self.assertEqual(code, 2)
            self.assertIn("cannot resolve", err)
            code, _out, err = run("ratchet", "--root", str(root), "--base=--output=x")
            self.assertEqual(code, 2)
            self.assertIn("not a revision", err)
            # Deleting the file is opting out, not a failure.
            (root / ".importlinter").unlink()
            code, out, err = run("check", "--root", str(root), "--base", "HEAD")
            self.assertEqual(code, 0, out + err)
            self.assertIn("opt-in", out)


class NoBase(unittest.TestCase):
    def test_ratchet_requires_a_base_and_check_without_one_only_lints(self):
        code, _out, err = run("ratchet", "--root", str(FIXTURES / "forbidden-kept"))
        self.assertEqual(code, 2)
        self.assertIn("--base", err)
        code, out, err = run("check", "--root", str(FIXTURES / "forbidden-kept"))
        self.assertEqual(code, 0, out + err)
        self.assertIn("KEPT", out)

    def test_lint_passes_timeout_and_handles_timeout_expired(self):
        import subprocess
        from unittest import mock

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".importlinter").write_text("[importlinter]\nroot_package = x\n")
            seen = []

            def fake_run(argv, **kwargs):
                seen.append(kwargs.get("timeout"))
                raise subprocess.TimeoutExpired(argv, kwargs.get("timeout") or 0)

            with mock.patch.object(check, "_lint_argv", return_value=["lint-imports", "cfg"]), \
                 mock.patch.object(check.subprocess, "run", fake_run):
                code = check.lint(root)
        self.assertEqual(code, 2)
        self.assertEqual(len(seen), 1)
        self.assertIsInstance(seen[0], (int, float))
        self.assertGreater(seen[0], 0)

    def test_file_at_fails_closed_on_git_error_or_non_regular_file(self):
        from types import SimpleNamespace
        from unittest import mock

        def failing_cat(root, *args):
            if args[0] == "rev-parse":
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
            if args[0] == "ls-tree":
                return SimpleNamespace(returncode=0, stdout=b"100644 blob abc123\t.importlinter\x00", stderr=b"")
            if args[0] == "cat-file":
                return SimpleNamespace(returncode=128, stdout=b"", stderr=b"corrupt object")
            raise AssertionError(f"unexpected: {args}")

        with mock.patch.object(check, "_git", failing_cat):
            with self.assertRaises(ValueError):
                check.file_at(Path("."), "HEAD", ".importlinter")

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".importlinter").mkdir()
            (root / ".importlinter" / "x").write_text("hi\n", encoding="utf-8")
            git(root, "init", "-q")
            git(root, "add", ".")
            git(root, "commit", "-q", "-m", "dir")
            with self.assertRaises(ValueError):
                check.file_at(root, "HEAD", ".importlinter")


if __name__ == "__main__":
    unittest.main()
