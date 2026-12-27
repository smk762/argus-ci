"""typecheck/check.py, against real mypy on small packages built in a temp dir.

Run: uv run --no-project --with "$(python3 typecheck/check.py pin)" python -m unittest typecheck/test_check.py
"""
from __future__ import annotations

import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
_spec = importlib.util.spec_from_file_location("typecheck_check", HERE / "check.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@e",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@e",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "PATH": "/usr/bin:/bin:/usr/local/bin",
}

CLEAN = {"src/pkg/__init__.py": "", "src/pkg/a.py": "def f(x: int) -> int:\n    return x + 1\n"}
SEEDED = {**CLEAN, "src/pkg/bad.py": 'x: int = "not an int"\n'}


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = check.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=GIT_ENV)


class Parse(unittest.TestCase):
    def test_baseline_ignores_comments_blanks_and_dot_slash(self):
        text = "# known\nsrc/pkg/a.py  # reason\n\n./src/pkg/b.py\n"
        self.assertEqual(check.parse_baseline(text), {"src/pkg/a.py", "src/pkg/b.py"})

    def test_errors_are_grouped_by_file_and_notes_are_not_errors(self):
        out = ('src/pkg/a.py:3: error: Incompatible types  [assignment]\n'
               'src/pkg/a.py:3: note: See https://example\n'
               'src/pkg/b.py:1:5: error: Name "y" is not defined  [name-defined]\n')
        self.assertEqual(sorted(check.errors_by_file(out)), ["src/pkg/a.py", "src/pkg/b.py"])

    def test_an_error_with_no_file_fails_closed(self):
        for bad in (
            "error: Duplicate module named 'pkg'\n",
            "mypy: error: Unrecognized option --bogus\n",
            "pyproject.toml: error: Invalid config\n",
            "usage: mypy [-h] ...\n",
            "Daemon crashed\n",
        ):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "did not check"):
                check.errors_by_file(bad)
        self.assertEqual(check.errors_by_file("Success: no issues found in 1 source file\n"), {})
        self.assertEqual(check.errors_by_file("src/pkg/a.py:3: warning: Unused ignore\n"), {})

    def test_judge(self):
        new, stale = check.judge({"a.py": ["a.py:1: error: x"], "b.py": ["b.py:1: error: y"]}, {"b.py", "c.py"})
        self.assertEqual((new, stale), (["a.py:1: error: x"], ["c.py"]))


class Lint(unittest.TestCase):
    """Real mypy. The seeded type error is the issue's done-when: it must fail."""

    def lint(self, files: dict[str, str], *paths: str) -> tuple[int, str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            return run("lint", "--root", str(tree(Path(tmp), files)), *paths)

    def test_clean_passes(self):
        code, out, err = self.lint(CLEAN)
        self.assertEqual(code, 0, out + err)

    def test_a_seeded_type_error_fails(self):
        code, out, err = self.lint(SEEDED)
        self.assertEqual(code, 1, out + err)
        self.assertIn("::error::src/pkg/bad.py:1", out)

    def test_a_baselined_error_passes(self):
        code, out, err = self.lint({**SEEDED, check.BASELINE: "src/pkg/bad.py\n"})
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 file(s) still listed", out)

    def test_a_baseline_entry_that_now_passes_fails(self):
        code, out, err = self.lint({**SEEDED, check.BASELINE: "src/pkg/bad.py\nsrc/pkg/a.py\n"})
        self.assertEqual(code, 1, out + err)
        self.assertIn("src/pkg/a.py has no type error now", out)

    def test_the_repo_mypy_config_is_read(self):
        # ignore_errors in the repo's own [tool.mypy] is honoured: the check runs the repo's mypy config.
        conf = '[tool.mypy]\n[[tool.mypy.overrides]]\nmodule = "pkg.bad"\nignore_errors = true\n'
        code, out, err = self.lint({**SEEDED, "pyproject.toml": conf})
        self.assertEqual(code, 0, out + err)

    def test_a_missing_path_is_a_usage_error(self):
        code, _out, err = self.lint(CLEAN, "lib/")
        self.assertEqual(code, 2)
        self.assertIn("typecheck-paths", err)

    def test_no_mypy_fails_closed(self):
        # `python -m mypy` with no mypy exits 1, as type errors do: that must not read as a clean run.
        missing = subprocess.CompletedProcess([], 1, "", f"{sys.executable}: No module named mypy\n")
        with mock.patch.object(check.subprocess, "run", return_value=missing):
            code, _out, err = self.lint(CLEAN)
        self.assertEqual(code, 2)
        self.assertIn("not installed", err)

    def test_exit_1_with_no_output_fails_closed(self):
        with mock.patch.object(check.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "")):
            self.assertEqual(self.lint(CLEAN)[0], 2)

    def test_exit_1_with_output_that_names_no_error_fails_closed(self):
        done = subprocess.CompletedProcess([], 1, "src/pkg/a.py:1: note: something went wrong\n", "")
        with mock.patch.object(check.subprocess, "run", return_value=done):
            code, _out, err = self.lint(CLEAN)
        self.assertEqual(code, 2)
        self.assertIn("something went wrong", err)


