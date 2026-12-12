"""Properties of adr/check.py: an accepted ADR may change only `status` and `superseded-by`, and its front-matter
scalars read as PyYAML reads them."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import yaml
from hypothesis import assume, example, given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import load  # noqa: E402

check = load("adr/check.py", "adr_check")

PATH = "docs/adr/0003-use-a-thing.md"
one_line = st.text(st.characters(codec="utf-8", exclude_categories=["Cs", "Cc"]), max_size=30)
body_text = st.text(st.characters(codec="utf-8", exclude_categories=["Cs"]), max_size=200)
numbers = st.lists(st.integers(1, 20).map(str), max_size=3).map(lambda ns: f"[{', '.join(ns)}]")


@st.composite
def adrs(draw) -> tuple[list[str], str]:
    """(front matter lines, body) of an accepted ADR."""
    lines = [f"status: accepted{draw(st.sampled_from(['', '  # accepted, or superseded']))}",
             f"date: {draw(st.dates()).isoformat()}",
             f"deciders: [{draw(st.sampled_from(['smk', 'smk, a bot', '"a, b"']))}]",
             f"supersedes: {draw(numbers)}", f"superseded-by: {draw(numbers)}", "tags: [ci]"]
    lines = draw(st.permutations(lines))
    return lines, f"\n# 0003. Use a thing\n\n{draw(body_text)}\n"


def text(lines: list[str], body: str) -> str:
    return "---\n" + "\n".join(lines) + "\n---" + body


def mutable(line: str) -> bool:
    return line.partition(":")[0].strip() in check.MUTABLE


class Immutable(unittest.TestCase):
    @given(adrs(), st.sampled_from(["accepted", "superseded", "deprecated", "superseded  # by 0007"]),
           st.one_of(st.none(), numbers), st.booleans())
    def test_status_and_superseded_by_may_change(self, adr, status: str, by: str | None, drop_by: bool) -> None:
        lines, body = adr
        new = []
        for line in lines:
            key = line.partition(":")[0]
            if key == "status":
                new.append(f"status: {status}")
            elif key == "superseded-by":
                if not drop_by:
                    new.append(f"superseded-by: {by}" if by is not None else line)
            else:
                new.append(line)
        self.assertEqual(check.immutable({PATH: text(lines, body)}, {PATH: text(new, body)}), [])

    @given(adrs(), st.data())
    @example((["status: accepted", "date: 2024-01-01", "deciders: [smk]", "supersedes: []", "superseded-by: []",
               "tags: [ci]"], "\n# 0003. Use a thing\n\nx\n"), None)
    def test_any_other_change_is_exactly_one_error(self, adr, data) -> None:
        lines, body = adr
        new_lines, new_body = list(lines), body
        if data is None or data.draw(st.booleans()):
            if data is None:
                new_body = body + " "
            else:
                new_body = data.draw(body_text.map(lambda b: f"\n# 0003. Use a thing\n\n{b}\n"))
        else:
            fixed = [i for i, line in enumerate(lines) if not mutable(line)]
            i = data.draw(st.sampled_from(fixed))
            new_lines[i] = lines[i] + data.draw(one_line.filter(bool))
        assume((new_lines, new_body) != (lines, body))
        errors = check.immutable({PATH: text(lines, body)}, {PATH: text(new_lines, new_body)})
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("changed beyond", errors[0])

    @given(st.text(max_size=300))
    def test_parse_never_raises(self, raw: str) -> None:
        check.parse(PATH, raw)
        check.parse(PATH, "---\n" + raw)


# Scalars the front matter holds: a plain word, or anything quoted.
printable = st.text(st.characters(codec="utf-8", categories=["L", "N", "P", "S", "Zs"]), max_size=20)


def single(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def double(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


plain_word = st.from_regex(r"[A-Za-z][A-Za-z0-9_.-]{0,10}", fullmatch=True)
quoted = st.one_of(printable.map(single), st.text(st.characters(codec="utf-8", categories=["L", "N", "P", "S", "Zs"],
                                                                include_characters="\n\t"), max_size=20).map(double))
scalars = st.one_of(quoted, plain_word)


class Scalars(unittest.TestCase):
    @given(scalars, st.sampled_from(["", "  # a comment"]))
    @example("'Don''t #1'", "  # a comment")
    @example('"a \\"b\\" #c"', "")
    def test_value_agrees_with_pyyaml(self, raw: str, comment: str) -> None:
        want = yaml.safe_load(f"k: {raw}{comment}")["k"]
        assume(isinstance(want, str))  # `yes`, `1.0`: PyYAML resolves a plain word to a bool or a number
        self.assertEqual(check._value(raw + comment), want)
        self.assertEqual(check._scalar(raw), want)

    @given(st.lists(scalars, max_size=4), st.sampled_from([", ", ",", " , "]), st.sampled_from(["", "  # c"]))
    def test_flow_list_agrees_with_pyyaml(self, items: list[str], sep: str, comment: str) -> None:
        raw = "[" + sep.join(items) + "]"
        want = yaml.safe_load(f"k: {raw}{comment}")["k"]
        assume(all(isinstance(w, str) for w in want))
        self.assertEqual(check._value(raw + comment), want, raw)


if __name__ == "__main__":
    unittest.main()
