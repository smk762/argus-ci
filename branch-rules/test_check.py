"""branch-rules/check.py. Positive and negative histories are built here, not stored as bundles:
a bundle would hide the shallow-clone steps. Run: python3 -m unittest branch-rules/test_check.py
"""
from __future__ import annotations

import importlib.util
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
_spec = importlib.util.spec_from_file_location("branch_rules_check", HERE / "check.py")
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


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                            encoding="utf-8", env=GIT_ENV)
    return result.stdout


def git_out(*args: str) -> str:
    """A git command that has no repo yet (init, clone)."""
    result = subprocess.run(["git", *args], check=True, capture_output=True, text=True, encoding="utf-8",
                            env=GIT_ENV)
    return result.stdout


def commit(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"{name}: {text}")


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = check.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def init_dev(path: Path) -> None:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "dev")
    commit(path, "a.txt", "1")


class PrBase(unittest.TestCase):
    def test_into_main_only_from_dev(self):
        cases = [
            ("main", "dev", True),             # the release PR
            ("dev", "feat/x", True),           # every other PR targets dev
            ("dev", "main", True),
            ("main", "feat/x", False),
            ("main", "hotfix", False),
            ("main", "other/fork:dev", False),  # a fork's dev is not this repo's dev
        ]
        for base, head, allowed in cases:
            with self.subTest(base=base, head=head):
                self.assertIs(check.check_pr_base(base, head) is None, allowed)
                code, _out, err = run("pr-base", "--base", base, "--head", head)
                self.assertEqual(code, 0 if allowed else 1)
                if not allowed:
                    self.assertIn("Retarget it to 'dev'", err)


