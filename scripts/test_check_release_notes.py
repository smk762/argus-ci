"""check_release_notes.py, and that every directory consumers run is in its list and in CODEOWNERS."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_release_notes import CONSUMER_DIRS, base_problem, changelog_problem, needs_notes  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class Changelog(unittest.TestCase):
    def test_a_consumer_change_needs_a_line_or_a_reason(self):
        code = ["suite-rules/check.py"]
        self.assertIn("suite-rules/check.py", changelog_problem(code, ""))
        self.assertIsNone(changelog_problem([*code, "CHANGELOG.md"], ""))
        self.assertIsNone(changelog_problem(code, "Tidy.\n\nno-changelog: a comment only\n"))
        for body in ("no-changelog:", "no-changelog:  \nnext line", "we need no-changelog: here"):
            self.assertIsNotNone(changelog_problem(code, body), body)

    def test_tests_fixtures_and_docs_need_none(self):
        self.assertIsNone(changelog_problem(["adr/test_check.py", "suite-rules/fixtures/x/positive.py", "README.md",
                                             "docs/adr/0001-x.md", "tests/properties/test_x.py"], ""))
        self.assertIsNotNone(changelog_problem([".github/workflows/python-ci.yml"], ""))


class Base(unittest.TestCase):
    def test_base_is_the_newest_release_of_its_major(self):
        tags = ["v1", "v1.5.1", "v1.10.0", "v1.9.2", "v2.0.0", "v1.11.0-rc1"]
        self.assertIsNone(base_problem("v1.10.0", tags))  # by number, not by text
        self.assertIsNone(base_problem("1.10.0", tags))  # unprefixed BASE matches v1.10.0
        self.assertIn("v1.10.0", base_problem("v1.9.2", tags))
        self.assertIn("v1.10.0", base_problem("1.9.2", tags))
        self.assertIsNone(base_problem("v2.0.0", tags))
        self.assertIn("can't be checked", base_problem("v1.5.1", []))


class ConsumerDirs(unittest.TestCase):
    def test_every_directory_a_workflow_reads_is_owned_and_listed(self):
        text = "".join(p.read_text(encoding="utf-8") for p in (ROOT / ".github/workflows").glob("*.yml"))
        read = set(re.findall(r"\.argus-ci/([\w.-]+)/", text)) | set(re.findall(r"sparse-checkout: ([\w.-]+)/", text))
        self.assertTrue({"adr", "suite-rules", "branch-rules", "import-contracts", "typecheck"} <= read, read)
        owners = (ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8")
        for d in sorted(read | {".github"}):
            with self.subTest(d):
                self.assertRegex(owners, rf"(?m)^/{re.escape(d)}/ @\w")
                self.assertIn(d, CONSUMER_DIRS)


class EmptyPath(unittest.TestCase):
    def test_an_empty_or_dot_path_needs_no_notes(self):
        for path in ("", "."):
            with self.subTest(path):
                self.assertFalse(needs_notes(path))

if __name__ == "__main__":
    unittest.main()