class Ratchet(unittest.TestCase):
    def repo(self, tmp: str, base: str | None) -> Path:
        root = tree(Path(tmp), CLEAN)
        git(root, "init", "-q", "-b", "dev")
        if base is not None:
            (root / check.BASELINE).write_text(base, encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "base")
        return root

    def test_first_adoption_may_start_with_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp, None)
            (root / check.BASELINE).write_text("src/pkg/a.py\n", encoding="utf-8")
            self.assertEqual(run("ratchet", "--root", tmp, "--base", "dev")[0], 0)

    def test_shrinking_passes_and_growing_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp, "src/pkg/a.py\nsrc/pkg/b.py\n")
            (root / check.BASELINE).write_text("src/pkg/a.py  # still\n", encoding="utf-8")
            self.assertEqual(run("ratchet", "--root", tmp, "--base", "dev")[0], 0)
            (root / check.BASELINE).write_text("src/pkg/a.py\nsrc/pkg/c.py\n", encoding="utf-8")
            code, out, _ = run("ratchet", "--root", tmp, "--base", "dev")
            self.assertEqual(code, 1)
            self.assertIn("src/pkg/c.py was added", out)

    def test_an_unresolvable_base_is_an_error_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, "")
            self.assertEqual(run("ratchet", "--root", tmp, "--base", "origin/nope")[0], 2)
            self.assertEqual(run("ratchet", "--root", tmp, "--base=--output=x")[0], 2)

    def test_a_base_baseline_git_cannot_read_is_an_error_not_first_adoption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp, "src/pkg/a.py\n")
            blob = subprocess.run(["git", "-C", tmp, "rev-parse", f"dev:{check.BASELINE}"], check=True,
                                  capture_output=True, text=True, env=GIT_ENV).stdout.strip()
            (root / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
            (root / check.BASELINE).write_text("src/pkg/a.py\nsrc/pkg/c.py\n", encoding="utf-8")
            code, out, err = run("ratchet", "--root", tmp, "--base", "dev")
            self.assertEqual(code, 2, out + err)
            self.assertNotIn("first adoption", out)
            self.assertIn(f"cannot read {check.BASELINE}", err)

    def test_a_base_baseline_that_is_a_symlink_is_an_error(self):
        # `git show` prints a link's target: the base would "list" whatever path the link names.
        with tempfile.TemporaryDirectory() as tmp:
            root = tree(Path(tmp), CLEAN)
            git(root, "init", "-q", "-b", "dev")
            (root / check.BASELINE).symlink_to("src/pkg/a.py")
            git(root, "add", "-A")
            git(root, "commit", "-q", "-m", "base")
            (root / check.BASELINE).unlink()
            (root / check.BASELINE).write_text("src/pkg/a.py\n", encoding="utf-8")
            code, _, err = run("ratchet", "--root", tmp, "--base", "dev")
            self.assertEqual(code, 2)
            self.assertIn("not a regular file", err)

    def test_a_base_baseline_that_is_a_directory_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tree(Path(tmp), {**CLEAN, f"{check.BASELINE}/x": "src/pkg/a.py\n"})
            git(root, "init", "-q", "-b", "dev")
            git(root, "add", "-A")
            git(root, "commit", "-q", "-m", "base")
            code, _, err = run("ratchet", "--root", tmp, "--base", "dev")
            self.assertEqual(code, 2)
            self.assertIn("not a regular file", err)

    def test_a_base_baseline_that_is_not_utf8_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tree(Path(tmp), CLEAN)
            git(root, "init", "-q", "-b", "dev")
            (root / check.BASELINE).write_bytes(b"src/pkg/\xff.py\n")
            git(root, "add", "-A")
            git(root, "commit", "-q", "-m", "base")
            (root / check.BASELINE).write_text("src/pkg/a.py\n", encoding="utf-8")
            code, _, err = run("ratchet", "--root", tmp, "--base", "dev")
            self.assertEqual(code, 2)
            self.assertIn("not UTF-8", err)

    def test_a_git_that_times_out_or_is_missing_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, "")
            for exc in (subprocess.TimeoutExpired(["git"], check.GIT_TIMEOUT), FileNotFoundError("git")):
                with mock.patch.object(check.subprocess, "run", side_effect=exc):
                    code, _, err = run("ratchet", "--root", tmp, "--base", "dev")
                self.assertEqual(code, 2)
                self.assertIn("cannot run git", err)

    def test_check_without_a_base_says_the_ratchet_did_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.repo(tmp, "")
            with mock.patch.object(check, "lint", return_value=0):
                code, out, _ = run("check", "--root", tmp)
                self.assertEqual(code, 0)
                self.assertIn("ratchet did not run", out)
                # An empty --base is a variable that expanded to nothing, not a push.
                code, _, err = run("check", "--root", tmp, "--base", "")
                self.assertEqual(code, 2)
                self.assertIn("--base is empty", err)
                self.assertNotIn("ratchet did not run", run("check", "--root", tmp, "--base", "dev")[1])

    def test_check_fails_on_a_grown_baseline_even_when_lint_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp, "")
            tree(root, SEEDED)
            (root / check.BASELINE).write_text("src/pkg/bad.py\n", encoding="utf-8")
            self.assertEqual(run("lint", "--root", tmp)[0], 0)
            self.assertEqual(run("check", "--root", tmp, "--base", "dev")[0], 1)