class Histories(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        init_dev(self.repo)
        git(self.repo, "branch", "main")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def tree(self, ref: str = "main") -> int:
        return run("main-tree", "--repo", str(self.repo), "--dev", "dev", "--main", ref)[0]

    def ancestry(self, head: str) -> tuple[int, str]:
        code, _out, err = run("no-main-ancestry", "--repo", str(self.repo), "--head", head,
                              "--dev", "dev", "--main", "main")
        return code, err

    def release_merge(self) -> None:
        commit(self.repo, "b.txt", "2")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge release", "dev")
        git(self.repo, "checkout", "-q", "dev")

    def test_dev_ahead_of_main_passes(self):
        git(self.repo, "checkout", "-q", "dev")
        commit(self.repo, "b.txt", "unreleased")
        self.assertEqual(self.tree(), 0)
        self.assertEqual(self.ancestry("dev")[0], 0)

    def test_fast_forward_release_passes(self):
        commit(self.repo, "b.txt", "2")
        git(self.repo, "branch", "-f", "main", "dev")
        self.assertEqual(self.tree(), 0)
        self.assertEqual(self.ancestry("dev")[0], 0)
        # main is an ancestor of dev: a branch cut from it carries no main-only commit.
        git(self.repo, "checkout", "-q", "-b", "from-main", "main")
        commit(self.repo, "f.txt", "feature")
        self.assertEqual(self.ancestry("from-main")[0], 0)

    def test_release_merge_passes_and_stays_passed_after_dev_moves(self):
        self.release_merge()
        self.assertEqual(git(self.repo, "rev-list", "--count", "dev..main").strip(), "1")
        self.assertEqual(self.tree(), 0)
        commit(self.repo, "c.txt", "3")
        self.assertEqual(self.tree(), 0)  # dev ahead of the release merge; main's tree is an older dev
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge second release", "dev")
        self.assertEqual(self.tree(), 0)

    def test_commit_pushed_to_main_fails(self):
        git(self.repo, "checkout", "-q", "main")
        commit(self.repo, "hotfix.txt", "pushed straight to main")
        code, _out, err = run("main-tree", "--repo", str(self.repo), "--dev", "dev", "--main", "main")
        self.assertEqual(code, 1)
        self.assertIn("hotfix.txt", err)

    def test_release_merge_carrying_a_main_only_change_fails(self):
        git(self.repo, "checkout", "-q", "main")
        commit(self.repo, "hotfix.txt", "main only")
        git(self.repo, "checkout", "-q", "dev")
        commit(self.repo, "b.txt", "2")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "release", "dev")
        self.assertEqual(self.tree(), 1)

    def test_feature_merged_into_main_fails(self):
        git(self.repo, "checkout", "-q", "-b", "feat", "dev")
        commit(self.repo, "f.txt", "feature")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge feat into main", "feat")
        self.assertEqual(self.tree(), 1)

    def test_branch_from_dev_carries_no_release_merge(self):
        self.release_merge()
        git(self.repo, "checkout", "-q", "-b", "feat", "dev")
        commit(self.repo, "f.txt", "feature")
        self.assertEqual(self.ancestry("feat")[0], 0)
        self.assertEqual(self.ancestry("dev")[0], 0)

    def test_branch_cut_from_main_carries_the_release_merge(self):
        self.release_merge()
        git(self.repo, "checkout", "-q", "-b", "feat", "main")
        commit(self.repo, "f.txt", "feature")
        code, err = self.ancestry("feat")
        self.assertEqual(code, 1)
        self.assertIn("Merge release", err)
        self.assertIn("Cut the branch from dev", err)

    def test_merging_main_into_a_dev_branch_carries_the_release_merge(self):
        self.release_merge()
        git(self.repo, "checkout", "-q", "-b", "feat", "dev")
        commit(self.repo, "f.txt", "feature")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge main into feature", "main")
        code, err = self.ancestry("feat")
        self.assertEqual(code, 1)
        self.assertIn("Merge release", err)

    def test_only_this_repos_main_into_dev_is_the_back_merge(self):
        self.release_merge()
        # Cut from main and not yet committed to: the same SHA as the back-merge's head.
        git(self.repo, "branch", "feat", "main")
        cases = [
            ("dev", "main", 0),             # the back-merge PR
            ("dev", "other/fork:main", 1),  # a fork's main is not this repo's main
            ("dev", "feat", 1),
            ("release", "main", 1),
            ("", "", 1),                    # a push
        ]
        for base, head, expected in cases:
            with self.subTest(base=base, head=head):
                ref = "feat" if head == "feat" else "main"
                code, _out, _err = run("no-main-ancestry", "--repo", str(self.repo), "--head", ref, "--dev", "dev",
                                       "--main", "main", "--pr-base", base, "--pr-head", head)
                self.assertEqual(code, expected)

    def test_a_cherry_pick_is_not_ancestry(self):
        # The main-only commit is not an ancestor of the branch. main-tree is what fails,
        # because main's tree really does differ. no-main-ancestry stays quiet on purpose.
        git(self.repo, "checkout", "-q", "main")
        commit(self.repo, "hotfix.txt", "main only")
        git(self.repo, "checkout", "-q", "dev")
        commit(self.repo, "b.txt", "2")  # so cherry-pick cannot fast-forward onto the main commit
        git(self.repo, "checkout", "-q", "-b", "feat", "dev")
        git(self.repo, "cherry-pick", "main")
        self.assertEqual(self.ancestry("feat")[0], 0)
        self.assertEqual(self.tree(), 1)

    def test_a_git_error_in_the_ancestry_probe_fails_closed(self):
        # merge-base --is-ancestor exits 128 on an error. Read as "not an ancestor" it would report nothing carried,
        # and a complete history, for a walk that never ran.
        self.release_merge()
        with self.assertRaises(ValueError):
            check._carried(str(self.repo), "no-such-ref", "dev", "main")
        (self.repo / ".git" / "shallow").write_text(git(self.repo, "rev-parse", "dev"), encoding="utf-8")
        with self.assertRaises(ValueError):
            check._history_complete(str(self.repo), "no-such-ref")

    def test_unknown_or_option_like_ref_is_a_usage_error(self):
        self.assertEqual(self.tree("nope"), 2)
        # Passed as a value, not a flag: argparse must not eat it, and the check must reject it.
        code, _out, err = run("main-tree", "--repo", str(self.repo), "--dev=--output=x", "--main", "main")
        self.assertEqual(code, 2)
        self.assertIn("not a revision", err)
        code, _out, err = run("no-main-ancestry", "--repo", str(self.repo), "--head=--all",
                              "--dev", "dev", "--main", "main")
        self.assertEqual(code, 2)


