"""compose-loopback: the spellings a line reader skips, and the loopback addresses that pass.

The fixtures prove the catalogue rule. These tests cover the loader and the file walk.
"""
import copy
import pickle
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import yaml  # noqa: E402

import compose_ports  # noqa: E402


class Loader(unittest.TestCase):
    def test_pyyaml_reads_a_small_unquoted_port_as_a_sexagesimal_int(self):
        # 3:3 is 3*60+3. 8080:80 is not: a sexagesimal field only goes to 59, so that one stays text.
        self.assertEqual(yaml.safe_load("3:3"), 3 * 60 + 3)
        self.assertEqual(yaml.safe_load("8080:80"), "8080:80")

    def test_an_unquoted_host_port_stays_a_mapping(self):
        loaded = compose_ports.load_compose("ports:\n  - 8080:80\n  - 127.0.0.1:4:4\n  - 3:3\n")
        self.assertEqual(loaded["ports"], ["8080:80", "127.0.0.1:4:4", "3:3"])

    def test_a_merged_anchor_keeps_the_published_port(self):
        text = "x: &base\n  ports:\n    - \"0.0.0.0:1:1\"\nservices:\n  api:\n    <<: *base\n    image: api\n"
        loaded = compose_ports.load_compose(text)
        self.assertEqual(loaded["services"]["api"]["ports"], ["0.0.0.0:1:1"])

    def test_quoted_scalars_under_compose_tags_stay_strings(self):
        text = 'a: !override "22"\nb: !override "8080:80"\nc: !reset ""\nd: !override 22\n'
        loaded = compose_ports.load_compose(text)
        self.assertEqual(loaded["a"], "22")
        self.assertIsInstance(loaded["a"], str)
        self.assertEqual(loaded["b"], "8080:80")
        self.assertIsInstance(loaded["b"], str)
        self.assertEqual(loaded["c"], "")
        self.assertIsInstance(loaded["c"], str)
        self.assertEqual(loaded["d"], 22)
        self.assertIsInstance(loaded["d"], int)

    def test_a_loaded_document_survives_copy_and_pickle_with_its_lines(self):
        loaded = compose_ports.load_compose("services:\n  api:\n    ports:\n      - \"0.0.0.0:1:1\"\n      - 8107\n")
        for rebuild in (copy.copy, copy.deepcopy, lambda value: pickle.loads(pickle.dumps(value))):
            for value in loaded["services"]["api"]["ports"]:
                again = rebuild(value)
                self.assertIs(type(again), type(value))
                self.assertEqual(again, value)
                self.assertEqual(again.line, value.line)
        again = copy.deepcopy(loaded)
        self.assertEqual(again, loaded)
        self.assertEqual([port.line for port in again["services"]["api"]["ports"]], [4, 5])
        self.assertEqual(again["services"]["api"]["ports"].line, loaded["services"]["api"]["ports"].line)


class Interpolation(unittest.TestCase):
    def test_an_unset_variable_uses_its_default(self):
        self.assertEqual(compose_ports.interpolate("${BIND:-127.0.0.1}"), "127.0.0.1")
        self.assertEqual(compose_ports.interpolate("${BIND-::1}"), "::1")
        self.assertEqual(compose_ports.interpolate("${A:-${B:-localhost}}"), "localhost")
        self.assertEqual(compose_ports.interpolate("$${BIND}"), "${BIND}")

    def test_a_required_variable_is_unreadable(self):
        self.assertIsNone(compose_ports.interpolate("${BIND:?set it}"))
        # Unset and without a default, compose substitutes nothing. The port then has no host address.
        self.assertEqual(compose_ports.interpolate("${BIND}"), "")
        self.assertEqual(compose_ports.interpolate("${BIND:+0.0.0.0}"), "")


