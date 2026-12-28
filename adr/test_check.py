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

    def test_a_scalar_with_brackets_at_both_ends_is_not_a_list(self):
        self.assertEqual(check._value("[WIP] Rework [v2]"), "[WIP] Rework [v2]")
        self.assertEqual(check._value("[a] and [b]  # note"), "[a] and [b]")
        self.assertEqual(check._value("[a, b]"), ["a", "b"])
        self.assertEqual(check._value('["a]", \'[b\']  # note'), ["a]", "[b"])
        self.assertEqual(check._value("[]"), [])
        adr, errors = check.parse("0001-x.md", "---\ntitle: [WIP] Rework [v2]\ntags: [a, b]\n---\n")
        self.assertEqual((adr.meta["title"], adr.meta["tags"], errors), ("[WIP] Rework [v2]", ["a", "b"], []))

    def test_a_repo_with_no_adrs_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("lint", "--root", tmp), (0, "No docs/adr/: nothing to check.\n"))

    def test_the_template_comment_is_not_part_of_the_value(self):
        adr, errors = check.parse("docs/adr/0001-x.md", "---\nstatus: accepted  # proposed | accepted\n---\n# 0001. X\n")
        self.assertEqual((adr.meta["status"], errors), ("accepted", []))

    def test_duplicate_front_matter_key_is_reported(self):
        adr, errors = check.parse(
            "docs/adr/0001-x.md",
            "---\nstatus: proposed\nstatus: accepted\n---\n# 0001. X\n",
        )
        self.assertEqual(adr.meta["status"], "proposed")
        self.assertEqual(errors, ["docs/adr/0001-x.md: duplicate front matter key `status`"])


    def test_a_quoted_hash_is_not_a_comment(self):
        adr, _ = check.parse("docs/adr/0001-x.md",
                             '---\ntitle: "Supersede ADR #12"  # why\ntags: ["#12", x]\n---\n# 0001. X\n')
        self.assertEqual((adr.meta["title"], adr.meta["tags"]), ("Supersede ADR #12", ["#12", "x"]))

    def test_an_apostrophe_or_escaped_quote_does_not_hide_a_comment(self):
        adr, _ = check.parse("docs/adr/0001-x.md",
                             '---\ntitle: Don\'t vendor  # why\nnote: "say \\"hi\\""  # c\n---\n# 0001. X\n')
        self.assertEqual(adr.meta["title"], "Don't vendor")
        self.assertNotIn("#", adr.meta["note"])

    def test_a_flow_list_splits_only_outside_quotes_and_unquotes_like_a_scalar(self):
        adr, _ = check.parse("docs/adr/0001-x.md", "---\ntags: [\"a, b\", 'don''t', c,]\n---\n# 0001. X\n")
        self.assertEqual(adr.meta["tags"], ["a, b", "don't", "c"])

    def test_a_doubled_single_quote_does_not_end_the_scalar(self):
        self.assertEqual(check._strip_comment("'Don''t vendor #12'  # why"), "'Don''t vendor #12'  ")
        adr, _ = check.parse("docs/adr/0001-x.md", "---\ntitle: 'Don''t vendor #12'  # why\n---\n# 0001. X\n")
        self.assertEqual(adr.meta["title"], "Don't vendor #12")

    def test_quoted_mapping_values_preserve_hash_before_comment(self):
        self.assertEqual(check._strip_comment('title: "Supersede #12"  # comment'), 'title: "Supersede #12"  ')
        self.assertEqual(check._strip_comment("title: 'Supersede #12'  # comment"), "title: 'Supersede #12'  ")
        self.assertEqual(check._strip_comment("note: Don't # comment"), "note: Don't ")

    def test_only_one_matching_quote_pair_is_removed(self):
        self.assertEqual(check._scalar('"Drop \'legacy\'"'), "Drop 'legacy'")
        self.assertEqual(check._scalar('"say \\"hi\\" in C:\\\\tmp"'), 'say "hi" in C:\\tmp')
        self.assertEqual(check._scalar("owners'"), "owners'")
        self.assertEqual(check._scalar("'abc\""), "'abc\"")
        adr, _ = check.parse("docs/adr/0001-x.md", '---\nnote: "say \\"hi\\""  # c\n---\n# 0001. X\n')
        self.assertEqual(adr.meta["note"], 'say "hi"')

    def test_a_row_citing_a_later_adr_is_not_that_adrs_row(self):
        meta = "---\nstatus: {}\ndate: 2026-01-01\ndeciders: [a]\nsupersedes: [{}]\nsuperseded-by: [{}]\ntags: []\n---\n"
        files = {
            "docs/adr/0001-a.md": meta.format("superseded", "", "2") + "# 0001. A\n",
            "docs/adr/0002-b.md": meta.format("accepted", "1", "") + "# 0002. B\n",
            "docs/adr/0003-c.md": meta.format("accepted", "", "") + "# 0003. C\n",
            "docs/adr/README.md": "| ADR | Status | Notes |\n|---|---|---|\n"
                                  "| [0001](0001-a.md) | superseded | by [0002](0002-b.md); see [0003](0003-c.md) |\n"
                                  "| [0002](0002-b.md) | accepted | |\n",
        }
        self.assertEqual(check.lint(files), ["docs/adr/README.md: doesn't list 0003-c.md"])

    def test_prose_link_before_table_does_not_shadow_status_check(self):
        meta = "---\nstatus: accepted\ndate: 2026-01-01\ndeciders: [a]\nsupersedes: []\nsuperseded-by: []\ntags: []\n---\n"
        files = {
            "docs/adr/0001-a.md": meta + "# 0001. A\n",
            "docs/adr/README.md": (
                "See [0001](0001-a.md) for the template.\n\n"
                "| ADR | Status |\n|---|---|\n"
                "| [0001](0001-a.md) | proposed |\n"
            ),
        }
        self.assertEqual(
            check.lint(files),
            ["docs/adr/README.md: lists 0001-a.md as `proposed`, but its status is `accepted`"],
        )

    def test_an_index_link_with_a_directory_prefix_is_that_adrs_row(self):
        # `../adr/0001-a.md` matched no file name, so the ADR read as unlisted.
        meta = "---\nstatus: {}\ndate: 2026-01-01\ndeciders: [a]\nsupersedes: []\nsuperseded-by: []\ntags: []\n---\n"
        files = {f"docs/adr/000{n}-{c}.md": meta.format("accepted") + f"# 000{n}. {c.upper()}\n"
                 for n, c in enumerate("abcd", 1)}
        rows = "| [0001](../adr/0001-a.md) | {} |\n| [0002](/docs/adr/0002-b.md#context) | accepted |\n" \
               "| [0003](./0003-c.md) | accepted |\n| [0004](../../docs/adr/./0004-d.md) | accepted |\n"
        files["docs/adr/README.md"] = "| ADR | Status |\n|---|---|\n" + rows.format("accepted")
        self.assertEqual(check.lint(files), [])
        files["docs/adr/README.md"] = "| ADR | Status |\n|---|---|\n" + rows.format("proposed")
        self.assertEqual(check.lint(files),
                         ["docs/adr/README.md: lists 0001-a.md as `proposed`, but its status is `accepted`"])
        files["docs/adr/README.md"] += "| [0005](../adr/0005-e.md) | accepted |\n"
        self.assertIn("docs/adr/README.md: links 0005-e.md, which doesn't exist", check.lint(files))

    def test_a_link_to_an_adr_somewhere_else_is_not_an_index_row(self):
        # The other direction: a same-named file in another directory or repo neither lists the ADR nor is missing.
        meta = "---\nstatus: accepted\ndate: 2026-01-01\ndeciders: [a]\nsupersedes: []\nsuperseded-by: []\ntags: []\n---\n"
        elsewhere = ("See [cortex](https://github.com/o/r/blob/dev/docs/adr/0001-a.md), [old](../old/0001-a.md), "
                     "[nested](docs/adr/0001-a.md) and [other](../../other/docs/adr/0009-z.md).\n")
        files = {"docs/adr/0001-a.md": meta + "# 0001. A\n", "docs/adr/README.md": elsewhere}
        self.assertEqual(check.lint(files), ["docs/adr/README.md: doesn't list 0001-a.md"])
        files["docs/adr/README.md"] += "| [0001](0001-a.md) | accepted |\n"
        self.assertEqual(check.lint(files), [])

    def test_annotations_escape_newlines_and_property_separators(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            check._report(["docs/adr/0001-a,b:c.md: bad\n::stop-commands::x 100%", "plain\r\nline"], "")
        self.assertEqual(out.getvalue().splitlines(), [
            "::error file=docs/adr/0001-a%2Cb%3Ac.md::bad%0A::stop-commands::x 100%25",
            "::error::plain%0D%0Aline",
        ])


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

    def _commit(self, tmp: str, files: dict[str, str]) -> None:
        for name, text in files.items():
            (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(tmp) / name).write_text(text, encoding="utf-8")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base"]):
            subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True)

    def test_read_ref_handles_quoted_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._commit(tmp, {"docs/adr/0001-café.md": "x\n"})
            self.assertEqual(check.read_ref(Path(tmp), "HEAD"), {"docs/adr/0001-café.md": "x\n"})

    def test_read_ref_skips_subdirectories(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._commit(tmp, {"docs/adr/0001-a.md": "x\n", "docs/adr/templates/t.md": "t\n"})
            self.assertEqual(check.read_ref(Path(tmp), "HEAD"), {"docs/adr/0001-a.md": "x\n"})

    def test_a_base_with_no_adrs_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "-C", tmp, "init", "-q"], check=True)
            subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                            "-q", "--allow-empty", "-m", "empty"], check=True)
            self.assertEqual(run("immutable", "--base", "HEAD", "--root", tmp)[0], 0)

    def test_read_ref_passes_timeout(self):
        from unittest import mock

        seen = []

        def fake_run(cmd, **kwargs):
            seen.append(kwargs.get("timeout"))
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with mock.patch.object(check.subprocess, "run", fake_run):
            check.read_ref(Path("."), "HEAD")
        self.assertTrue(seen)
        for t in seen:
            self.assertIsInstance(t, (int, float))
            self.assertGreater(t, 0)

    def test_read_ref_handles_non_utf8_blob(self):
        with tempfile.TemporaryDirectory() as tmp:
            adr_dir = Path(tmp) / "docs" / "adr"
            adr_dir.mkdir(parents=True)
            (adr_dir / "0001-bin.md").write_bytes(b"ok \xff\xfe end\n")
            for args in (["init", "-q"], ["add", "."],
                         ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base"]):
                subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True)
            got = check.read_ref(Path(tmp), "HEAD")
            self.assertEqual(got, {"docs/adr/0001-bin.md": "ok \ufffd\ufffd end\n"})


    def test_linked_adr_rejects_root_absolute_bare_name(self):
        self.assertIsNone(check._linked_adr("docs/adr/README.md", "/0001-x.md"))
        self.assertEqual(check._linked_adr("docs/adr/README.md", "/docs/adr/0001-x.md"), "0001-x.md")
        self.assertEqual(check._linked_adr("docs/adr/README.md", "0001-x.md"), "0001-x.md")
        self.assertEqual(check._linked_adr("docs/adr/README.md", "./0001-x.md"), "0001-x.md")

    def test_read_ref_fails_on_missing_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "-C", tmp, "init", "-q"], check=True)
            subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                            "-q", "--allow-empty", "-m", "empty"], check=True)
            with self.assertRaises(subprocess.CalledProcessError):
                check.read_ref(Path(tmp), "no-such-ref")
            self.assertNotEqual(run("immutable", "--base", "no-such-ref", "--root", tmp)[0], 0)


if __name__ == "__main__":
    unittest.main()
