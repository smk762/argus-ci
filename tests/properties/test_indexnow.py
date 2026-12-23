"""Properties of .github/actions/indexnow/indexnow.py, with `html.parser` as the second implementation of `noindex`."""
from __future__ import annotations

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


ROBOTS = {"robots", "googlebot", "bingbot", "msnbot", "yandex", "yandexbot", "seznambot", "naverbot", "yeti"}


class _Robots(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.noindex = False

    def handle_starttag(self, tag, attrs):  # noqa: ANN001 - HTMLParser's signature
        a = {k: v or "" for k, v in attrs}
        if tag == "meta" and a.get("name", "").strip().lower() in ROBOTS:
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


def _encode(value: str, *, entity: bool, quote: str) -> str:
    out: list[str] = []
    for c in value:
        if c == "&":
            out.append("&amp;")
        elif c == quote:
            out.append("&quot;" if quote == '"' else "&#x27;")
        elif entity and c.isalpha():
            out.append(f"&#{ord(c)};")
        else:
            out.append(c)
    return "".join(out)


def attribute(name: str, value: str, quoting: str, entity: bool) -> str:
    if not entity and quoting == "" and value and not re.search(r"""[\s"'=<>`&]""", value):
        return f"{name}={value}"
    if quoting == "'" and "'" not in value:
        return f"{name}='{_encode(value, entity=entity, quote=quoting)}'"
    return f'{name}="{_encode(value, entity=entity, quote=chr(34))}"'


@st.composite
def meta_tags(draw) -> str:
    attrs = [("name", draw(st.sampled_from(["robots", "ROBOTS", "Robots", " robots ", "googlebot", "BingBot", "viewport"]))),
             ("content", draw(content))]
    attrs += [(n, draw(extra_value)) for n in draw(st.lists(st.sampled_from(["data-x", "id", "lang", "class"]),
                                                             unique=True, max_size=2))]
    attrs = draw(st.permutations(attrs))
    parts = [attribute(n, v, draw(st.sampled_from(['"', "'", ""])), draw(st.booleans())) for n, v in attrs]
    sep = draw(st.sampled_from([" ", "  ", "\n", "\t"]))
    close = draw(st.sampled_from(["", " /"]) if parts[-1][-1] not in ('"', "'") else st.sampled_from(["", " /", "/"]))
    return f"<{draw(st.sampled_from(['meta', 'META', 'Meta']))} {sep.join(parts)}{close}>"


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


class _Attrs(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.attrs: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):  # noqa: ANN001 - HTMLParser's signature
        self.attrs = {k: v or "" for k, v in attrs}

    handle_startendtag = handle_starttag


def _parse_attrs(tag: str) -> dict[str, str]:
    p = _Attrs()
    p.feed(tag)
    p.close()
    return p.attrs


class Generator(unittest.TestCase):
    def test_double_quoted_entity_encoded_attribute_round_trips(self) -> None:
        rendered = attribute("content", "noindex", '"', entity=True)
        self.assertEqual(_parse_attrs(f"<meta {rendered}>").get("content"), "noindex", rendered)

    def test_single_quoted_ampersand_round_trips(self) -> None:
        raw = "&amp;&#65;&lt"
        rendered = attribute("data-x", raw, "'", entity=False)
        self.assertEqual(_parse_attrs(f"<meta {rendered}>").get("data-x"), raw, rendered)

    @given(meta_tags())
    def test_meta_tags_never_glues_slash_to_unquoted_last_attribute(self, tag: str) -> None:
        if tag.endswith("/>"):
            self.assertIn(tag[-3], ('"', "'", " ", "\t", "\n"), tag)


if __name__ == "__main__":
    unittest.main()