class Shallow(unittest.TestCase):
    """fetch-depth 1 grafts parents. The naive rev-list is wrong; the check must not be."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def full(self) -> Path:
        repo = self.root / "full"
        init_dev(repo)
        return repo

    def clone_depth1(self, source: Path, branch: str) -> Path:
        dest = self.root / f"shallow-{branch}"
        git_out("clone", "--quiet", "--depth", "1", "--branch", branch, f"file://{source}", str(dest))
        return dest

    def test_fast_forward_shallow_clone_does_not_report_the_phantom(self):
        repo = self.full()
        commit(repo, "b.txt", "2")
        commit(repo, "c.txt", "3")
        commit(repo, "d.txt", "4")
        commit(repo, "e.txt", "5")
        git(repo, "branch", "main", "HEAD~3")  # main is an ancestor of dev: no main-only commit
        self.assertEqual(git(repo, "rev-list", "--count", "main", "^dev").strip(), "0")
        shallow = self.clone_depth1(repo, "dev")
        git(shallow, "fetch", "--quiet", "--depth", "1", "origin", "main:refs/remotes/origin/main")
        phantom = git(shallow, "rev-list", "--oneline", "origin/main", "^origin/dev").strip()
        self.assertNotEqual(phantom, "", "the depth-1 clone should list main's tip, which is not main-only")
        self.assertNotEqual(subprocess.run(["git", "-C", str(shallow), "merge-base", "origin/dev", "origin/main"],
                                            capture_output=True).returncode, 0)
        code, out, err = run("no-main-ancestry", "--repo", str(shallow), "--head", "HEAD",
                             "--dev", "origin/dev", "--main", "origin/main")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("carries no commit", out)
        # The same missing link makes main-tree say the branches share no history. It must pass.
        self.assertEqual(run("main-tree", "--repo", str(shallow), "--dev", "origin/dev",
                             "--main", "origin/main")[0], 0)

    def test_git_passes_timeout(self):
        from unittest import mock

        with mock.patch.object(check.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run_mock:
            check._git(".", "status")
        timeout = run_mock.call_args.kwargs.get("timeout")
        self.assertIsInstance(timeout, (int, float))
        self.assertGreater(timeout, 0)

    def test_shallow_clone_still_catches_a_branch_cut_from_main(self):
        repo = self.full()
        commit(repo, "b.txt", "2")
        git(repo, "branch", "main")
        commit(repo, "c.txt", "3")
        git(repo, "checkout", "-q", "main")
        git(repo, "merge", "-q", "--no-ff", "-m", "Merge release", "dev")
        git(repo, "checkout", "-q", "dev")
        commit(repo, "d.txt", "4")
        git(repo, "checkout", "-q", "-b", "feat-main", "main")
        commit(repo, "g.txt", "from main")
        full_code, _out, full_err = run("no-main-ancestry", "--repo", str(repo), "--head", "feat-main",
                                        "--dev", "dev", "--main", "main")
        self.assertEqual(full_code, 1)
        shallow = self.clone_depth1(repo, "feat-main")
        git(shallow, "fetch", "--quiet", "--depth", "1", "origin", "dev:refs/remotes/origin/dev")
        git(shallow, "fetch", "--quiet", "--depth", "1", "origin", "main:refs/remotes/origin/main")
        # Parents are grafted, so the release merge is not an ancestor of HEAD here. A check that
        # trusted this graph would pass the branch.
        self.assertNotEqual(subprocess.run(
            ["git", "-C", str(shallow), "merge-base", "--is-ancestor", "origin/main", "HEAD"],
            capture_output=True).returncode, 0)
        code, _out, err = run("no-main-ancestry", "--repo", str(shallow), "--head", "HEAD",
                              "--dev", "origin/dev", "--main", "origin/main")
        self.assertEqual(code, 1)
        self.assertIn("Merge release", err)
        self.assertIn("Merge release", full_err)

    def test_shallow_clone_without_a_remote_is_not_reported_as_a_failure(self):
        repo = self.full()
        commit(repo, "b.txt", "2")
        git(repo, "branch", "main", "HEAD~1")
        shallow = self.clone_depth1(repo, "dev")
        git(shallow, "remote", "remove", "origin")
        code, _out, err = run("no-main-ancestry", "--repo", str(shallow), "--head", "HEAD",
                              "--dev", "dev", "--main", "main")
        self.assertEqual(code, 2)
        self.assertIn("phantom", err)
        self.assertNotIn("carries", err)


class ThisRepo(unittest.TestCase):
    """The real argus-ci history: main is release merges ahead of dev, with the same tree."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.bare = Path(self.tmp.name) / "bare.git"
        git_out("init", "--bare", "-q", str(self.bare))
        git(REPO, "push", "--quiet", str(self.bare),
            "refs/remotes/origin/dev:refs/heads/dev", "refs/remotes/origin/main:refs/heads/main")
        git(self.bare, "symbolic-ref", "HEAD", "refs/heads/dev")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_dev_passes_and_a_branch_cut_from_main_fails(self):
        work = Path(self.tmp.name) / "work"
        git_out("clone", "--quiet", str(self.bare), str(work))
        # clone leaves HEAD on the remote's default. Put the branch names where the check expects them.
        git(work, "checkout", "-q", "-B", "dev", "origin/dev")
        git(work, "branch", "-f", "main", "origin/main")
        self.assertEqual(run("main-tree", "--repo", str(work), "--dev", "dev", "--main", "main")[0], 0)
        self.assertEqual(run("no-main-ancestry", "--repo", str(work), "--head", "dev",
                             "--dev", "dev", "--main", "main")[0], 0)
        git(work, "checkout", "-q", "-b", "from-dev", "dev")
        commit(work, "from-dev.txt", "cut from dev")
        self.assertEqual(run("no-main-ancestry", "--repo", str(work), "--head", "from-dev",
                             "--dev", "dev", "--main", "main")[0], 0)
        git(work, "checkout", "-q", "-b", "from-main", "main")
        commit(work, "from-main.txt", "cut from main")
        code, _out, err = run("no-main-ancestry", "--repo", str(work), "--head", "from-main",
                              "--dev", "dev", "--main", "main")
        self.assertEqual(code, 1)
        self.assertIn("Merge pull request", err)

    def test_shallow_clone_of_dev_matches_the_full_history(self):
        shallow = Path(self.tmp.name) / "shallow"
        git_out("clone", "--quiet", "--depth", "1", "--branch", "dev", f"file://{self.bare}", str(shallow))
        git(shallow, "fetch", "--quiet", "--depth", "1", "origin", "main:refs/remotes/origin/main")
        self.assertNotEqual(subprocess.run(
            ["git", "-C", str(shallow), "merge-base", "origin/dev", "origin/main"], capture_output=True).returncode, 0)
        code, _out, err = run("no-main-ancestry", "--repo", str(shallow), "--head", "HEAD",
                              "--dev", "origin/dev", "--main", "origin/main")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(run("main-tree", "--repo", str(shallow), "--dev", "origin/dev",
                             "--main", "origin/main")[0], 0)
        # And the same shallow fetch still fails a branch that really was cut from main.
        cut = Path(self.tmp.name) / "cut"
        git_out("clone", "--quiet", "--depth", "1", "--branch", "main", f"file://{self.bare}", str(cut))
        code, _out, err = run("no-main-ancestry", "--repo", str(cut), "--head", "HEAD",
                              "--dev", "origin/dev", "--main", "origin/main")
        self.assertEqual(code, 1)
        self.assertIn("Merge pull request", err)


if __name__ == "__main__":
    unittest.main()
