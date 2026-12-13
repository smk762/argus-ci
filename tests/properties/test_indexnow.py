"""Properties of .github/actions/indexnow/indexnow.py, with `html.parser` as the second implementation of `noindex`."""
from __future__ import annotations

import html
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

from hypothesis import example, given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import load  # noqa: E402

ix = load(".github/actions/indexnow/indexnow.py", "indexnow")


class _Robots(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.noindex = False

    def handle_starttag(self, tag, attrs):  # noqa: ANN001 - HTMLParser's signature
        a = {k: v or "" for k, v in attrs}
        if tag == "meta" and a.get("name", "").strip().lower() == "robots":
            self.noindex |= bool(set(re.split(r"[\s,]+", a.get("content", "").lower())) & {"noindex", "none"})

    handle_startendtag = handle_starttag


def oracle(page: str) -> bool:
    p = _Robots()
    p.feed(page)
    p.close()
    return p.noindex


def _case(s: str, flips: list[bool]) -> str:
    return "".join(c.upper() if f else c for c, f in zip(s, flips + [False] * len(s)))


directives = st.sampled_from(["noindex", "none", "nofollow", "index", "follow", "noarchive", "max-snippet:50"])
content = st.builds(lambda ds, sep, flips: _case(sep.join(ds), flips),
                    st.lists(directives, min_size=1, max_size=3), st.sampled_from([",", ", ", " ", " , "]),
                    st.lists(st.booleans(), max_size=20))
# Other attributes, whose values may hold `>`, quotes of the other kind, or an entity.
extra_value = st.text(st.characters(codec="utf-8", categories=["L", "N", "P", "S"], include_characters=" "),
                      max_size=10)


def attribute(name: str, value: str, quoting: str, entity: bool) -> str:
    if entity:
        value = "".join(f"&#{ord(c)};" if c.isalpha() else c for c in value)
    if quoting == "" and value and not re.search(r"""[\s"'=<>`&]""", value):
        return f"{name}={value}"
    if quoting == "'" and "'" not in value:
        return f"{name}='{value}'"
    return f'{name}="{html.escape(value, quote=True)}"'


@st.composite
def meta_tags(draw) -> str:
    attrs = [("name", draw(st.sampled_from(["robots", "ROBOTS", "Robots", " robots ", "googlebot", "viewport"]))),
             ("content", draw(content))]
    attrs += [(n, draw(extra_value)) for n in draw(st.lists(st.sampled_from(["data-x", "id", "lang", "class"]),
                                                             unique=True, max_size=2))]
    attrs = draw(st.permutations(attrs))
    parts = [attribute(n, v, draw(st.sampled_from(['"', "'", ""])), draw(st.booleans())) for n, v in attrs]
    sep = draw(st.sampled_from([" ", "  ", "\n", "\t"]))
    return f"<{draw(st.sampled_from(['meta', 'META', 'Meta']))} {sep.join(parts)}{draw(st.sampled_from(['', ' /', '/']))}>"


class Noindex(unittest.TestCase):
    @given(st.lists(meta_tags(), min_size=1, max_size=3))
    @example(['<meta data-x="a>b" name="robots" content="noindex">'])  # a quoted `>` ended the tag early
    @example(["<meta name=robots title=don't content=noindex>"])  # an apostrophe mid-value opens no quote
    def test_agrees_with_html_parser(self, tags: list[str]) -> None:
        page = "<!doctype html><html><head>" + "".join(tags) + "</head><body></body></html>"
        self.assertEqual(ix.noindex(page), oracle(page), page)

    @given(st.text())
    def test_never_raises(self, page: str) -> None:
        ix.noindex(page)


segment = st.from_regex(r"[a-z0-9][a-z0-9._-]{0,8}", fullmatch=True).filter(lambda s: not s.endswith(".html"))
SITE = "https://demo.example.dev"


class PageUrl(unittest.TestCase):
    @given(st.lists(segment, max_size=3), st.one_of(st.just("index.html"), segment.map(lambda s: s + ".html")))
    def test_maps_a_path_as_pages_serves_it(self, dirs: list[str], name: str) -> None:
        rel = PurePosixPath(*dirs, name)
        url = ix.page_url(Path(rel), SITE)
        self.assertTrue(url.startswith(SITE + "/"))
        path = url.removeprefix(SITE)
        if name == "index.html":
            self.assertEqual(path, "/" + "".join(d + "/" for d in dirs))
        else:
            self.assertEqual(path, "/" + str(rel)[: -len(".html")])
            self.assertFalse(path.endswith((".html", "/")))


if __name__ == "__main__":
    unittest.main()
