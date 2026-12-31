"""check_release_notes.py, and that every directory consumers run is in its list and in CODEOWNERS."""
import re
import sys
import unittest
from pathlib import Path

import yaml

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
    @staticmethod
    def _sparse_checkout_dirs(workflow_text: str) -> set[str]:
        doc = yaml.safe_load(workflow_text) or {}
        found: set[str] = set()
        for job in (doc.get("jobs") or {}).values():
            if not isinstance(job, dict):
                continue
            for step in job.get("steps") or ():
                if not isinstance(step, dict):
                    continue
                with_cfg = step.get("with") or {}
                if with_cfg.get("repository") != "smk762/argus-ci" and with_cfg.get("path") != ".argus-ci":
                    continue
                raw = with_cfg.get("sparse-checkout")
                if raw is None:
                    continue
                entries = raw if isinstance(raw, list) else str(raw).splitlines()
                for entry in entries:
                    for token in str(entry).split():
                        head = token.strip().strip("/").split("/", 1)[0]
                        if head:
                            found.add(head)
        return found

    def test_sparse_checkout_dirs_reads_multiline_and_unslashed_entries(self):
        wf = (
            "jobs:\n"
            "  a:\n"
            "    steps:\n"
            "      - uses: actions/checkout@v4\n"
            "        with:\n"
            "          repository: smk762/argus-ci\n"
            "          path: .argus-ci\n"
            "          sparse-checkout: |\n"
            "            adr\n"
            "            suite-rules/\n"
            "            typecheck/sub\n"
            "      - uses: actions/checkout@v4\n"
            "        with:\n"
            "          repository: smk762/argus-ci\n"
            "          sparse-checkout: scripts\n"
            "      - uses: actions/checkout@v4\n"
            "        with:\n"
            "          repository: smk762/argus-cortex\n"
            "          sparse-checkout: SUITE.md\n"
        )
        self.assertEqual(self._sparse_checkout_dirs(wf), {"adr", "suite-rules", "typecheck", "scripts"})

    @staticmethod
    def _workflow_dirs(workflow_text: str) -> set[str]:
        return set(re.findall(r"\.argus-ci/([\w.-]+)(?:/|\b|\s|$)", workflow_text)) | ConsumerDirs._sparse_checkout_dirs(
            workflow_text
        )

    def test_workflow_dirs_matches_references_without_trailing_slash(self):
        wf = (
            "jobs:\n"
            "  a:\n"
            "    steps:\n"
            "      - run: cp -r .argus-ci/typecheck dest\n"
            "      - uses: actions/cache@v4\n"
            "        with:\n"
            "          path: .argus-ci/branch-rules\n"
            "      - run: python3 .argus-ci/scripts/check.py\n"
        )
        self.assertEqual(self._workflow_dirs(wf), {"typecheck", "branch-rules", "scripts"})

    def test_every_directory_a_workflow_reads_is_owned_and_listed(self):
        workflows = [p.read_text(encoding="utf-8") for p in (ROOT / ".github/workflows").glob("*.yml")]
        read: set[str] = set()
        for wf in workflows:
            read |= self._workflow_dirs(wf)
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