class Scan(unittest.TestCase):
    def hits(self, files: dict[str, str], *, exclude: tuple[str, ...] = ()) -> list[tuple[str, str]]:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name, text in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            return [(rel, detail) for rel, _line, detail in
                    compose_ports.scan(root, [], exclude, "compose-loopback")]

    def test_a_merged_wide_bind_is_reported_on_the_service(self):
        text = (
            "x: &base\n  image: api\n  ports:\n    - \"0.0.0.0:1:1\"\n"
            "services:\n  api:\n    <<: *base\n"
        )
        hits = self.hits({"compose.yaml": text})
        self.assertEqual(len(hits), 1)
        self.assertIn("api:", hits[0][1])
        self.assertIn("0.0.0.0", hits[0][1])

    def test_a_workflow_and_a_test_fixture_are_not_compose_files_here(self):
        bad = "services:\n  api:\n    ports:\n      - \"0.0.0.0:1:1\"\n    network_mode: host\n"
        hits = self.hits({
            ".github/workflows/compose.yml": bad,
            "tests/compose.yaml": bad,
            "notes.yml": bad,
        }, exclude=("tests",))
        self.assertEqual(hits, [])

    def test_a_compose_file_that_does_not_parse_fails_closed(self):
        hits = self.hits({"compose.yaml": "services: [\n"})
        self.assertEqual(len(hits), 1)
        self.assertIn("cannot read", hits[0][1])

    def test_compose_merge_tags_are_read_and_other_tags_fail_closed(self):
        reset = "services:\n  api:\n    deploy: !reset {}\n    ports:\n      - \"127.0.0.1:1:1\"\n"
        override = "services:\n  api:\n    ports: !override [\"0.0.0.0:1:1\"]\n"
        other = "services:\n  api:\n    ports: !unknown [\"127.0.0.1:1:1\"]\n"
        self.assertEqual(self.hits({"compose.yaml": reset}), [])
        self.assertIn("0.0.0.0", self.hits({"compose.yaml": override})[0][1])
        self.assertIn("cannot read", self.hits({"compose.yaml": other})[0][1])

    def test_ephemeral_on_loopback_passes_and_a_bare_port_does_not(self):
        good = "services:\n  api:\n    ports:\n      - \"127.0.0.1::80\"\n"
        bad = "services:\n  api:\n    ports:\n      - 8107\n"
        self.assertEqual(self.hits({"compose.yaml": good}), [])
        self.assertIn("ephemeral", self.hits({"compose.yaml": bad})[0][1])

    def test_reversed_port_ranges_are_rejected(self):
        self.assertIsNone(compose_ports.parse_short("127.0.0.1:8080-8000:80"))
        self.assertEqual(compose_ports.parse_short("127.0.0.1:8000-8080:80"), ("127.0.0.1", "8000-8080", "80"))
        hits = self.hits({"compose.yaml": 'services:\n  api:\n    ports:\n      - "127.0.0.1:8080-8000:80"\n'})
        self.assertEqual(len(hits), 1)
        self.assertIn("unreadable", hits[0][1])

    def test_symlinked_compose_files_and_dirs_outside_root_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            outside_file = parent / "secret-compose.yml"
            outside_file.write_text('services:\n  api:\n    ports:\n      - "0.0.0.0:80:80"\n')
            outside_dir = parent / "outside"
            outside_dir.mkdir()
            (outside_dir / "compose.yml").write_text('services:\n  api:\n    ports:\n      - "0.0.0.0:81:81"\n')
            root = parent / "repo"
            root.mkdir()
            (root / "compose.yml").symlink_to(outside_file)
            (root / "linked").symlink_to(outside_dir)
            self.assertEqual(compose_ports.scan(root, [], (), "compose-loopback"), [])

    def test_marked_scalars_can_be_copied_and_pickled(self):
        import copy
        import pickle

        mi = compose_ports.MarkedInt(8080, 12)
        for rebuilt in (copy.copy(mi), copy.deepcopy(mi), pickle.loads(pickle.dumps(mi))):
            self.assertIsInstance(rebuilt, compose_ports.MarkedInt)
            self.assertEqual(int(rebuilt), 8080)
            self.assertEqual(rebuilt.line, 12)

        ms = compose_ports.MarkedStr("8080:80", 7)
        for rebuilt in (copy.copy(ms), copy.deepcopy(ms), pickle.loads(pickle.dumps(ms))):
            self.assertIsInstance(rebuilt, compose_ports.MarkedStr)
            self.assertEqual(str(rebuilt), "8080:80")
            self.assertEqual(rebuilt.line, 7)


    def test_silence_regex_does_not_match_hyphenated_prefix(self):
        for comment, waived in (("# nosemgrep: compose-loopback reason", True),
                                ("# nosemgrep: compose-loopback-extra reason", False),
                                ("# nosemgrep: compose-loopback.sub reason", False)):
            self.assertIs(compose_ports.silenced([comment], "compose-loopback", 1), waived, comment)


if __name__ == "__main__":
    unittest.main()
