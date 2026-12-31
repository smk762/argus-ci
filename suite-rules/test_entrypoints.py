"""entrypoints-on-top: the contract shape, and direct imports of cli, server and __main__."""
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import entrypoints  # noqa: E402

RULE = "entrypoints-on-top"


def _repo(files: dict[str, str]) -> list[tuple[str, str]]:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(text).lstrip("\n"))
        return [(rel, detail) for rel, _line, detail in entrypoints.scan(root, [], ("tests", "test", "fixtures"), RULE)]


def _contract(source: str, forbidden: str, extra: str = "") -> str:
    return f"""
        [importlinter]
        root_package = widget

        [importlinter:contract:entrypoints-on-top]
        name = widget entry points
        type = forbidden
        source_modules =
            {source}
        forbidden_modules =
            {forbidden}
        {extra}
        """


class Contract(unittest.TestCase):
    def test_a_repo_without_a_package_is_skipped(self):
        self.assertEqual(_repo({"cli.py": "print(1)\n", "README.md": "x\n"}), [])

    def test_a_package_with_no_entry_point_is_skipped(self):
        self.assertEqual(_repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
        }), [])

    def test_missing_contract_is_one_hit_on_the_entry_file(self):
        hits = _repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            "src/widget/cli.py": "def main():\n    pass\n",
        })
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], "src/widget/cli.py")
        self.assertIn("no [importlinter:contract:entrypoints-on-top]", hits[0][1])

    def test_forbidden_lists_only_the_entry_points_that_exist(self):
        good = {
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            "src/widget/_ver.py": "VALUE = 1\n",
            "src/widget/cli.py": "from .server import app\n",
            "src/widget/server.py": "app = 1\n",
            ".importlinter": _contract("widget.lib", "widget.cli\n            widget.server"),
        }
        self.assertEqual(_repo(good), [])
        listed = dict(good)
        listed[".importlinter"] = _contract("widget.lib\n            widget._ver", "widget.cli\n            widget.server")
        self.assertEqual(_repo(listed), [])
        absent = dict(good)
        absent[".importlinter"] = _contract("widget.lib", "widget.cli\n            widget.server\n            widget.__main__")
        hits = _repo(absent)
        self.assertTrue(any("__main__" in detail for _rel, detail in hits))

    def test_the_root_package_and_a_wildcard_are_not_sources(self):
        base = {
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            "src/widget/cli.py": "",
        }
        root = dict(base)
        root[".importlinter"] = _contract("widget", "widget.cli")
        self.assertTrue(any("includes widget" in detail for _rel, detail in _repo(root)))
        wild = dict(base)
        wild[".importlinter"] = _contract("widget.*", "widget.cli")
        self.assertTrue(any("wildcard" in detail for _rel, detail in _repo(wild)))

    def test_layers_accept_an_optional_missing_main(self):
        files = {
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            "src/widget/cli.py": "",
            "src/widget/server/__init__.py": "app = 1\n",
            ".importlinter": """
                [importlinter]
                root_package = widget

                [importlinter:contract:entrypoints-on-top]
                name = layers
                type = layers
                containers =
                    widget
                layers =
                    cli : server : (__main__)
                    lib
                """,
        }
        self.assertEqual(_repo(files), [])
        files[".importlinter"] = files[".importlinter"].replace("(__main__)", "__main__")
        self.assertTrue(any("does not exist" in detail for _rel, detail in _repo(files)))

    def test_a_library_module_above_the_entry_points_fails(self):
        hits = _repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            "src/widget/cli.py": "",
            ".importlinter": """
                [importlinter]
                root_package = widget

                [importlinter:contract:entrypoints-on-top]
                name = layers
                type = layers
                containers =
                    widget
                layers =
                    lib
                    cli
                """,
        })
        self.assertTrue(hits)
        self.assertTrue(any("above" in detail or "entry-point layer" in detail for _rel, detail in hits))


