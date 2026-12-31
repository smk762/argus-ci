"""Tests for adr/decisions.py against the fixture PRs in adr/fixtures/decisions/.

Run: python3 -m unittest adr/test_decisions.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import decisions  # noqa: E402

CASES = HERE / "fixtures" / "decisions"


def expect(case: Path) -> tuple[str, list[str]]:
    lines = (case / "EXPECT").read_text().splitlines()
    verdict = next(line.split(": ", 1)[1] for line in lines if line.startswith("verdict: "))
    return verdict, [line.split(": ", 1)[1] for line in lines if line.startswith("trigger: ")]


class Docs(unittest.TestCase):
    def test_readme_does_not_claim_every_service_module_has_no_importers(self):
        readme = (HERE.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn("Other services' modules have no outside importers", readme)
        self.assertNotIn("A service's modules have no outside importers", readme)

    def test_adr_0010_records_the_self_reference_exemption(self):
        text = (HERE.parent / "docs/adr/0010-pin-third-party-actions-to-commit-shas.md").read_text(encoding="utf-8")
        self.assertIn("Accepted risk:", text)
        self.assertIn("smk762/argus-ci", text)
        self.assertIn("ADR-0011", text)
        self.assertIn("ADR-0013", text)


class FixturePrs(unittest.TestCase):
    def test_each_fixture_pr(self):
        cases = sorted(p for p in CASES.iterdir() if p.is_dir())
        self.assertGreaterEqual(len(cases), 20)
        for case in cases:
            with self.subTest(case.name):
                verdict, want = expect(case)
                changes = decisions.dir_changes(case / "base", case / "head")
                repo = (case / "REPO").read_text().strip() if (case / "REPO").is_file() else None
                ok, hit, why = decisions.verdict(changes, (case / "BODY").read_text(), repo)
                self.assertEqual("pass" if ok else "fail", verdict, f"{case.name}: {why}; triggers {hit}")
                self.assertEqual(sorted(hit), sorted(want), case.name)

    def test_cli_against_git(self):
        case = CASES / "dependency-added"
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args: str) -> None:
                subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                               check=True, capture_output=True)

            git("init", "-q")
            shutil.copytree(case / "base", tmp, dirs_exist_ok=True)
            Path(tmp, "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff")  # binary files are never read as text
            git("add", "-A")
            git("commit", "-qm", "base")
            for entry in Path(tmp).iterdir():
                if entry.name == ".git":
                    continue
                if entry.is_dir():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
            shutil.copytree(case / "head", tmp, dirs_exist_ok=True)
            Path(tmp, "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x01\xfe")
            git("add", "-A")
            git("commit", "-qm", "head")

            def run(body: str) -> tuple[int, str]:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = decisions.main(["--root", tmp, "--base", "HEAD~1", "--body", body])
                return code, out.getvalue()

            code, out = run("Adds httpx.")
            self.assertEqual(code, 1)
            self.assertIn("adds runtime dependency `httpx`", out)
            self.assertIn("::error title=Decision without an ADR::", out)
            code, out = run("Adds httpx.\n\nno-adr: a test fixture")
            self.assertEqual(code, 0)
            self.assertIn("::notice title=No ADR::no-adr: a test fixture", out)


class Library(unittest.TestCase):
    def test_cortex_and_atlas_are_libraries(self):
        self.assertTrue(decisions.is_library("smk762/argus-cortex"))
        self.assertTrue(decisions.is_library("argus-cortex"))
        # argus-realms imports argus-atlas (chunk addressing): a new public module there is a decision too.
        self.assertTrue(decisions.is_library("smk762/argus-atlas"))
        self.assertFalse(decisions.is_library("smk762/argus-curator"))
        self.assertFalse(decisions.is_library(None))


class Yaml(unittest.TestCase):
    def test_flow_lists_and_quoted_keys(self):
        keys, items = decisions.yaml_entries('"on":\n  workflow_call:\n    inputs: {}\nports: ["80:80", 443]\n')
        self.assertIn(("on", "workflow_call", "inputs"), keys)
        self.assertEqual({i for p, i in items if p == ("ports",)}, {"80:80", "443"})

    def test_quoted_commas_escaped_quotes_and_apostrophes(self):
        keys, items = decisions.yaml_entries(
            'tags: ["a, b", c]\n'
            'title: "use \\"x\\" # not a comment"\n'
            "note: Don't vendor  # ports: [9]\n")
        self.assertEqual({i for p, i in items if p == ("tags",)}, {"a, b", "c"})
        self.assertEqual(decisions._strip_comment('title: "use \\"x\\" # not a comment"'),
                         'title: "use \\"x\\" # not a comment"')
        self.assertEqual(decisions._strip_comment("note: Don't vendor  # ports: [9]"), "note: Don't vendor")
        self.assertNotIn(("ports",), {p for p, _ in items})
        self.assertNotIn("9", {i for _, i in items})

    def test_prose_dash_before_apostrophe_does_not_open_quote(self):
        self.assertEqual(
            decisions._strip_comment("title: Rework parser - 'tis simpler # comment"),
            "title: Rework parser - 'tis simpler",
        )
        self.assertEqual(
            decisions._strip_comment("  - 'a # b' # comment"),
            "  - 'a # b'",
        )

    def test_a_doubled_single_quote_does_not_end_the_scalar(self):
        self.assertEqual(decisions._strip_comment("    command: 'echo it''s # done'  # c"),
                         "    command: 'echo it''s # done'")
        self.assertEqual(decisions._strip_comment("title: 'Don''t vendor #12'"), "title: 'Don''t vendor #12'")
        _, items = decisions.yaml_entries("ports: ['it''s, 1', 2]\n")
        self.assertEqual({i for p, i in items if p == ("ports",)}, {"it's, 1", "2"})

    def test_a_quoted_item_loses_one_quote_pair_and_its_escapes(self):
        _, items = decisions.yaml_entries('a: ["say \\"hi\\"", \'don\'\'t\', "\'quoted\'"]\nb:\n  - "x \\"y\\""\n  - \'it\'\'s\'\n')
        self.assertEqual({i for p, i in items if p == ("a",)}, {'say "hi"', "don't", "'quoted'"})
        self.assertEqual({i for p, i in items if p == ("b",)}, {'x "y"', "it's"})

    def test_a_block_scalar_in_a_list_item_is_skipped(self):
        keys, items = decisions.yaml_entries("steps:\n  - run: |\n      echo key: val\n      - x\n  - |\n    a: b\n")
        self.assertEqual(keys, {("steps",), ("steps", "run")})
        self.assertEqual({i for _, i in items}, {"run: |\necho key: val\n- x", "|\na: b"})

    def test_a_list_items_anchor_tag_or_block_indicator_is_not_its_value(self):
        _, items = decisions.yaml_entries("a:\n  - &first foo\n  - !!str bar\n  - >-\n    folded\n  - baz\n")
        self.assertEqual({i for _, i in items}, {"foo", "bar", ">-\nfolded", "baz"})

    def test_a_mapping_in_a_list_item_keeps_its_keys_together(self):
        keys, _ = decisions.yaml_entries("jobs:\n  - name: foo\n    value: bar\n    with:\n      x: 1\n")
        self.assertEqual(keys, {("jobs",), ("jobs", "name"), ("jobs", "value"), ("jobs", "with"),
                                ("jobs", "with", "x")})

    def test_a_mapping_item_is_recorded_as_its_own_keys_and_values(self):
        _, items = decisions.yaml_entries("ports:\n  - target: 80\n    published: '8080'\n    extra:\n      - z\n  - '9000:90'\n")
        self.assertEqual(items, {(("ports",), "extra: [z], published: 8080, target: 80"), (("ports",), "9000:90"),
                                 (("ports", "extra"), "z")})

    def test_a_mapping_item_holding_a_list_of_mapping_items_keeps_both(self):
        # A k8s container with `ports:` and `- containerPort: 80`: the outer item is recorded, and so is its
        # `image:` after the nested list, so changing the image is a different item.
        text = ("containers:\n  - name: c\n    ports:\n      - containerPort: 80\n        protocol: TCP\n"
                "    image: app:1\n  - name: d\n")
        _, items = decisions.yaml_entries(text)
        self.assertEqual(items, {(("containers",), "image: app:1, name: c, ports: [{containerPort: 80, protocol: TCP}]"),
                                 (("containers", "ports"), "containerPort: 80, protocol: TCP"),
                                 (("containers",), "name: d")})
        _, changed = decisions.yaml_entries(text.replace("app:1", "app:2"))
        self.assertIn((("containers",), "image: app:2, name: c, ports: [{containerPort: 80, protocol: TCP}]"),
                      changed - items)

    def test_a_value_nested_in_a_mapping_item_is_part_of_the_item(self):
        # Only the key's own line was recorded (`with:`, `run: |`, `env:`), so an edit below it left the item as it was.
        text = ("steps:\n  - name: build  # the step\n    with:\n      target: 'dist'  # where\n      jobs: 2\n"
                "    env:\n      - A=1\n      - name: B\n        value: 2\n"
                "    run: |\n      make all\n        # indented, and no comment\n\n      make test\n"
                "    after: x\n")
        _, items = decisions.yaml_entries(text)
        item = ("after: x, env: [A=1, {name: B, value: 2}], name: build, "
                "run: |\nmake all\n  # indented, and no comment\n\nmake test, with: {jobs: 2, target: dist}")
        self.assertEqual({i for p, i in items if p == ("steps",)}, {item})
        for old, new in (("'dist'", "out"), ("jobs: 2", "jobs: 3"), ("A=1", "A=2"), ("value: 2", "value: 3"),
                         ("make test", "make check"), ("run: |", "run: >"), ("# indented", "# moved")):
            with self.subTest(old):
                _, changed = decisions.yaml_entries(text.replace(old, new))
                self.assertNotIn((("steps",), item), changed)

    def test_a_nested_value_written_another_way_is_the_same_item(self):
        # The other direction: quotes, comments, indentation and the order of a nested mapping's keys are not a change.
        one = "ports:\n  - target: 80\n    labels:\n      b: '2'\n      a: 1\n    tags:\n      - x\n"
        two = "ports:\n- labels:   # sorted\n        a: \"1\"\n        b: 2\n  tags:\n  - 'x'\n  target: 80\n"
        self.assertEqual({i for p, i in decisions.yaml_entries(one)[1] if p == ("ports",)},
                         {i for p, i in decisions.yaml_entries(two)[1] if p == ("ports",)})

    def test_a_long_syntax_port_with_a_changed_nested_value_is_a_new_port(self):
        old = "services:\n  web:\n    ports:\n      - target: 80\n        x-meta:\n          zone: a\n"
        self.assertEqual(decisions.compose("compose.yml", old, old.replace("zone: a", "zone: b")),
                         ["compose.yml: adds port `target: 80, x-meta: {zone: b}` to service `web`"])
        self.assertEqual(decisions.compose("compose.yml", old, old.replace("zone: a", "zone: 'a'  # same")), [])

    def test_a_list_item_on_a_later_line_opens_its_quote(self):
        # Seen as one string, the dash after a newline was taken for a prose dash, so the `#` ended the line.
        self.assertEqual(decisions._strip_comment('tags:\n- "a # b"'), 'tags:\n- "a # b"')
        self.assertEqual(decisions._strip_comment("- a\n  - 'b # c'  # d"), "- a\n  - 'b # c'")
        self.assertTrue(decisions._opens_scalar("- a\n- 'b'", 6))
        self.assertFalse(decisions._opens_scalar("a\nRework parser - 'tis simpler", 18))  # mid-line: still prose

    def test_a_flow_mapping_in_a_flow_list_is_one_item(self):
        new = "services:\n  web:\n    ports: [{target: 80, published: '80,81'}, \"9000:90\"]\n"
        out = decisions.compose("compose.yml", "services: {}\n", new)
        self.assertEqual(len([line for line in out if "adds port" in line]), 2, out)
        self.assertTrue(any("target: 80" in line and "published: '80,81'" in line for line in out), out)

    def test_a_long_syntax_port_changed_on_a_later_line_is_a_new_port(self):
        old = "services:\n  web:\n    ports:\n      - target: 80\n        published: 8080\n"
        self.assertEqual(decisions.compose("compose.yml", old, old.replace("8080", "9090")),
                         ["compose.yml: adds port `published: 9090, target: 80` to service `web`"])
        reordered = "services:\n  web:\n    ports:\n      - published: 8080\n        target: 80\n"
        self.assertEqual(decisions.compose("compose.yml", old, reordered), [])

    def test_a_new_services_ports_are_reported(self):
        old = "services:\n  web:\n    ports:\n      - '80:80'\n"
        new = old + "  db:\n    image: postgres\n    ports:\n      - '0.0.0.0:5432:5432'\n"
        port = "compose.yml: adds port `0.0.0.0:5432:5432` to service `db`"
        self.assertEqual(decisions.compose("compose.yml", old, new), ["compose.yml: adds compose service `db`", port])
        # A new compose file: every service in it is new.
        self.assertIn(port, decisions.compose("compose.yml", None, new))
        self.assertIn("compose.yml: adds port `80:80` to service `web`", decisions.compose("compose.yml", None, new))

    def test_an_anchor_or_tag_still_opens_a_mapping(self):
        keys, _ = decisions.yaml_entries("defaults: &defaults\n  a: 1\nbase: !!map\n  b: 2\n")
        self.assertTrue({("defaults", "a"), ("base", "b")} <= keys, keys)


class WireSchema(unittest.TestCase):
    @staticmethod
    def schema(*versions: str) -> str:
        return json.dumps({"oneOf": [{"properties": {"schema_version": {"const": v}}} for v in versions],
                           "definitions": {"caption": {"properties": {"schema_version": {"const": versions[0]}}}}})

    def test_branches_of_a_list_keep_their_own_versions(self):
        # On one shared path the last branch (unchanged) would hide the first's bump.
        old = json.dumps({"oneOf": [{"properties": {"schema_version": {"const": "1.0"}}}] * 2})
        new = json.dumps({"oneOf": [{"properties": {"schema_version": {"const": v}}} for v in ("2.0", "1.0")]})
        self.assertEqual(decisions.wire_schema("w.schema.json", old, new),
                         ["w.schema.json: `schema_version` major version 1.0 -> 2.0"])

    def test_every_bumped_field_is_reported(self):
        got = decisions.wire_schema("w.schema.json", self.schema("1.0", "3.0"), self.schema("2.0", "3.0"))
        self.assertEqual(len(got), 2, got)

    @staticmethod
    def branches(*versions: str) -> str:
        return json.dumps({"oneOf": [{"properties": {"wire_version": {"const": v}}} for v in versions]})

    def test_a_branch_added_before_another_is_not_a_bump(self):
        # Keyed by index, the new 3.0 branch was compared with the old 2.0 one.
        self.assertEqual(decisions.wire_schema("w.schema.json", self.branches("2.0"), self.branches("3.0", "2.0")), [])

    def test_reordered_branches_are_not_a_bump(self):
        self.assertEqual(
            decisions.wire_schema("w.schema.json", self.branches("1.0", "2.0"), self.branches("2.0", "1.0")), [])

    def test_a_dropped_older_branch_is_a_bump(self):
        # Keyed by index, branch 0 (2.0) matched and the dropped 1.0 branch compared with nothing.
        self.assertEqual(decisions.wire_schema("w.schema.json", self.branches("2.0", "1.0"), self.branches("2.0")),
                         ["w.schema.json: `wire_version` major version 1.0 -> 2.0"])

    def test_a_minor_change_in_a_branch_is_not_a_bump(self):
        self.assertEqual(
            decisions.wire_schema("w.schema.json", self.branches("2.0", "1.0"), self.branches("2.1", "1.1")), [])


class All(unittest.TestCase):
    def test_later_mutations_count(self):
        src = '__all__ = ["a"]\n__all__ += ["b"]\n__all__.extend(("c",))\n__all__.append("d")\n__all__.remove("a")\n'
        self.assertEqual(decisions._all(src), {"b", "c", "d"})

    def test_a_mutation_it_cannot_follow_keeps_the_names_read(self):
        for tail in ("__all__ += _sub.__all__\n", "__all__.sort()\n", "__all__.extend(other)\n",
                     "__all__ = __all__ + more\n", "__all__.clear()\n"):
            with self.subTest(tail):
                self.assertEqual(decisions._all(f'__all__ = ["a", "b"]\n{tail}'), {"a", "b"})
        self.assertEqual(decisions._all('__all__: list[str]\n__all__ = ["a"]\n__all__.insert(0, "b")\n'), {"a", "b"})

    def test_a_mutation_in_a_block_is_read_and_only_adds(self):
        head = '__all__ = ["a"]\n'
        for block in ('if sys.version_info >= (3, 13):\n    __all__ += ["b"]\n',
                      'try:\n    import fast\nexcept ImportError:\n    pass\nelse:\n    __all__.append("b")\n',
                      'with suppress(ImportError):\n    __all__.extend(["b"])\n',
                      'for _n in ():\n    pass\nelse:\n    __all__ = [*__all__, "b"]\n',
                      'if X:\n    if Y:\n        __all__ = ["b"]\n'):
            with self.subTest(block):
                self.assertEqual(decisions._all(head + block), {"a", "b"})
        # A branch that drops a name still exports it elsewhere; a function's `__all__` is its own.
        self.assertEqual(decisions._all(head + 'if WIN:\n    __all__.remove("a")\n'), {"a"})
        self.assertEqual(decisions._all(head + 'def f():\n    __all__ = ["z"]\n    __all__.append("y")\n'), {"a"})
        self.assertEqual(decisions._all('try:\n    __all__ = ["a", "b"]\nexcept ImportError:\n    __all__ = ["a"]\n'),
                         {"a", "b"})
        self.assertIsNone(decisions._all(head + "if X:\n    __all__ = build()\n"))

    def test_a_name_dropped_from_a_block_is_a_removal(self):
        old = '__all__ = ["a"]\nif NEW:\n    __all__ += ["b"]\n'
        self.assertEqual(decisions.public_api("src/pkg/mod.py", old, '__all__ = ["a"]\n'),
                         ["src/pkg/mod.py: removes `b` from `pkg.mod.__all__`"])

    def test_a_reassignment_built_from_all_adds_its_names(self):
        for tail in ('__all__ = __all__ + ["x"]', '__all__ = ["x"] + __all__', '__all__ = [*__all__, "x"]',
                     '__all__ = __all__ + more + ["x"]', '__all__ = [*__all__, *more, "x"]'):
            with self.subTest(tail):
                self.assertEqual(decisions._all(f'__all__ = ["a"]\n{tail}\n'), {"a", "x"})
        # Moving a name from the literal to such a line is not a removal.
        self.assertEqual(decisions.public_api("src/pkg/mod.py", '__all__ = ["a", "x"]\n',
                                              '__all__ = ["a"]\n__all__ = __all__ + ["x"]\n'), [])

    def test_a_name_removed_beside_an_opaque_mutation_is_reported(self):
        old = '__all__ = ["a", "b"]\n__all__ += _sub.__all__\n'
        new = '__all__ = ["a"]\n__all__ += _sub.__all__\n'
        self.assertEqual(decisions.public_api("src/pkg/mod.py", old, new),
                         ["src/pkg/mod.py: removes `b` from `pkg.mod.__all__`"])

    def test_removing_the_whole_all_is_reported_but_an_unreadable_one_is_not(self):
        old = '__all__ = ["a", "b"]\n'
        self.assertEqual(decisions.public_api("src/pkg/mod.py", old, "a = 1\n"),
                         ["src/pkg/mod.py: removes `pkg.mod.__all__`"])
        for new in ("__all__ = names()\n", "from ._impl import __all__\n", "def broken(:\n"):
            with self.subTest(new):
                self.assertEqual(decisions.public_api("src/pkg/mod.py", old, new), [])
        self.assertEqual(decisions.public_api("src/pkg/mod.py", "__all__ = []\n", "a = 1\n"), [])

    def test_a_non_list_all_is_unknown(self):
        for src in ("__all__ = None\n", "__all__ = 5\n", '__all__ = ("name")\n', "__all__ = {[1]}\n"):
            with self.subTest(src):
                self.assertIsNone(decisions._all(src))

    def test_a_non_literal_reassignment_makes_all_unknown(self):
        self.assertIsNone(decisions._all('__all__ = ["a"]\n__all__ = _build()\n'))


class Nevers(unittest.TestCase):
    def test_each_tables_header_is_dropped(self):
        doc = ("# Invariants\n\n## Runtime\n\n| Never | Enforced by |\n|---|---|\n| A leak | `t1` |\n\n"
               "## CI\n\n| Never | Enforced by |\n|---|---|\n| A red main | `t2` |\n")
        self.assertEqual(decisions._nevers(doc, any_heading=True), ["A leak", "A red main"])

    def test_an_escaped_pipe_is_part_of_the_cell(self):
        doc = "## Must never happen\n\n| Never | Enforced by |\n|---|---|\n| `a \\| b` leaks | `t` |\n"
        self.assertEqual(decisions._nevers(doc), ["`a | b` leaks"])
        self.assertEqual(len(decisions.must_never([("CLAUDE.md", doc, doc.replace("b`", "c`"))])), 1)

    def test_dropping_a_second_table_is_a_trigger_per_row_only(self):
        old = ("# Invariants\n\n| Never | Enforced by |\n|---|---|\n| A leak | `t1` |\n\n"
               "## More\n\n| Rule | Enforced by |\n|---|---|\n| A red main | `t2` |\n")
        new = "# Invariants\n\n| Never | Enforced by |\n|---|---|\n| A leak | `t1` |\n"
        self.assertEqual(decisions.must_never([("INVARIANTS.md", old, new)]),
                         ['INVARIANTS.md: removes or rewords the "Must never happen" row "A red main"'])


class Changes(unittest.TestCase):
    def test_a_symlink_is_compared_by_its_target_not_read_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            base, head, secret = Path(tmp, "base"), Path(tmp, "head"), Path(tmp, "secret.txt")
            base.mkdir()
            (head / "d").mkdir(parents=True)
            secret.write_text("GITHUB_TOKEN=x")
            (head / "SUITE.md").symlink_to(secret)
            (head / "linked").symlink_to(Path(tmp))
            got = dict((p, new) for p, _, new in decisions.dir_changes(base, head))
            self.assertEqual(got, {"SUITE.md": str(secret), "linked": tmp})

    def test_git_paths_that_need_quoting_are_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args: str) -> None:
                subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                               check=True, capture_output=True)

            git("init", "-q")
            Path(tmp, "pyproject.toml").write_text('[project]\ndependencies = []\n')
            git("add", ".")
            git("commit", "-qm", "base")
            Path(tmp, "sch\u00e9ma.schema.json").write_text("{}")
            git("add", ".")
            git("commit", "-qm", "head")
            got = decisions.git_changes(Path(tmp), "HEAD~1", "HEAD")
            self.assertEqual(got, [("sch\u00e9ma.schema.json", None, "{}")])


class Git(unittest.TestCase):
    """git_changes against a real repo, built in a temp dir."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", self.tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       check=True, capture_output=True)

    def commit(self, files: dict[str, str | None]) -> None:
        for name, text in files.items():
            path = Path(self.tmp, name)
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def triggers(self) -> list[str]:
        return decisions.triggers(decisions.git_changes(Path(self.tmp), "HEAD~1", "HEAD"))

    CLAUDE = "# CLAUDE.md\n\n## Must never happen\n\n| Never | Enforced by |\n|---|---|\n{}\n## Layout\n"
    INVARIANTS = "# Invariants\n\n| Never | Enforced by |\n|---|---|\n{}\n"
    LEAK, RED = "| A leak | `t1` |", "| A red main | `t2` |"

    def test_a_row_moved_to_an_unchanged_invariants_md_is_kept(self):
        # PR 1 added INVARIANTS.md with the row; PR 2 only drops it from CLAUDE.md.
        self.commit({"CLAUDE.md": self.CLAUDE.format(self.LEAK), "INVARIANTS.md": self.INVARIANTS.format(self.LEAK)})
        self.commit({"CLAUDE.md": self.CLAUDE.format("")})
        self.assertEqual(self.triggers(), [])

    def test_a_row_moved_to_an_unchanged_claude_md_is_kept(self):
        self.commit({"CLAUDE.md": self.CLAUDE.format(self.LEAK),
                     "INVARIANTS.md": self.INVARIANTS.format(self.LEAK + "\n" + self.RED)})
        self.commit({"INVARIANTS.md": self.INVARIANTS.format(self.RED)})
        self.assertEqual(self.triggers(), [])

    def test_a_row_dropped_beside_an_unchanged_invariants_md_is_a_trigger(self):
        self.commit({"CLAUDE.md": self.CLAUDE.format(self.LEAK), "INVARIANTS.md": self.INVARIANTS.format(self.RED)})
        self.commit({"CLAUDE.md": self.CLAUDE.format("")})
        self.assertEqual(self.triggers(), ['CLAUDE.md: removes or rewords the "Must never happen" row "A leak"'])

    def test_a_repo_without_invariants_md_is_unchanged(self):
        self.commit({"CLAUDE.md": self.CLAUDE.format(self.LEAK)})
        self.commit({"CLAUDE.md": self.CLAUDE.format("")})
        self.assertEqual(self.triggers(), ['CLAUDE.md: removes or rewords the "Must never happen" row "A leak"'])

    def test_a_path_that_is_not_utf8_is_read_and_reported(self):
        # A Latin-1 name: decoded with errors="replace" it was mangled, and `git show REF:<mangled>` raised.
        raw = os.path.join(os.fsencode(self.tmp), b"src", b"pkg", b"caf\xe9.py")
        os.makedirs(os.path.dirname(raw))
        with open(raw, "w") as f:
            f.write('__all__ = ["brew"]\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        os.unlink(raw)
        self.git("add", "-A")
        self.git("commit", "-qm", "head")
        name = os.fsdecode(b"src/pkg/caf\xe9.py")
        self.assertEqual(decisions.git_changes(Path(self.tmp), "HEAD~1", "HEAD"),
                         [(name, '__all__ = ["brew"]\n', None)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = decisions.main(["--root", self.tmp, "--base", "HEAD~1", "--body", "Drops a module."])
        self.assertEqual(code, 1)
        self.assertIn("src/pkg/caf\\udce9.py: removes public module", out.getvalue())
        out.getvalue().encode("utf-8")  # no lone surrogate reaches stdout

    def test_git_changes_passes_timeout_and_exits_on_timeout(self):
        from unittest import mock

        seen = []

        def fake_run(cmd, **kwargs):
            seen.append(kwargs.get("timeout"))
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout") or 0)

        with mock.patch.object(decisions.subprocess, "run", fake_run):
            with self.assertRaises(SystemExit):
                decisions.git_changes(Path(self.tmp), "HEAD~1", "HEAD")
        self.assertEqual(len(seen), 1)
        self.assertIsInstance(seen[0], (int, float))
        self.assertGreater(seen[0], 0)

    def test_dir_changes_detects_line_ending_only_changes(self):
        base = Path(self.tmp, "base_eol")
        head = Path(self.tmp, "head_eol")
        base.mkdir()
        head.mkdir()
        (base / "a.txt").write_bytes(b"hello\n")
        (head / "a.txt").write_bytes(b"hello\r\n")
        self.assertEqual(decisions.dir_changes(base, head), [("a.txt", "hello\n", "hello\r\n")])

    def test_dir_changes_detects_non_utf8_byte_changes(self):
        base = Path(self.tmp, "base_bin")
        head = Path(self.tmp, "head_bin")
        base.mkdir()
        head.mkdir()
        (base / "blob.bin").write_bytes(b"\x80\xff")
        (head / "blob.bin").write_bytes(b"\x81\xfe")
        changes = decisions.dir_changes(base, head)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0][0], "blob.bin")

    def test_show_stringifies_non_string_leaves(self):
        self.assertEqual(decisions._show(42), "42")
        self.assertEqual(decisions._show([1, True, 3.5, None, "x"]), "[1, True, 3.5, None, x]")
        self.assertEqual(decisions._show({"b": [2, None], "a": 1}), "{a: 1, b: [2, None]}")


    def test_nevers_reads_indented_table_and_does_not_treat_data_row_as_separator(self):
        text = (
            "## Must never happen\n\n"
            "  | Never | Enforced by |\n"
            "  | --- | --- |\n"
            "  | keep first | check |\n"
            "  | --- | x |\n"
        )
        self.assertEqual(decisions._nevers(text), ["keep first", "---"])
        self.assertEqual(decisions._nevers("## Must never happen\n| Never | By |\n|-|:-:|\n| a | b |\n"), ["a"])

    def test_wire_schema_rename_detects_major_bump(self):
        old = '{"properties": {"schema_version": {"const": "1.0"}}}'
        new = '{"properties": {"schema_version": {"const": "2.0"}}}'
        hits = decisions.triggers([("schemas/foo_schema.json", old, None), ("schemas/foo_v2_schema.json", None, new)])
        self.assertEqual(hits, ["schemas/foo_v2_schema.json: `schema_version` major version 1.0 -> 2.0"])
        moved = decisions.triggers([("schemas/v1/x_schema.json", old, None), ("schemas/v2/x_schema.json", None, new)])
        self.assertEqual(moved, ["schemas/v2/x_schema.json: `schema_version` major version 1.0 -> 2.0"])
        moved_renamed = decisions.triggers([("schemas/v1/old_schema.json", old, None), ("schemas/v2/new_schema.json", None, new)])
        self.assertEqual(moved_renamed, ["schemas/v1/old_schema.json: removes wire schema"])

    def test_wire_schema_deletion_without_counterpart_is_reported(self):
        old = '{"properties": {"schema_version": {"const": "1.0"}}}'
        hits = decisions.triggers([("schemas/foo_schema.json", old, None)])
        self.assertEqual(hits, ["schemas/foo_schema.json: removes wire schema"])

    def test_unrelated_added_schema_is_not_paired_with_deleted_schema(self):
        old = '{"properties": {"schema_version": {"const": "1.0"}}}'
        unrelated = '{"properties": {"schema_version": {"const": "2.0"}}}'
        hits = decisions.triggers([
            ("a/foo.schema.json", old, None),
            ("b/bar.schema.json", None, unrelated),
        ])
        self.assertEqual(hits, ["a/foo.schema.json: removes wire schema"])
        same_dir_hits = decisions.triggers([
            ("schemas/foo_schema.json", old, None),
            ("schemas/bar_schema.json", None, old),
        ])
        self.assertEqual(same_dir_hits, ["schemas/foo_schema.json: removes wire schema"])

    def test_cross_directory_same_basename_different_identity_reports_removal(self):
        old = '{"$id": "urn:one", "properties": {"schema_version": {"const": "1.0"}}}'
        new = '{"$id": "urn:two", "properties": {"schema_version": {"const": "1.0"}}}'
        hits = decisions.triggers([
            ("schemas/v1/foo.schema.json", old, None),
            ("schemas/v2/foo.schema.json", None, new),
        ])
        self.assertEqual(hits, ["schemas/v1/foo.schema.json: removes wire schema"])

    def test_cross_directory_ambiguous_basename_without_identity_reports_removal(self):
        body = '{"properties": {"schema_version": {"const": "1.0"}}}'
        hits = decisions.triggers([
            ("schemas/v1/foo.schema.json", body, None),
            ("schemas/v2/foo.schema.json", None, body),
            ("schemas/v3/foo.schema.json", None, body),
        ])
        self.assertEqual(hits, ["schemas/v1/foo.schema.json: removes wire schema"])

    def test_schema_stem_handles_version_after_schema_and_uppercase_json(self):
        self.assertEqual(decisions._schema_stem("foo_schema_v2"), "foo")
        self.assertEqual(decisions._schema_stem("foo.schema.v1"), "foo")
        self.assertEqual(decisions._schema_stem("foo_schema_v2.json"), "foo")
        self.assertEqual(decisions._schema_stem("Foo.JSON"), "foo")
        old = '{"properties": {"schema_version": {"const": "1.0"}}}'
        new = '{"properties": {"schema_version": {"const": "2.0"}}}'
        hits = decisions.triggers([
            ("schemas/foo_schema.json", old, None),
            ("schemas/foo_schema_v2.json", None, new),
        ])
        self.assertEqual(hits, ["schemas/foo_schema_v2.json: `schema_version` major version 1.0 -> 2.0"])

    def test_yaml_entries_records_list_item_block_scalars(self):
        old = "services:\n  app:\n    command:\n      - |\n        echo hello\n"
        new = "services:\n  app:\n    command:\n      - |\n        echo goodbye\n"
        _, old_items = decisions.yaml_entries(old)
        _, new_items = decisions.yaml_entries(new)
        self.assertNotEqual(old_items, new_items)
        self.assertIn((("services", "app", "command"), "|\necho hello"), old_items)
        self.assertIn((("services", "app", "command"), "|\necho goodbye"), new_items)

    def test_yaml_entries_preserves_blank_lines_inside_block_scalar(self):
        no_blank = "services:\n  app:\n    command:\n      - |\n        echo a\n        echo b\n\n  other:\n    image: x\n"
        with_blank = "services:\n  app:\n    command:\n      - |\n        echo a\n\n        echo b\n\n  other:\n    image: x\n"
        _, items_a = decisions.yaml_entries(no_blank)
        _, items_b = decisions.yaml_entries(with_blank)
        self.assertNotEqual(items_a, items_b)
        self.assertIn((("services", "app", "command"), "|\necho a\necho b"), items_a)
        self.assertIn((("services", "app", "command"), "|\necho a\n\necho b"), items_b)


class DocumentMarker(unittest.TestCase):
    def test_a_quote_after_the_document_marker_opens_a_value(self):
        self.assertTrue(decisions._opens_scalar("--- 'a # b'", 4, False))


class GitRefs(unittest.TestCase):
    def test_dash_prefixed_ref_is_rejected_without_running_git_option(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
            g("init", "-q", "-b", "dev")
            (repo / "a.txt").write_text("hi\n", encoding="utf-8")
            g("add", ".")
            g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
            out_file = Path(tmp) / "pwned.txt"
            with self.assertRaises(SystemExit):
                decisions.git_changes(repo, f"--output={out_file}", "HEAD")
            self.assertFalse(out_file.exists())

if __name__ == "__main__":
    unittest.main()
