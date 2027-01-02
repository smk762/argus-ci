"""The secret scan against real git repos and the real gitleaks: which commits it reads, and what it lets through.

Set GITLEAKS to a local binary to skip the download. Keys are built at run time, so this file holds none."""
import contextlib
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402

KEY = "gh" + "p_" + hashlib.sha256(b"decoy").hexdigest()[:36]
HEX = hashlib.sha256(b"no file holds this").hexdigest()
VARS = ("BASE_REF", "EVENT_BEFORE", "REF_NAME", "DEFAULT_BRANCH")
_tools = tempfile.TemporaryDirectory()


def setUpModule():
    if not os.environ.get("GITLEAKS"):
        os.environ["GITLEAKS"] = str(check.install(Path(_tools.name)))


def tearDownModule():
    _tools.cleanup()


class Repo(unittest.TestCase):
    """A clone whose origin has `dev` (the default branch) and `main`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "dev")
        self.commit({"README.md": "hello\n"})
        self.publish("main")
        self.publish("dev")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.com",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def publish(self, branch):
        self.git("update-ref", f"refs/remotes/origin/{branch}", "HEAD")

    def check(self, **env):
        clean = {k: v for k, v in os.environ.items() if k not in VARS}
        out = io.StringIO()
        with mock.patch.dict(os.environ, {**clean, "DEFAULT_BRANCH": "dev", **env}, clear=True), \
                contextlib.redirect_stdout(out):
            code = check.main(["--root", str(self.root)])
        return code, out.getvalue()


class WhichCommits(Repo):
    def test_a_secret_in_a_pull_request_fails_and_its_value_is_not_printed(self):
        self.commit({"a.py": f'token = "{KEY}"\n'})
        code, out = self.check(BASE_REF="dev")
        self.assertEqual(code, 1, out)
        self.assertIn("a.py", out)
        self.assertNotIn(KEY, out)
        self.assertNotIn(KEY[4:], out)

    def test_a_secret_removed_by_a_later_commit_still_fails(self):
        self.commit({"a.py": f'token = "{KEY}"\n'})
        self.commit({"a.py": "token = None\n"})
        self.assertEqual(self.check(BASE_REF="dev")[0], 1)

    def test_what_the_base_already_holds_does_not_block(self):
        self.commit({"a.py": f'token = "{KEY}"\n'})
        self.publish("dev")
        self.commit({"b.py": "x = 1\n"})
        self.assertEqual(self.check(BASE_REF="dev")[0], 0)

    def test_a_release_pull_request_does_not_scan_dev_again(self):
        self.commit({"a.py": f'token = "{KEY}"\n'})
        self.publish("dev")
        code, out = self.check(BASE_REF="main")
        self.assertEqual(code, 0)
        self.assertIn("No new commits", out)

    def test_a_push_to_dev_scans_what_it_added(self):
        before = self.git("rev-parse", "HEAD")
        self.commit({"a.py": f'token = "{KEY}"\n'})
        self.publish("dev")
        self.assertEqual(self.check(EVENT_BEFORE=before, REF_NAME="dev")[0], 1)

    def test_a_push_to_dev_with_no_usable_start_scans_its_newest_commit(self):
        self.commit({"a.py": f'token = "{KEY}"\n'})
        self.publish("dev")
        self.assertEqual(self.check(EVENT_BEFORE="0" * 40, REF_NAME="dev")[0], 1)

    def test_a_base_that_does_not_resolve_fails(self):
        code, out = self.check(BASE_REF="gone")
        self.assertEqual(code, 2)
        self.assertIn("did not run", out)


class WhatPasses(Repo):
    def test_the_checksum_of_a_committed_file_passes(self):
        digest = hashlib.sha256(b"body\n").hexdigest()
        self.commit({"v/dh-tokens.css": "body\n", "v/manifest.json": f'{{\n  "dh-tokens.css": "{digest}"\n}}\n'})
        code, out = self.check(BASE_REF="dev")
        self.assertEqual(code, 0, out)
        self.assertIn("1 file checksum(s) left out", out)  # gitleaks did report it

    def test_a_hex_value_no_file_hashes_to_fails(self):
        self.commit({"v/dh-tokens.css": "body\n", "v/manifest.json": f'{{\n  "dh-tokens.css": "{HEX}"\n}}\n'})
        self.assertEqual(self.check(BASE_REF="dev")[0], 1)

    def test_an_allow_comment_passes(self):
        self.commit({"a.py": f'token = "{KEY}"  # gitleaks:allow a made-up key\n'})
        self.assertEqual(self.check(BASE_REF="dev")[0], 0)

    def test_an_ignored_fingerprint_passes(self):
        sha = self.commit({"a.json": f'{{"token": "{KEY}"}}\n'})
        _, out = self.check(BASE_REF="dev")
        fingerprint = f"{sha}:a.json:github-pat:1"
        self.assertIn(fingerprint, out.replace("%3A", ":"))
        self.commit({".gitleaksignore": fingerprint + "\n"})
        self.assertEqual(self.check(BASE_REF="dev")[0], 0)

    def test_the_repos_own_config_cannot_switch_the_check_off(self):
        self.commit({".gitleaks.toml": "[allowlist]\npaths = ['.*']\n", "a.py": f'token = "{KEY}"\n'})
        self.assertEqual(self.check(BASE_REF="dev")[0], 1)


class Failures(Repo):
    def test_a_scanner_that_crashes_or_leaves_no_report_fails(self):
        self.commit({"b.py": "x = 1\n"})
        for body in ("exit 1", "exit 0"):
            with self.subTest(body), tempfile.TemporaryDirectory() as tmp:
                fake = Path(tmp) / "gitleaks"
                fake.write_text(f"#!/bin/sh\n{body}\n")
                fake.chmod(0o755)
                self.assertEqual(self.check(BASE_REF="dev", GITLEAKS=str(fake))[0], 2)

    def test_a_download_with_another_hash_is_refused(self):
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"not gitleaks")), \
                tempfile.TemporaryDirectory() as tmp, self.assertRaises(check.ScanError):
            check.install(Path(tmp))

    def test_a_file_name_cannot_start_a_workflow_command(self):
        line = check.report({"File": "a\n::stop-commands::x", "StartLine": 1, "RuleID": "r", "Commit": "c"})
        self.assertNotIn("\n", line)


if __name__ == "__main__":
    unittest.main()
