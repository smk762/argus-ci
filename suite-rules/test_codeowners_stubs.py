"""agent-instruction-owners: pattern matching, comments, and which file the hit lands on."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import codeowners_stubs  # noqa: E402


MDC = ".cursor/rules/agent-coding-packs.mdc"


def _repo(files: dict[str, str]) -> list[tuple[str, int, str]]:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return codeowners_stubs.scan(root, [], (), "agent-instruction-owners")


class Patterns(unittest.TestCase):
    def test_root_slash_does_not_match_a_nested_file(self):
        owned = codeowners_stubs.parse_codeowners("/AGENTS.md @smk762\n")
        self.assertTrue(owned[0].matches("AGENTS.md"))
        self.assertFalse(owned[0].matches("docs/AGENTS.md"))
        anywhere = codeowners_stubs.parse_codeowners("AGENTS.md @smk762\n")
        self.assertTrue(anywhere[0].matches("docs/AGENTS.md"))

    def test_star_and_directory_patterns_cover_the_stubs(self):
        star = codeowners_stubs.parse_codeowners("* @smk762\n")[0]
        self.assertTrue(star.matches("AGENTS.md"))
        self.assertTrue(star.matches(MDC))
        md = codeowners_stubs.parse_codeowners("*.md @smk762\n")[0]
        self.assertTrue(md.matches("AGENTS.md"))
        self.assertFalse(md.matches(MDC))
        directory = codeowners_stubs.parse_codeowners("/.cursor/rules/ @smk762\n")[0]
        one_level = codeowners_stubs.parse_codeowners("/.cursor/rules/* @smk762\n")[0]
        self.assertTrue(directory.matches(MDC))
        self.assertTrue(one_level.matches(MDC))
        self.assertFalse(one_level.matches(".cursor/rules/extra/other.mdc"))
        glob_dir = codeowners_stubs.parse_codeowners("docs/**/ @smk762\n")[0]
        self.assertTrue(glob_dir.matches("docs/readme.md"))
        self.assertTrue(glob_dir.matches("docs/a/b.py"))
        self.assertFalse(glob_dir.matches("docs-other/readme.md"))

    def test_a_character_class_is_a_range_a_negation_or_plain_characters(self):
        for pattern, yes, no in (
            ("/src/v[0-9]/", ("src/v0/a", "src/v5/a"), ("src/v-/a", "src/va/a")),
            ("/[a-c]x", ("bx",), ("dx", "-x")),
            ("/[^a]x", ("bx", "^x"), ("ax",)),
            ("/[!a]x", ("bx", "!x"), ("ax",)),
            ("/[!-a]x", ("bx",), ("ax", "-x")),
            ("/a[!b]c", ("axc",), ("abc", "a/c")),
            ("/[*?]x", ("*x", "?x"), ("ax",)),
            ("/[]a]x", ("]x", "ax"), ("bx",)),
            (r"/[a\-c]x", ("ax", "-x", "cx"), ("bx",)),
        ):
            regex = codeowners_stubs.pattern_regex(pattern)
            for path in yes:
                self.assertIsNotNone(regex.search(path), (pattern, path))
            for path in no:
                self.assertIsNone(regex.search(path), (pattern, path))

    def test_a_class_that_cannot_be_read_is_a_value_error(self):
        for pattern in ("/[z-a]x", "/[]", "/[!]", "/[ab"):
            with self.subTest(pattern), self.assertRaises(ValueError):
                codeowners_stubs.pattern_regex(pattern)

    def test_a_comment_and_a_bare_word_are_not_owners(self):
        self.assertEqual(codeowners_stubs.parse_codeowners("# /AGENTS.md @smk762\n").__len__(), 0)
        rule = codeowners_stubs.parse_codeowners("/AGENTS.md # @smk762\n")[0]
        self.assertEqual(rule.owners, ())
        rule = codeowners_stubs.parse_codeowners("/AGENTS.md somebody\n")[0]
        self.assertEqual(rule.owners, ())
        rule = codeowners_stubs.parse_codeowners("/AGENTS.md @smk762 # the stub\n")[0]
        self.assertEqual(rule.owners, ("@smk762",))

    def test_a_section_default_fills_a_pattern_that_names_nobody(self):
        rules = codeowners_stubs.parse_codeowners("[Stubs] @smk762\n/AGENTS.md\n*.py @other\n")
        self.assertEqual(rules[0].owners, ("@smk762",))
        self.assertEqual(rules[1].owners, ("@other",))
        empty = codeowners_stubs.parse_codeowners("[Docs]\n/AGENTS.md\n")
        self.assertEqual(empty[0].owners, ())

    def test_last_pattern_wins(self):
        hits = _repo({
            "AGENTS.md": "stub\n",
            ".github/CODEOWNERS": "* @smk762\n/AGENTS.md\n",
        })
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], ".github/CODEOWNERS")
        hits = _repo({
            "AGENTS.md": "stub\n",
            MDC: "rule\n",
            ".github/CODEOWNERS": "/AGENTS.md\n* @smk762\n",
        })
        self.assertEqual(hits, [])


class Scan(unittest.TestCase):
    def test_a_repo_without_stubs_passes(self):
        self.assertEqual(_repo({"README.md": "hi\n"}), [])

    def test_the_cortex_lines_cover_both_files(self):
        hits = _repo({
            "AGENTS.md": "stub\n",
            MDC: "rule\n",
            ".github/CODEOWNERS": "/AGENTS.md @smk762\n/.cursor/rules/agent-coding-packs.mdc @smk762\n",
        })
        self.assertEqual(hits, [])

    def test_only_the_file_that_exists_is_required(self):
        self.assertEqual(_repo({
            "AGENTS.md": "stub\n",
            ".github/CODEOWNERS": "/AGENTS.md @smk762\n",
        }), [])
        hits = _repo({"AGENTS.md": "stub\n", MDC: "rule\n", ".github/CODEOWNERS": "/AGENTS.md @smk762\n"})
        self.assertEqual([hit[0] for hit in hits], [MDC])

    def test_an_ownerless_pattern_two_stubs_share_is_reported_once(self):
        hits = _repo({"AGENTS.md": "stub\n", MDC: "rule\n", ".github/CODEOWNERS": "# owners\n*\n"})
        self.assertEqual([(rel, line) for rel, line, _detail in hits], [(".github/CODEOWNERS", 2)])
        hits = _repo({"AGENTS.md": "stub\n", MDC: "rule\n", ".github/CODEOWNERS": "/AGENTS.md\n/.cursor/\n"})
        self.assertEqual([(rel, line) for rel, line, _detail in hits],
                         [(".github/CODEOWNERS", 1), (".github/CODEOWNERS", 2)])

    def test_a_team_and_an_email_count(self):
        self.assertEqual(_repo({
            "AGENTS.md": "stub\n",
            MDC: "rule\n",
            ".github/CODEOWNERS": "/AGENTS.md @smk762/maintainers\n/.cursor/rules/agent-coding-packs.mdc dev@example.com\n",
        }), [])

    def test_silence_on_the_stub_or_on_the_pattern(self):
        self.assertEqual(_repo({
            "AGENTS.md": "# nosemgrep: agent-instruction-owners  local checkout\n",
        }), [])
        self.assertEqual(_repo({
            "AGENTS.md": "stub\n",
            ".github/CODEOWNERS": "/AGENTS.md  # noqa: agent-instruction-owners  generated\n",
        }), [])

    def test_a_nested_agents_file_is_not_the_stub(self):
        self.assertEqual(_repo({"docs/AGENTS.md": "not the root stub\n"}), [])

    def test_scan_does_not_read_stub_symlink_escaping_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            outside = parent / "outside.md"
            outside.write_text("# nosemgrep: agent-instruction-owners bypass\n", encoding="utf-8")
            root = parent / "repo"
            root.mkdir()
            (root / "AGENTS.md").symlink_to(outside)
            hits = codeowners_stubs.scan(root, [], (), "agent-instruction-owners")
            self.assertEqual(len(hits), 1, hits)
            self.assertEqual(hits[0][0], "AGENTS.md")

    def test_strip_inline_comment_preserves_trailing_escaped_space(self):
        self.assertEqual(codeowners_stubs._strip_inline_comment(r"docs/special\ "), r"docs/special\ ")
        self.assertEqual(codeowners_stubs._strip_inline_comment(r"docs/special\   # comment"), r"docs/special\ ")
        self.assertEqual(codeowners_stubs._strip_inline_comment(r"docs/special\\   "), r"docs/special\\")
        self.assertEqual(codeowners_stubs._tokens(r"docs/special\  @team"), ["docs/special ", "@team"])

    def test_strip_inline_comment_preserves_hash_after_escaped_space(self):
        self.assertEqual(codeowners_stubs._strip_inline_comment(r"docs/a\ #b @owner"), r"docs/a\ #b @owner")
        self.assertEqual(codeowners_stubs._tokens(r"docs/a\ #b @owner"), ["docs/a #b", "@owner"])

    def test_scan_does_not_read_codeowners_symlink_escaping_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            outside = parent / "outside-codeowners"
            outside.write_text("* @smk762\n", encoding="utf-8")
            root = parent / "repo"
            (root / ".github").mkdir(parents=True)
            (root / "AGENTS.md").write_text("stub\n", encoding="utf-8")
            (root / ".github/CODEOWNERS").symlink_to(outside)
            hits = codeowners_stubs.scan(root, [], (), "agent-instruction-owners")
            self.assertEqual(len(hits), 1, hits)
            self.assertIn("cannot read .github/CODEOWNERS", hits[0][2])

    def test_path_filtered_codeowners_edit_reports_missing_pattern_and_syntax_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github").mkdir(parents=True)
            (root / "AGENTS.md").write_text("stub\n", encoding="utf-8")
            # Dropping the pattern that covered AGENTS.md when only CODEOWNERS is in paths:
            (root / ".github/CODEOWNERS").write_text("/OTHER.md @smk762\n", encoding="utf-8")
            hits = codeowners_stubs.scan(root, [".github/CODEOWNERS"], (), "agent-instruction-owners")
            self.assertEqual(len(hits), 1, hits)
            self.assertEqual(hits[0][0], ".github/CODEOWNERS")
            self.assertIn("no pattern", hits[0][2])
            # Introducing a syntax error in CODEOWNERS when only CODEOWNERS is in paths:
            (root / ".github/CODEOWNERS").write_text("/[z-a] @smk762\n", encoding="utf-8")
            hits = codeowners_stubs.scan(root, [".github/CODEOWNERS"], (), "agent-instruction-owners")
            self.assertEqual(len(hits), 1, hits)
            self.assertEqual(hits[0][0], ".github/CODEOWNERS")
            self.assertIn("cannot read", hits[0][2])


if __name__ == "__main__":
    unittest.main()
