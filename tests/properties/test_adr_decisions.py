"""Properties of adr/decisions.py: its block-YAML reader agrees with PyYAML, a new compose service or port always
triggers, and the verdict passes exactly when the PR records its decision."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import yaml
from hypothesis import assume, example, given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import load  # noqa: E402

dec = load("adr/decisions.py", "adr_decisions")

# Strings PyYAML writes on one line, plain or quoted: quotes, `#`, `:`, `-`, brackets and spaces included. Only the
# ASCII space: YAML's whitespace is space and tab, and the reader's str.strip() would also take a no-break space.
scalar = st.text(st.characters(codec="utf-8", categories=["L", "N", "P", "S"], include_characters=" "), max_size=12)
key = scalar.filter(lambda s: s.strip() == s and s)


def _mapping(children):
    return st.dictionaries(key, children, min_size=1, max_size=4)


def _lists(children):
    """A list of scalars and of mapping items (`- a: 1`), whose values nest like any mapping's. Never a list
    directly in a list (`- - a`): the reader doesn't follow one."""
    return st.lists(st.one_of(scalar, st.dictionaries(key, children, min_size=1, max_size=3)), max_size=4)


values = st.recursive(st.one_of(scalar, _lists(scalar)), lambda inner: st.one_of(_mapping(inner), _lists(inner)),
                      max_leaves=12)
documents = _mapping(values)


def show(value) -> str:
    """A value nested in a mapping item, on one line, as yaml_entries writes it."""
    if isinstance(value, dict):
        return "{" + pairs(value) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(show(v) for v in value) + "]"
    return value


def pairs(mapping: dict) -> str:
    return ", ".join(sorted(f"{k}: {show(v)}".rstrip() for k, v in mapping.items()))


def entries(node, path=()) -> tuple[set, set]:
    """yaml_entries's answer, read off the loaded document. A mapping item's keys sit at the list's own path, and
    what is nested below them is walked as it is anywhere else."""
    keys, items = set(), set()
    if isinstance(node, dict):
        for k, v in node.items():
            keys.add((*path, k))
            sub_keys, sub_items = entries(v, (*path, k))
            keys |= sub_keys
            items |= sub_items
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, dict):
                sub_keys, sub_items = entries(item, path)
                keys |= sub_keys
                items |= sub_items
                items.add((path, pairs(item)))
            elif isinstance(item, list):
                sub_keys, sub_items = entries(item, path)
                keys |= sub_keys
                items |= sub_items
            else:
                try:
                    hash(item)
                    val = item
                except TypeError:
                    val = json.dumps(item, sort_keys=True, default=repr)
                items.add((path, val))
    return keys, items


def commented(text: str, marks: list[int]) -> str:
    """*text* with `# ...` comments: after a line (mark 1), or on a line of their own before it (mark 2)."""
    out = []
    for i, line in enumerate(text.split("\n")):
        mark = marks[i % len(marks)] if marks else 0
        if mark == 2 and line.strip():
            out.append(" " * (len(line) - len(line.lstrip())) + "# a comment: with 'quotes' and - dashes")
        out.append(line + ("  # it's: a comment" if mark == 1 and line.strip() else ""))
    return "\n".join(out)


class YamlEntries(unittest.TestCase):
    @given(documents, st.lists(st.integers(0, 2), max_size=8))
    @example({":0": ""}, [])  # plain keys with `:` or `#` in them, and a quoted key's `''`, were not read as keys
    @example({"a#b": {"c:d": ["x"]}}, [1])
    @example({"'a": "x"}, [2])
    @example({"0": [{'0{"': ""}]}, [1])  # the `"` in a plain `0{"` or `0,"` opened a quote, so the comment stayed
    @example({"0": ['0,"']}, [1])
    @example({"0": [{"a": {"b": "c"}}]}, [])  # a key nested in a mapping item, and the value it holds
    @example({"0": [{"a": ["x", {"b": {"c": ["y"]}, "d": ""}], "e": "f"}]}, [1, 2])
    def test_key_paths_and_items_agree_with_pyyaml(self, doc: dict, marks: list[int]) -> None:
        text = yaml.safe_dump(doc, default_flow_style=False, allow_unicode=True, width=10_000, sort_keys=False)
        loaded = yaml.safe_load(text)
        assume(loaded == doc)  # PyYAML reads back what it wrote
        self.assertEqual(dec.yaml_entries(commented(text, marks)), entries(loaded), text)

    @given(st.text())
    def test_never_raises(self, text: str) -> None:
        dec.yaml_entries(text)
        dec._strip_comment(text)
        dec._flow_items(text)
        dec._unquote(text)
        dec.compose("docker-compose.yml", text, text + "\n")
        dec.compose("docker-compose.yml", None, text)


services = st.dictionaries(
    st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True),
    st.lists(st.from_regex(r"(127\.0\.0\.1:)?[0-9]{1,5}:[0-9]{1,5}(/udp)?", fullmatch=True), max_size=3, unique=True),
    max_size=3)


def compose_text(svcs: dict[str, list[str]]) -> str:
    return yaml.safe_dump({"services": {name: ({"image": "x", "ports": ports} if ports else {"image": "x"})
                                        for name, ports in svcs.items()}}, default_flow_style=False)


