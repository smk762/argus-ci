"""check_dependabot.py: every updates entry has a cooldown block (argus-mint#112 and the same edit elsewhere)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_dependabot import main, problems  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "dependabot-cooldown"

# argus-ci's own file shape: one entry, and the nested `directories` list must not count as more entries.
ARGUS_CI = """\
version: 2
updates:
  - package-ecosystem: github-actions
    directories:
      - /
      - /.github/actions/*
    schedule:
      interval: monthly
    groups:
      actions:
        patterns: ["*"]
"""

ARGUS_CI_COOLED = ARGUS_CI + "    cooldown:\n      default-days: 7\n"


class Cooldown(unittest.TestCase):
    def test_mint_112_before_fails_and_after_passes(self):
        before = FIXTURES / "argus-mint-112-before.yml"
        after = FIXTURES / "argus-mint-112-after.yml"
        missed = problems(before.read_text(encoding="utf-8"), before.name)
        self.assertEqual(len(missed), 1)
        self.assertIn("github-actions", missed[0])
        self.assertEqual(problems(after.read_text(encoding="utf-8"), after.name), [])

    def test_each_entry_is_checked_on_its_own(self):
        text = """\
version: 2
updates:
  - package-ecosystem: pip
    directory: /
    schedule:
      interval: weekly
    cooldown:
      default-days: 7
  - package-ecosystem: github-actions
    directory: /
    schedule:
      interval: monthly
"""
        missed = problems(text)
        self.assertEqual(len(missed), 1)
        self.assertIn("github-actions", missed[0])

    def test_a_nested_list_is_one_entry(self):
        self.assertEqual(len(problems(ARGUS_CI)), 1)
        self.assertEqual(problems(ARGUS_CI_COOLED), [])

    def test_a_comment_a_scalar_or_a_key_under_schedule_does_not_count(self):
        commented = "updates:\n  - package-ecosystem: npm\n    directory: /\n    # cooldown:\n    #   default-days: 7\n"
        scalar = "updates:\n  - package-ecosystem: npm\n    cooldown: 7\n"
        nested = "updates:\n  - package-ecosystem: npm\n    schedule:\n      interval: daily\n      cooldown:\n        default-days: 7\n"
        self.assertTrue(problems(commented))
        self.assertTrue(problems(scalar))
        self.assertTrue(problems(nested))

    def test_a_flow_mapping_counts_and_no_updates_passes(self):
        self.assertEqual(problems("updates:\n  - package-ecosystem: pip\n    cooldown: {default-days: 7}\n"), [])
        self.assertEqual(problems("version: 2\n"), [])
        self.assertEqual(problems("updates: []\n"), [])

    def test_cli_on_the_mint_fixtures(self):
        before = FIXTURES / "argus-mint-112-before.yml"
        after = FIXTURES / "argus-mint-112-after.yml"
        self.assertEqual(main(["check", str(before)]), 1)
        self.assertEqual(main(["check", str(after)]), 0)

    def test_a_missing_file_passes(self):
        self.assertEqual(main(["check", "/tmp/no-such-dependabot-root"]), 0)


if __name__ == "__main__":
    unittest.main()