class Imports(unittest.TestCase):
    def _with(self, lib: str, *, nested: str | None = None, init: str = "") -> list[tuple[str, str]]:
        files = {
            "src/widget/__init__.py": init,
            "src/widget/lib.py": lib,
            "src/widget/cli.py": "",
            "src/widget/server.py": "app = 1\n",
            ".importlinter": _contract("widget.lib", "widget.cli\n            widget.server"),
        }
        if nested is not None:
            files["src/widget/sub/__init__.py"] = ""
            files["src/widget/sub/mod.py"] = nested
            files[".importlinter"] = _contract(
                "widget.lib\n            widget.sub", "widget.cli\n            widget.server")
        return _repo(files)

    def test_absolute_relative_and_package_imports_fail(self):
        for lib in ("import widget.cli\n", "from widget.server.app import app\n", "from widget import cli\n",
                    "from .server import app\n"):
            hits = self._with(lib)
            self.assertTrue(hits, lib)
            self.assertTrue(any(rel.endswith("lib.py") for rel, _detail in hits), lib)
        hits = self._with("VALUE = 1\n", nested="from ..cli import main\n")
        self.assertTrue(any(rel.endswith("mod.py") for rel, _detail in hits))

    def test_the_package_init_is_library_code(self):
        hits = self._with("VALUE = 1\n", init="from .cli import main\n")
        self.assertTrue(any(rel.endswith("__init__.py") for rel, _detail in hits))

    def test_an_entry_point_may_import_an_entry_point(self):
        self.assertEqual(self._with("VALUE = 1\n"), [])
        hits = _repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            "src/widget/cli.py": "import widget.server\n",
            "src/widget/server.py": "",
            ".importlinter": _contract("widget.lib", "widget.cli\n            widget.server"),
        })
        self.assertEqual(hits, [])

    def test_a_private_module_and_tests_are_outside_the_check(self):
        self.assertEqual(_repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            "src/widget/_cli_docs.py": "from widget.cli import app\n",
            "src/widget/cli.py": "",
            "tests/test_cli.py": "from widget.cli import main\n",
            ".importlinter": _contract("widget.lib", "widget.cli"),
        }), [])

    def test_silence_and_ignore_imports(self):
        self.assertEqual(self._with("from widget.cli import main  # nosemgrep: entrypoints-on-top  re-export\n"), [])
        hits = _repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "import widget.cli\n",
            "src/widget/cli.py": "",
            ".importlinter": _contract(
                "widget.lib", "widget.cli",
                "ignore_imports =\n            widget.lib -> widget.cli"),
        })
        self.assertEqual(hits, [])

    def _ignoring_a_submodule(self, line: str) -> list[tuple[str, str]]:
        return _repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": line,
            "src/widget/cli/__init__.py": "def main():\n    return 1\n",
            "src/widget/cli/fmt.py": "VALUE = 1\n",
            "src/widget/cli/run.py": "VALUE = 1\n",
            ".importlinter": _contract("widget.lib", "widget.cli",
                                       "ignore_imports =\n            widget.lib -> widget.cli.fmt"),
        })

    def test_ignoring_a_submodule_does_not_ignore_its_package(self):
        lines = ("import widget.cli\n", "from widget import cli\n", "from widget.cli import main\n",
                 "from .cli import main\n", "from widget.cli import fmt, main\n", "from widget.cli import run\n")
        missed = [line for line in lines if len(self._ignoring_a_submodule(line)) != 1]
        self.assertEqual(missed, [])

    def test_every_way_to_import_the_ignored_submodule_is_ignored(self):
        lines = ("import widget.cli.fmt\n", "from widget.cli import fmt\n", "from widget.cli.fmt import VALUE\n",
                 "from .cli import fmt\n", "from .cli.fmt import VALUE\n")
        reported = [line for line in lines if self._ignoring_a_submodule(line)]
        self.assertEqual(reported, [])

    def test_a_flat_layout_uses_the_root_package(self):
        self.assertEqual(_repo({
            "widget/__init__.py": "",
            "widget/lib.py": "VALUE = 1\n",
            "widget/cli.py": "",
            ".importlinter": _contract("widget.lib", "widget.cli"),
        }), [])
        hits = _repo({
            "widget/__init__.py": "",
            "widget/lib.py": "import widget.cli\n",
            "widget/cli.py": "",
            ".importlinter": _contract("widget.lib", "widget.cli"),
        })
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0][0].endswith("widget/lib.py"), hits)

    def test_importing_a_name_called_server_is_not_the_module(self):
        self.assertEqual(_repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "from widget.helpers import server\n",
            "src/widget/helpers.py": "def server():\n    return 1\n",
            "src/widget/cli.py": "",
            "src/widget/server.py": "",
            ".importlinter": _contract("widget.lib\n            widget.helpers",
                                       "widget.cli\n            widget.server"),
        }), [])

    def test_broken_importlinter_in_flat_layout_is_reported(self):
        hits = _repo({
            "widget/__init__.py": "",
            "widget/lib.py": "VALUE = 1\n",
            "widget/cli.py": "",
            ".importlinter": "[not-closed\n",
        })
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], ".importlinter")

    def test_layers_ghost_check_accepts_public_and_private_modules(self):
        with tempfile.TemporaryDirectory() as d:
            pkg_root = Path(d, "widget")
            pkg_root.mkdir()
            (pkg_root / "__init__.py").write_text("")
            pkg = entrypoints.Package("widget", pkg_root)
            pkg.public.add("widget.cli")
            pkg.private.add("widget._cli")
            parser = entrypoints._parser(
                "[importlinter:contract:entrypoints-on-top]\n"
                "name = entry points on top\n"
                "type = layers\n"
                "containers =\n"
                "    widget\n"
                "layers =\n"
                "    cli\n"
                "    _cli\n"
            )
            self.assertEqual(entrypoints._ghost_entry_problems(pkg, parser), [])

    def test_silence_comment_does_not_match_rule_id_prefix(self):
        for comment in ("# nosemgrep: entrypoints-on-top-extra", "# noqa: entrypoints-on-top.v2"):
            with self.subTest(comment):
                self.assertFalse(entrypoints.silenced([comment], "entrypoints-on-top", 1))
        self.assertTrue(entrypoints.silenced(["# nosemgrep: entrypoints-on-top"], "entrypoints-on-top", 1))

    def test_relative_parts_returns_none_for_non_positive_level(self):
        from pathlib import PurePosixPath

        self.assertIsNone(entrypoints._relative_parts(PurePosixPath("sub/mod.py"), 0, "other"))
        self.assertIsNone(entrypoints._relative_parts(PurePosixPath("sub/mod.py"), -1, "other"))
        self.assertEqual(entrypoints._relative_parts(PurePosixPath("sub/mod.py"), 1, "other"), ["sub", "other"])

    def test_selected_normalises_dotdot_and_ignores_root_escape(self):
        self.assertTrue(entrypoints._selected("pkg/mod.py", ["pkg/../pkg/mod.py"]))
        self.assertTrue(entrypoints._selected("pkg/mod.py", ["./a/../pkg"]))
        self.assertFalse(entrypoints._selected("pkg/mod.py", ["../outside/pkg"]))

    def test_a_nested_library_directory_named_like_an_entry_stem_is_still_scanned(self):
        hits = _repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            "src/widget/cli.py": "",
            "src/widget/server.py": "app = 1\n",
            "src/widget/core/__init__.py": "",
            "src/widget/core/cli/__init__.py": "",
            "src/widget/core/cli/mod.py": "from widget.cli import main\n",
            ".importlinter": _contract(
                "widget.lib\n            widget.core", "widget.cli\n            widget.server"),
        })
        self.assertTrue(any(rel.endswith("core/cli/mod.py") for rel, _detail in hits), hits)

    def test_ghost_entry_problems_keeps_ghosts_when_later_layer_fails_to_parse(self):
        hits = _repo({
            "src/widget/__init__.py": "",
            "src/widget/lib.py": "VALUE = 1\n",
            ".importlinter": (
                "[importlinter]\nroot_package = widget\n"
                "[importlinter:contract:entrypoints-on-top]\n"
                "type = layers\n"
                "containers = widget\n"
                "layers =\n"
                "    cli\n"
                "    a | b : c\n"
            ),
        })
        details = [detail for _rel, detail in hits]
        self.assertTrue(any("widget.cli" in d for d in details), details)
        self.assertTrue(any("mixes" in d for d in details), details)


class Silenced(unittest.TestCase):
    """The waiver comment the stdlib rules share."""

    def test_the_rule_id_may_follow_others_in_a_list(self):
        for comment in ("# noqa: E501, my-rule", "# nosemgrep: rule-a, my-rule", "# nosemgrep: a.b,c,my-rule reason"):
            with self.subTest(comment):
                self.assertTrue(entrypoints.silenced([comment], "my-rule", 1))

    def test_another_id_or_prose_after_one_is_not_it(self):
        for comment in ("# noqa: E501, my-rule-extra", "# nosemgrep: rule-a see my-rule", "# noqa: E501"):
            with self.subTest(comment):
                self.assertFalse(entrypoints.silenced([comment], "my-rule", 1))


class Selected(unittest.TestCase):
    def test_windows_style_backslashes_in_rel_match_filter(self):
        self.assertTrue(entrypoints._selected(r"suite-rules\entrypoints.py", ["suite-rules"]))
        self.assertTrue(entrypoints._selected(r"suite-rules\entrypoints.py", ["suite-rules/entrypoints.py"]))
        self.assertFalse(entrypoints._selected(r"other\entrypoints.py", ["suite-rules"]))


if __name__ == "__main__":
    unittest.main()
