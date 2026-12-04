"""python3 .github/actions/indexnow/test_indexnow.py (run by self-check.yml)"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import indexnow  # noqa: E402

SITE = "https://demo.example.dev"
PAGE = "<!doctype html><html><head>{}</head><body></body></html>"


class Urls(unittest.TestCase):
    def build(self, files: dict[str, str]) -> list[str]:
        root = Path(tempfile.mkdtemp())
        for name, html in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(html)
        return indexnow.urls(root, SITE + "/")

    def test_maps_paths_as_pages_serves_them(self):
        got = self.build({"index.html": PAGE.format(""), "docs/index.html": PAGE.format(""), "docs/a.html": PAGE.format("")})
        self.assertEqual(got, [f"{SITE}/", f"{SITE}/docs/", f"{SITE}/docs/a"])

    def test_skips_404_framework_dirs_fragments_and_noindex(self):
        got = self.build({
            "404.html": PAGE.format(""),
            "_next/x/index.html": PAGE.format(""),
            "strip.html": "<div>fragment</div>",
            "hidden/index.html": PAGE.format('<meta name="robots" content="noindex,follow">'),
            "index.html": PAGE.format(""),
        })
        self.assertEqual(got, [f"{SITE}/"])

    def test_uses_a_same_host_canonical_and_drops_a_foreign_one(self):
        got = self.build({
            "a.html": PAGE.format(f'<link rel="canonical" href="{SITE}/b/">'),
            "b/index.html": PAGE.format(f'<link rel="canonical" href="{SITE}/b/">'),
            "c.html": PAGE.format('<link rel="canonical" href="https://elsewhere.dev/c">'),
        })
        self.assertEqual(got, [f"{SITE}/b/"])

    def test_resolves_relative_and_scheme_relative_canonicals(self):
        got = self.build({
            "a.html": PAGE.format('<link rel="canonical" href="/guide/">'),
            "docs/b.html": PAGE.format('<link rel="canonical" href="c?x=1&amp;y=2">'),
            "d.html": PAGE.format('<link rel="canonical" href="//DEMO.example.dev/d">'),
        })
        self.assertEqual(got, [f"{SITE}/d", f"{SITE}/docs/c?x=1&y=2", f"{SITE}/guide/"])

    def test_a_canonical_host_in_another_case_is_one_url(self):
        got = self.build({
            "a.html": PAGE.format('<link rel="canonical" href="https://Demo.Example.dev/a">'),
            "b.html": PAGE.format(f'<link rel="canonical" href="{SITE}/a">'),
        })
        self.assertEqual(got, [f"{SITE}/a"])


class Key(unittest.TestCase):
    def test_writes_the_key_file_and_refuses_a_bad_key(self):
        root = tempfile.mkdtemp()
        self.assertEqual(indexnow.main(["key", root, "abcdef0123456789"]), 0)
        self.assertEqual((Path(root) / "abcdef0123456789.txt").read_text(), "abcdef0123456789")
        self.assertEqual(indexnow.main(["key", root, "../x"]), 1)


if __name__ == "__main__":
    unittest.main()