class Workflow(unittest.TestCase):
    """python-ci.yml wires the inputs as the README says: off by default, never templated into a script."""

    wf = yaml.safe_load((ROOT / ".github/workflows/python-ci.yml").read_text(encoding="utf-8"))

    def test_the_new_inputs_are_optional_and_off(self):
        inputs = self.wf[True]["workflow_call"]["inputs"]  # PyYAML reads the `on:` key as True
        self.assertEqual((inputs["typecheck"]["type"], inputs["typecheck"]["default"]), ("boolean", False))
        self.assertEqual((inputs["cov-fail-under"]["type"], inputs["cov-fail-under"]["default"]), ("number", 0))
        self.assertEqual(inputs["typecheck-paths"]["default"], "src/")
        for name in ("typecheck", "typecheck-paths", "cov-fail-under"):
            self.assertFalse(inputs[name].get("required", False), name)

    def test_the_type_check_runs_once_from_the_called_commit(self):
        steps = self.wf["jobs"]["test"]["steps"]
        step = next(s for s in steps if s.get("name") == "Type check")
        self.assertIn("inputs.typecheck", step["if"])
        self.assertIn("fromJSON(inputs.python-versions)[0]", step["if"])
        self.assertIn("check=.argus-ci/typecheck/check.py", step["run"])
        fetch = next(s for s in steps if s.get("with", {}).get("path") == ".argus-ci")
        self.assertEqual(fetch["with"]["ref"], "${{ job.workflow_sha || 'job.workflow_sha-is-empty' }}")
        self.assertIn("typecheck/check.py", fetch["with"]["sparse-checkout"])

    def test_coverage_is_off_at_zero(self):
        step = next(s for s in self.wf["jobs"]["test"]["steps"] if s.get("name") == "pytest")
        self.assertEqual(step["env"]["COV_FAIL_UNDER"], "${{ inputs.cov-fail-under }}")
        self.assertIn('if [ "$COV_FAIL_UNDER" != 0 ]', step["run"])

    def test_lint_refuses_path_escaping_root(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            root = parent / "repo"
            sibling = parent / "sibling"
            root.mkdir()
            sibling.mkdir()
            with mock.patch.object(check, "run_mypy") as run_mypy:
                self.assertEqual(check.lint(root, ["../sibling"]), 2)
                self.assertEqual(check.lint(root, [str(sibling)]), 2)
                run_mypy.assert_not_called()

    def test_only_a_missing_mypy_is_reported_as_not_installed(self):
        def fake(stderr: str):
            return lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1, "", stderr)

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(check.subprocess, "run", fake("/usr/bin/python3: No module named mypy\n")):
                with self.assertRaisesRegex(ValueError, "mypy is not installed"):
                    check.run_mypy(Path(tmp), ["src/"])
            broken = "ModuleNotFoundError: No module named mypy_extensions\n"
            with mock.patch.object(check.subprocess, "run", fake(broken)):
                with self.assertRaisesRegex(ValueError, "mypy exited 1:\n.*mypy_extensions") as raised:
                    check.run_mypy(Path(tmp), ["src/"])
            self.assertNotIn("not installed", str(raised.exception))

    def test_run_mypy_passes_timeout(self):
        import subprocess
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            seen = []

            def fake_run(argv, **kwargs):
                seen.append(kwargs.get("timeout"))
                raise subprocess.TimeoutExpired(argv, kwargs.get("timeout") or 0)

            with mock.patch.object(check.subprocess, "run", fake_run):
                with self.assertRaises(ValueError):
                    check.run_mypy(Path(tmp), ["src/"])
        self.assertEqual(len(seen), 1)
        self.assertIsInstance(seen[0], (int, float))
        self.assertGreater(seen[0], 0)

    def test_file_at_literal_pathspec_and_rejects_one_child_dir(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "t@t"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
            (root / "file[1].py").write_text("ok\n", encoding="utf-8")
            (root / "onlydir").mkdir()
            (root / "onlydir" / "child.py").write_text("x\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "commit", "-qm", "init"], cwd=root, check=True)

            self.assertEqual(check.file_at(root, "HEAD", "file[1].py"), "ok\n")
            with self.assertRaises(ValueError):
                check.file_at(root, "HEAD", "onlydir/")
            with self.assertRaises(ValueError):
                check.file_at(root, "HEAD", "onlydir")

    def test_file_at_uses_literal_pathspec_and_cat_file(self):
        from types import SimpleNamespace
        from unittest import mock

        calls = []

        def fake_git(root, *args):
            calls.append(args)
            if args[0] == "rev-parse":
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
            if args[0] == "ls-tree":
                return SimpleNamespace(
                    returncode=0,
                    stdout=b"100644 blob abcdef0123456789\tfile[1].py\x00",
                    stderr=b"",
                )
            if args[0] == "cat-file":
                return SimpleNamespace(returncode=0, stdout=b"hello\n", stderr=b"")
            raise AssertionError(f"unexpected git call: {args}")

        with mock.patch.object(check, "_git", fake_git):
            self.assertEqual(check.file_at(Path("."), "HEAD", "file[1].py"), "hello\n")
        ls_tree = next(c for c in calls if c[0] == "ls-tree")
        self.assertIn(":(literal)file[1].py", ls_tree)
        self.assertTrue(any(c[0] == "cat-file" and c[1] == "blob" for c in calls))


if __name__ == "__main__":
    unittest.main()