class Compose(unittest.TestCase):
    @given(services, st.data())
    def test_a_new_service_or_port_triggers(self, svcs: dict[str, list[str]], data) -> None:
        new = {name: list(ports) for name, ports in svcs.items()}
        if not svcs or data.draw(st.booleans()):
            name = data.draw(st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True).filter(lambda n: n not in svcs))
            new[name] = data.draw(st.lists(st.from_regex(r"[0-9]{1,5}:[0-9]{1,5}", fullmatch=True), max_size=2))
            want = f"adds compose service `{name}`"
        else:
            name = data.draw(st.sampled_from(sorted(svcs)))
            port = data.draw(st.from_regex(r"[0-9]{1,5}:[0-9]{1,5}", fullmatch=True).filter(
                lambda p: p not in svcs[name]))
            new[name].insert(data.draw(st.integers(0, len(new[name]))), port)
            want = f"adds port `{port}` to service `{name}`"
        got = dec.compose("docker-compose.yml", compose_text(svcs), compose_text(new))
        self.assertIn(f"docker-compose.yml: {want}", got)
        for port in set(new[name]) - set(svcs.get(name, [])):  # a new service's ports too
            self.assertIn(f"docker-compose.yml: adds port `{port}` to service `{name}`", got)

    @given(services)
    def test_an_unchanged_file_never_triggers(self, svcs: dict[str, list[str]]) -> None:
        self.assertEqual(dec.compose("compose.yaml", compose_text(svcs), compose_text(svcs)), [])


# A major number of any length, leading zeros included: a short run of digits, repeated (up to 7,200 digits).
majors = st.builds(lambda digits, times: digits * times, st.text("0123456789", min_size=1, max_size=6),
                   st.integers(1, 1200))
versions = st.builds(lambda lead, major, rest: lead + major + rest, st.sampled_from(["", "v", " ", " v"]), majors,
                     st.sampled_from(["", ".0", ".12.3", "-rc1", " beta"]))


def magnitude(major: str) -> tuple[int, str]:
    """Orders digit strings as the numbers they spell, without converting them: by length, then by text."""
    digits = major.lstrip("0") or "0"
    return len(digits), digits


def schema(version: object) -> str:
    return json.dumps({"properties": {"schema_version": {"const": version}}})


class WireSchema(unittest.TestCase):
    @given(st.sampled_from(["", "v", " ", " v"]), majors, majors, st.sampled_from(["", ".0", ".12.3", "-rc1"]))
    @example("", "1", "9" * 4301, "")  # a major of more than 4300 digits raised ValueError instead of comparing
    @example("v", "0" * 5000 + "2", "2", ".0")
    def test_a_major_that_goes_up_triggers_and_no_other_change_does(self, lead, old, new, rest) -> None:
        self.assertEqual(dec._major(lead + old + rest) == dec._major(lead + new + rest),
                         magnitude(old) == magnitude(new))
        got = dec.wire_schema("wire.schema.json", schema(lead + old + rest), schema(lead + new + rest))
        if magnitude(new) > magnitude(old):
            self.assertEqual(got, [f"wire.schema.json: `schema_version` major version "
                                   f"{lead + old + rest} -> {lead + new + rest}"])
        else:
            self.assertEqual(got, [])

    @given(st.text(), st.text())
    @example(schema("1"), schema("9" * 4301))
    def test_never_raises(self, old: str, new: str) -> None:
        dec.wire_schema("wire.schema.json", old, new)
        dec.verdict([("schema/wire.schema.json", old, new)], "")

    @given(st.one_of(versions, st.text(max_size=20)), st.one_of(versions, st.text(max_size=20)))
    def test_never_raises_on_generated_versions(self, old: str, new: str) -> None:
        dec._major(old)
        dec.wire_schema("wire.schema.json", schema(old), schema(new))


TRIGGER = ("compose.yaml", "services:\n  a:\n    image: x\n", "services:\n  a:\n    image: x\n  b:\n    image: y\n")
QUIET = ("README.md", "a\n", "b\n")
filler = st.text("xyz .,:\n", max_size=30)  # can't spell `ADR-NNNN` or `no-adr:`


class Verdict(unittest.TestCase):
    @given(hit=st.booleans(), adr=st.sampled_from(["none", "added", "edited"]), cites=st.booleans(),
           no_adr=st.sampled_from(["", "no-adr: a refactor", "  no-adr:   tests only", "no-adr:", "no-adr:   "]),
           parts=st.lists(filler, min_size=3, max_size=3))
    @example(hit=True, adr="none", cites=False, no_adr="no-adr:", parts=["", "", ":"])  # took the next line as reason
    def test_passes_exactly_when_the_decision_is_recorded(self, hit, adr, cites, no_adr, parts) -> None:
        changes = [TRIGGER if hit else QUIET]
        adr_path = "docs/adr/0004-a-decision.md"
        if adr == "added":
            changes.append((adr_path, None, "# 0004. A decision\n"))
        elif adr == "edited":
            changes.append((adr_path, "# 0004. Old\n", "# 0004. A decision\n"))
        body = parts[0] + (" ADR-0012 " if cites else "") + parts[1] + (f"\n{no_adr}\n" if no_adr else "") + parts[2]
        has_reason = no_adr.partition(":")[2].strip() != ""
        ok, triggers, _ = dec.verdict(changes, body)
        self.assertEqual(bool(triggers), hit)
        self.assertEqual(ok, not hit or adr == "added" or cites or has_reason, body)

    @given(st.text(), st.text())
    def test_never_raises(self, body: str, compose: str) -> None:
        dec.verdict([("docker-compose.yml", None, compose), ("SUITE.md", compose, body)], body)

    def test_entries_handles_nested_lists(self) -> None:
        keys, items = entries({"a": [[1, 2], ["x"]]})
        self.assertEqual(keys, {("a",)})
        self.assertEqual(items, {(("a",), 1), (("a",), 2), (("a",), "x")})


if __name__ == "__main__":
    unittest.main()
