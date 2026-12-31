"""check_dependabot.py: every updates entry has a cooldown block (argus-mint#112 and the same edit elsewhere)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_dependabot import _code, main, problems  # noqa: E402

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

    def test_a_flow_updates_list_is_reported_not_passed(self):
        entry = "{package-ecosystem: pip, directory: /, schedule: {interval: weekly}}"
        for text in (
            f"version: 2\nupdates: [{entry}]\n",
            f"version: 2\nupdates: [\n  {entry},\n  {entry}\n]\n",
            f"version: 2\n'updates': [ # both\n{entry}]\n",
        ):
            found = problems(text)
            self.assertEqual(len(found), 1, text)
            self.assertIn(":2: `updates:` is a flow list", found[0])
        for text in ("version: 2\nupdates: []\n", "version: 2\nupdates: [\n]\n", "version: 2\nupdates:\n",
                     "x: 'updates: [a]'\n"):
            self.assertEqual(problems(text), [], text)

    def test_cli_on_the_mint_fixtures(self):
        before = FIXTURES / "argus-mint-112-before.yml"
        after = FIXTURES / "argus-mint-112-after.yml"
        self.assertEqual(main(["check", str(before)]), 1)
        self.assertEqual(main(["check", str(after)]), 0)

    def test_a_repo_without_a_config_passes_and_a_missing_path_fails(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(main(["check", root]), 0)
            self.assertEqual(main(["check", str(Path(root) / "no-such-dir")]), 2)  # a typo must not pass

    def test_a_dependabot_yaml_is_checked_too(self):
        with tempfile.TemporaryDirectory() as root:
            github = Path(root) / ".github"
            github.mkdir()
            (github / "dependabot.yaml").write_text("updates:\n  - package-ecosystem: pip\n", encoding="utf-8")
            self.assertEqual(main(["check", root]), 1)
            (github / "dependabot.yaml").write_text(ARGUS_CI_COOLED, encoding="utf-8")
            self.assertEqual(main(["check", root]), 0)
            (github / "dependabot.yml").write_text(ARGUS_CI_COOLED, encoding="utf-8")
            self.assertEqual(main(["check", root]), 1)  # both: which one Dependabot reads is ambiguous

    def test_an_empty_cooldown_followed_by_a_sibling_is_null(self):
        text = "updates:\n  - package-ecosystem: pip\n    cooldown:\n    schedule:\n      interval: weekly\n"
        self.assertTrue(problems(text))
        trailing = "updates:\n  - package-ecosystem: pip\n    cooldown:\n    # later\n"
        self.assertTrue(problems(trailing))
        cooled = "updates:\n  - package-ecosystem: pip\n    cooldown:\n      # a week\n      default-days: 7\n"
        self.assertEqual(problems(cooled), [])

    def test_a_compact_list_at_the_key_indent(self):
        text = "version: 2\nupdates:\n- package-ecosystem: pip\n  cooldown:\n    default-days: 7\n- package-ecosystem: npm\n  directory: /\nregistries: {}\n"
        missed = problems(text)
        self.assertEqual(len(missed), 1, missed)
        self.assertIn("npm", missed[0])

    def test_a_bare_dash_item(self):
        text = "updates:\n  -\n    package-ecosystem: pip\n    cooldown:\n      default-days: 7\n  -\n    package-ecosystem: npm\n"
        missed = problems(text)
        self.assertEqual(len(missed), 1, missed)
        self.assertIn("npm", missed[0])
        self.assertEqual(problems("updates:\n  - cooldown:\n      default-days: 7\n    package-ecosystem: pip\n"), [])

    def test_comments_after_apostrophes_and_escaped_quotes(self):
        self.assertEqual(_code("prefix: don't bump # note"), "prefix: don't bump")
        self.assertEqual(_code('prefix: "a\\"b # c" # note'), 'prefix: "a\\"b # c"')
        self.assertEqual(_code("prefix: 'it''s # x' # note"), "prefix: 'it''s # x'")
        self.assertEqual(_code("- 'a # b' # note"), "- 'a # b'")
        # A commented-out cooldown after an apostrophe in a plain value is still a comment.
        text = "updates:\n  - package-ecosystem: pip # don't\n    commit-message: {prefix: don't}  # cooldown:\n"
        self.assertTrue(problems(text))

    def test_a_tab_after_the_indicator_separates_like_a_space(self):
        self.assertEqual(_code("prefix:\t'a # b' # note"), "prefix:\t'a # b'")
        self.assertEqual(_code("-\t'a # b' # note"), "-\t'a # b'")

    def test_flow_indicators_open_a_quote_only_inside_a_flow_collection(self):
        # In block context `chore,'deps` and `fix[x]'s` are plain scalars: the quote is text, the `#` a comment.
        self.assertEqual(_code("prefix: chore,'deps # note"), "prefix: chore,'deps")
        self.assertEqual(_code("prefix: fix[x]'s # note"), "prefix: fix[x]'s")
        self.assertEqual(_code("prefix: a{'b # note"), "prefix: a{'b")
        # Inside a flow collection they still do.
        self.assertEqual(_code("patterns: ['a # b','c # d'] # note"), "patterns: ['a # b','c # d']")
        self.assertEqual(_code("x: {a: 'b # c', d: [e,'f # g']} # note"), "x: {a: 'b # c', d: [e,'f # g']}")
        # A flow collection can go on over several lines.
        from check_dependabot import _scan

        code, depth = _scan("patterns: ['a',", 0)
        self.assertEqual(depth, 1)
        self.assertEqual(_scan("  'b # c',\t'd # e'] # note", depth), ("  'b # c',\t'd # e']", 0))

    def test_a_flow_collection_dedented_below_updates_does_not_end_the_section(self):
        text = (
            "updates:\n"
            "  - package-ecosystem: pip\n"
            "    groups: {a: {patterns: [\n"
            '"x",\n'
            '"y"\n'
            "]}}\n"
            "    cooldown: {default-days: 7}\n"
            "  - package-ecosystem: npm\n"
            "    directory: /\n"
        )
        found = problems(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("npm", found[0])

    def test_multiline_quoted_scalars_do_not_break_updates_parsing(self):
        text = (
            "updates:\n"
            '  - package-ecosystem: pip\n'
            '    commit-message:\n'
            '      prefix: "chore\n'
            'note # not a comment"\n'
            '    cooldown:\n'
            '      default-days: 7\n'
            '  - package-ecosystem: npm\n'
            '    schedule:\n'
            '      interval: weekly\n'
        )
        found = problems(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("npm", found[0])

    def test_nested_updates_key_does_not_shadow_top_level_updates(self):
        text = (
            "version: 2\n"
            "registries:\n"
            "  my-reg:\n"
            "    updates: ignored\n"
            "updates:\n"
            "  - package-ecosystem: pip\n"
            "    directory: /\n"
            "    schedule:\n"
            "      interval: weekly\n"
        )
        found = problems(text)
        self.assertEqual(len(found), 1, found)
        self.assertIn("pip", found[0])

    def test_empty_flow_cooldown_mapping_is_rejected(self):
        empty = (
            "version: 2\n"
            "updates:\n"
            "  - package-ecosystem: pip\n"
            "    directory: /\n"
            "    cooldown: {}\n"
        )
        found = problems(empty)
        self.assertEqual(len(found), 1, found)
        self.assertIn("pip", found[0])

        configured = (
            "version: 2\n"
            "updates:\n"
            "  - package-ecosystem: pip\n"
            "    directory: /\n"
            "    cooldown: {default-days: 7}\n"
        )
        self.assertEqual(problems(configured), [])


    def test_mid_scalar_dash_does_not_open_quote(self):
        from check_dependabot import _opens_scalar
        line = "prefix: fix - 'deps"
        self.assertFalse(_opens_scalar(line, line.index("'")))
        self.assertTrue(_opens_scalar("- 'deps", 2))
        self.assertTrue(_opens_scalar("  - 'deps", 4))
        self.assertTrue(_opens_scalar("- - 'deps", 4))

    def test_unspaced_flow_mapping_colon_opens_scalar(self):
        from check_dependabot import _opens_scalar
        self.assertTrue(_opens_scalar('{"a":"b"}', 5, in_flow=True))
        self.assertTrue(_opens_scalar('{"a":["b"]}', 5, in_flow=True))
        self.assertTrue(_opens_scalar('{:"v"}', 2, in_flow=True))
        self.assertFalse(_opens_scalar('a:"b"', 2, in_flow=False))

    def test_compact_block_sequence_dash_after_colon_or_doc_opens_scalar(self):
        from check_dependabot import _opens_scalar
        for line in ('key: - "item"', '- key: - "item"', '--- - "item"', 'key: - - "item"'):
            with self.subTest(line=line):
                self.assertTrue(_opens_scalar(line, line.index('"')))
        for line in ('use well - "known"', 'key:- "item"'):
            with self.subTest(line=line):
                self.assertFalse(_opens_scalar(line, line.index('"')))


if __name__ == "__main__":
    unittest.main()
