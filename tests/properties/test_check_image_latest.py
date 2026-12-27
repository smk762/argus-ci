"""Properties of scripts/check_image_latest.py: on a tag-triggered workflow, only a final-release guard passes."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import load  # noqa: E402

il = load("scripts/check_image_latest.py", "check_image_latest")

ON_TAGS = 'on:\n  push:\n    tags: ["v*"]\njobs:\n  image:\n    steps:\n      - with:\n          tags: |\n'
FINAL = "needs.release-tag.outputs.final == 'true'"
NEWEST = "needs.release-tag.outputs.latest == 'true'"
ws = st.text(" \t", max_size=3)
# What goes inside `${{ }}`: no braces, commas or newlines, so the line splits into the fields it was built from.
inner = st.one_of(
    st.sampled_from([FINAL, NEWEST]), st.sampled_from(["true", "false", "'false'", "FALSE", "!contains(github.ref_name, '-')",
                                      "contains(github.ref_name, '-') == false", "'true' == needs.release-tag.outputs.final",
                                      "needs.release-tag.outputs.final == 'TRUE'", "needs.release-tag.outputs.final"]),
    st.text(st.characters(codec="utf-8", exclude_characters="{},\n\r", exclude_categories=["Cs", "Cc"]), max_size=40))
enables = st.one_of(st.builds(lambda a, x, b: f"${{{{{a}{x}{b}}}}}", ws, inner, ws),
                    st.sampled_from(["true", "false", "False", ""]))


def _passes_by_oracle(enable: str) -> bool:
    """An accepted expression, whitespace aside, or a constant false."""
    m = re.fullmatch(r"\$\{\{(.*)\}\}", enable.strip(), re.S)
    body = m.group(1) if m else enable
    if re.sub(r"\s+", "", body) in {re.sub(r"\s+", "", e) for e in (FINAL, NEWEST)}:
        return True
    return body.strip().strip("'\"").lower() == "false"


class Judge(unittest.TestCase):
    @given(enables, st.sampled_from(['{}', '"{}"', "'{}'"]))
    def test_on_tags_only_the_accepted_guard_or_false_passes(self, enable: str, quoting: str) -> None:
        spec = quoting.format(f"type=raw,value=latest,enable={enable}")
        found = il.problems(ON_TAGS + f"            {spec}\n")
        self.assertEqual(bool(found), not _passes_by_oracle(enable), enable)

    @given(st.one_of(st.none(), enables), st.booleans())
    def test_passes_exactly_when_accepted_or_false(self, enable: str | None, on_tags: bool) -> None:
        if on_tags:
            expected = bool(enable) and (il._accepted(enable) or il._constant(enable) is False)
            self.assertEqual(il._judge(enable, on_tags) is None, expected, enable)
        else:  # no tag trigger: nothing can move the tag on a pre-release, so only a dash-only guard is named
            dash = bool(enable) and not il._accepted(enable) and il._dash_only(enable)
            self.assertEqual(il._judge(enable, on_tags), "dash" if dash else None, enable)

    @given(ws, ws, ws, ws, ws, ws, st.sampled_from(["", "  - ", '  - "', "  - '"]))
    @example(" ", " ", " ", " ", " ", " ", '  - "')  # a YAML-quoted list item: its closing quote is not the guard's
    def test_whitespace_and_quote_variants_of_the_accepted_line_pass(self, a, b, c, d, e, f, item: str) -> None:
        expr = f"${{{{{a}needs.release-tag.outputs.final{b}=={c}'true'{d}}}}}"
        self.assertTrue(il._accepted(f"{e}{expr}{f}"))
        line = f"type{a}={b}raw{c},{d}value={e}latest{f},enable={a}{expr}"
        if item.endswith('"'):
            line += '"'
        elif item.endswith("'"):
            line = line.replace("'", "''") + "'"
        self.assertEqual(il.problems(ON_TAGS + f"          {item}{line}\n"), [], line)


keys = st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True)
plain = st.text(st.characters(codec="utf-8", exclude_characters=",{}=\n\r", exclude_categories=["Cs", "Cc"]),
                max_size=15).map(str.strip)
expr = st.builds(lambda x, y: f"${{{{ {x}, {y} }}}}", plain, plain)
values = st.lists(st.one_of(plain, expr), min_size=1, max_size=3).map("".join).map(str.strip)


class Fields(unittest.TestCase):
    @given(st.dictionaries(keys, values, min_size=1, max_size=5))
    @example({"type": "raw", "enable": "${{ contains(a, b), c }}"})
    def test_round_trips_key_value_lists(self, fields: dict[str, str]) -> None:
        spec = ",".join(f"{k}={v}" for k, v in fields.items())
        self.assertEqual(il._fields(spec), fields, spec)


if __name__ == "__main__":
    unittest.main()
