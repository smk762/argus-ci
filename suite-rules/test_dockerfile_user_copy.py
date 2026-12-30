"""dockerfile-user-copy: test files that parse Dockerfile USER / useradd, and the ones that do not.

The signal spellings live in fixtures/dockerfile-user-copy/. This module builds the same shapes
with the tokens split, so the file itself is not a copy of the parser.
"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402
import dockerfile_user_copy  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def _word() -> str:
    return "US" + "ER"


def _added() -> str:
    return "user" + "add"


def _keyword_source() -> str:
    word = _word()
    return f'def parse(lines):\n    return [ln for ln in lines if ln.split()[0].upper() == "{word}"]\n'


def _bare_mark_source() -> str:
    word = _word()
    mark = "nosemgrep: dockerfile-user-copy"
    return f'def parse(lines):  # {mark}\n    return lines[0].upper() == "{word}"\n'


class Fixtures(unittest.TestCase):
    def test_the_rule_fires_on_every_positive_and_stays_silent_on_every_negative(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "dockerfile-user-copy")
        res = check.fixtures([rule])[0]
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["negative_hits"], 0)
        self.assertGreaterEqual(res["positive_hits"], 9, res)


class Walk(unittest.TestCase):
    def test_a_named_path_outside_the_repo_is_not_read(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "repo"
            (root / "tests").mkdir(parents=True)
            (root / "tests" / "test_in.py").write_text(_keyword_source())
            (Path(d) / "out").mkdir()
            (Path(d) / "out" / "test_out.py").write_text(_keyword_source())
            (root / "tests" / "test_link.py").symlink_to(Path(d) / "out" / "test_out.py")
            for paths in (["../out/test_out.py"], ["../out"], [str(Path(d) / "out")], ["tests/test_link.py"]):
                with self.subTest(paths):
                    self.assertEqual(dockerfile_user_copy._files(root, paths, ()), [])
            for paths in (["tests/test_in.py"], ["tests/../tests/test_in.py"], ["tests"]):
                with self.subTest(paths):
                    self.assertTrue(dockerfile_user_copy.scan(root, paths, (), "dockerfile-user-copy"))

    def test_the_cli_fails_on_a_named_path_outside_the_repo(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "repo"
            root.mkdir()
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = check.main(["scan", "--root", str(root), "../elsewhere"])
            self.assertEqual(code, 2)
            self.assertIn("../elsewhere", err.getvalue())

    def test_only_test_files_are_scanned_and_a_bare_mark_does_not_silence(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "scripts").mkdir()
            (root / "src").mkdir()
            (root / "tests" / "test_local.py").write_text(_keyword_source())
            (root / "scripts" / "test_local.py").write_text(_keyword_source())
            (root / "src" / "app.py").write_text(_keyword_source())
            (root / "web" / "widget.test.ts").parent.mkdir()
            (root / "web" / "widget.test.ts").write_text(
                f'export const kind = (w: string) => w === "{_word()}";\n')
            (root / "tests" / "test_bare.py").write_text(_bare_mark_source())
            hits = dockerfile_user_copy.scan(root, [], ("tests", "fixtures"), "dockerfile-user-copy")
        found = {rel for rel, _line, _sig in hits}
        self.assertIn("tests/test_local.py", found)
        self.assertIn("scripts/test_local.py", found)
        self.assertIn("web/widget.test.ts", found)
        self.assertIn("tests/test_bare.py", found)
        self.assertNotIn("src/app.py", found)

    def test_this_repo_has_no_local_parser_copy(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "dockerfile-user-copy")
        hits = check.scan(REPO, rules=[rule])
        self.assertEqual([(h.path, h.line, h.detail) for h in hits], [])

    def test_backslash_escapes_inside_triple_quoted_strings_do_not_close_early(self):
        word = _word()
        src = (
            'FIXTURE = """FROM python:3.12\n'
            r'RUN echo \"""' + '\n'
            f'assert line.startswith("{word} ")\n'
            '"""\n'
            'def parse(lines):\n'
            f'    return [ln for ln in lines if ln.split()[0].upper() == "{word}"]\n'
        )
        hits = dockerfile_user_copy._line_hits(src, ".py", "dockerfile-user-copy")
        self.assertEqual([line for line, _sig in hits], [6])

    def test_form_feed_does_not_shift_ast_line_numbers(self):
        word = _word()
        silenced = (
            'SEP = "\f"\n'
            'def parse(lines):  # nosemgrep: dockerfile-user-copy intentional test\n'
            f'    return [ln for ln in lines if ln.split()[0].upper() == "{word}"]\n'
        )
        self.assertEqual(dockerfile_user_copy._line_hits(silenced, ".py", "dockerfile-user-copy"), [])
        unsilenced = (
            'SEP = "\f"\n'
            'def parse(lines):\n'
            f'    return [ln for ln in lines if ln.split()[0].upper() == "{word}"]\n'
        )
        hits = dockerfile_user_copy._line_hits(unsilenced, ".py", "dockerfile-user-copy")
        self.assertEqual([line for line, _sig in hits], [3])

    def test_a_template_literal_spans_lines(self):
        # `dist/*` inside the literal is not a comment that hides the copy below it.
        text = ('const df = `FROM alpine\nCOPY dist/* /app/\nRUN [ "$1" == "@" ]\n`;\n'
                'const f = (l) => l === "@";\n').replace("@", "USER")
        hits = dockerfile_user_copy._line_hits(text, ".ts", "dockerfile-user-copy")
        self.assertEqual([line for line, _sig in hits], [5])

    def test_an_unclosed_quote_does_not_hide_a_later_parser_copy(self):
        # An unmatched quote used to run until a later quote. If that span held FROM and a
        # newline it was treated as a Dockerfile fixture and blanked, hiding the parser copy.
        src = _keyword_source()
        text = "note = 'FROM scratch\n" + src + "x = 'end'\n"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "tests" / "test_quote.py").write_text(text)
            hits = dockerfile_user_copy.scan(root, [], ("tests", "fixtures"), "dockerfile-user-copy")
        self.assertTrue(hits, hits)


if __name__ == "__main__":
    unittest.main()
