"""python3 .github/actions/indexnow/test_indexnow.py (run by self-check.yml)"""
import json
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
            # Attribute order is free: content before name is the same robots tag.
            "reversed/index.html": PAGE.format('<meta content="noindex" name="robots">'),
            "unquoted.html": PAGE.format("<meta content='follow, NOINDEX' name=ROBOTS>"),
            "none.html": PAGE.format('<meta name="robots" content="none">'),
            "index.html": PAGE.format(""),
        })
        self.assertEqual(got, [f"{SITE}/"])

    def test_a_noindex_for_one_search_engine_drops_the_page(self):
        # One IndexNow request reaches every engine, so a page hidden from one of them is sent to none.
        with tempfile.TemporaryDirectory() as d:
            for name in ("googlebot", "bingbot", "Googlebot", "yandex"):
                Path(d, f"{name}.html").write_text(PAGE.format(f'<meta name="{name}" content="noindex">'), encoding="utf-8")
            Path(d, "kept.html").write_text(PAGE.format('<meta name="googlebot" content="nosnippet">'), encoding="utf-8")
            Path(d, "other.html").write_text(PAGE.format('<meta name="viewport" content="noindex">'), encoding="utf-8")
            self.assertEqual(indexnow.urls(Path(d), "https://x.dev"), ["https://x.dev/kept", "https://x.dev/other"])

    def test_a_meta_tag_that_is_not_a_robots_noindex_keeps_the_page(self):
        got = self.build({
            "a.html": PAGE.format('<meta name="description" content="noindex">'),
            "b.html": PAGE.format('<meta content="index,follow" name="robots">'),
            "c.html": PAGE.format('<meta name="robots" content="noindexing-later">'),
        })
        self.assertEqual(got, [f"{SITE}/a", f"{SITE}/b", f"{SITE}/c"])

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


class Submit(unittest.TestCase):
    """submit() against a stub urlopen: the key check is a GET, each batch a POST."""

    def run_submit(self, n_urls, post):
        from unittest import mock
        posts = []

        def urlopen(req, timeout):
            if req.get_method() == "GET":
                return _Resp(200, b"k" * 8)
            batch = json.loads(req.data)["urlList"]
            posts.append(batch)
            return post(len(posts), batch)

        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "urls.txt"
            f.write_text("\n".join(f"https://ex.com/p{i}" for i in range(n_urls)) + "\n")
            with mock.patch.object(indexnow._OPENER, "open", urlopen), \
                 mock.patch.object(indexnow.time, "sleep", lambda s: None):
                return indexnow.submit("https://ex.com", "k" * 8, f), posts

    def test_more_than_the_limit_goes_in_batches(self):
        ok, posts = self.run_submit(indexnow.MAX_URLS * 2 + 5, lambda i, b: _Resp(200))
        self.assertTrue(ok)
        self.assertEqual([len(b) for b in posts], [indexnow.MAX_URLS, indexnow.MAX_URLS, 5])
        self.assertEqual(len({u for b in posts for u in b}), indexnow.MAX_URLS * 2 + 5)

    def test_a_failed_batch_is_not_sent(self):
        ok, posts = self.run_submit(indexnow.MAX_URLS + 1, lambda i, b: _Resp(200 if i == 2 else 422))
        self.assertFalse(ok)
        self.assertEqual(len(posts), 1)

    def test_a_dropped_connection_is_a_warning_not_a_crash(self):
        import http.client

        def drop(i, b):
            raise http.client.RemoteDisconnected("Remote end closed connection without response")
        for exc in (drop, lambda i, b: (_ for _ in ()).throw(ConnectionResetError(104, "reset"))):
            with self.subTest(exc):
                ok, posts = self.run_submit(3, exc)
                self.assertFalse(ok)
                self.assertEqual(len(posts), 1)

    def test_get_returns_none_on_a_dropped_connection(self):
        from unittest import mock

        def boom(req, timeout):
            raise ConnectionResetError(104, "reset")
        with mock.patch.object(indexnow._OPENER, "open", boom):
            self.assertIsNone(indexnow._get("https://ex.com/k.txt"))

    def test_post_refuses_an_endpoint_that_is_not_http(self):
        from unittest import mock
        for endpoint in ("file:///etc/passwd", "ftp://ex.com/indexnow", "data:,x", ""):
            with self.subTest(endpoint), mock.patch.object(indexnow, "ENDPOINT", endpoint), \
                 mock.patch.object(indexnow._OPENER, "open", return_value=_Resp(200)) as opener_open:
                self.assertFalse(indexnow._post("https://ex.com", "k" * 8, "https://ex.com/k.txt", ["https://ex.com/"]))
                opener_open.assert_not_called()

    def test_get_caps_response_size(self):
        import http.server
        import threading

        bodies = {
            "/big.txt": b"k" * 8 + b" " * 8192 + b"junk",
            "/ok.txt": b"abcdefgh\n",
        }

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = bodies[self.path]
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):  # noqa: A002
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertIsNone(indexnow._get(f"http://127.0.0.1:{port}/big.txt"))
            self.assertEqual(indexnow._get(f"http://127.0.0.1:{port}/ok.txt"), "abcdefgh\n")
        finally:
            server.shutdown()
            server.server_close()

    def test_post_refuses_non_http_redirect(self):
        import http.server
        import threading
        from unittest import mock

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(302)
                self.send_header("Location", "ftp://127.0.0.1:1/secret")
                self.end_headers()

            def log_message(self, format, *args):  # noqa: A002
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.object(indexnow, "ENDPOINT", f"http://127.0.0.1:{port}/indexnow"), \
                 mock.patch.object(indexnow.urllib.request.FTPHandler, "ftp_open",
                                   side_effect=AssertionError("ftp_open must not be called")) as ftp_open:
                self.assertFalse(indexnow._post("https://ex.com", "k" * 8, "https://ex.com/k.txt", ["https://ex.com/"]))
                ftp_open.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()


class _Resp:
    def __init__(self, status, body=b""):
        self.status, self.body = status, body

    def read(self, n=-1):
        return self.body if n < 0 else self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Key(unittest.TestCase):
    def test_writes_the_key_file_and_refuses_a_bad_key(self):
        root = tempfile.mkdtemp()
        self.assertEqual(indexnow.main(["key", root, "abcdef0123456789"]), 0)
        self.assertEqual((Path(root) / "abcdef0123456789.txt").read_text(), "abcdef0123456789")
        self.assertEqual(indexnow.main(["key", root, "../x"]), 1)

    def test_canonical_checks_scheme_and_strips_fragment(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "frag.html").write_text(
                '<html><head><link rel="canonical" href="https://example.com/frag/#top"></head></html>'
            )
            (root / "wrong-scheme.html").write_text(
                '<html><head><link rel="canonical" href="http://example.com/wrong/"></head></html>'
            )
            self.assertEqual(indexnow.urls(root, "https://example.com"), ["https://example.com/frag/"])

    def test_action_urls_step_never_fails_and_skips_empty_site(self):
        import os
        import re
        import subprocess
        import textwrap

        action_path = Path(__file__).resolve().parent / "action.yml"
        raw = action_path.read_text(encoding="utf-8")
        m = re.search(r"id:\s*urls\b.*?run:\s*\|\n((?:        [^\n]*\n)+)", raw, re.DOTALL)
        self.assertIsNotNone(m, "urls step run block not found")
        script = textwrap.dedent(m.group(1))
        with tempfile.TemporaryDirectory() as d:
            gh_out = Path(d, "github_output.txt")
            fake_action = Path(d, "fake_action")
            fake_action.mkdir()
            (fake_action / "indexnow.py").write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
            env_base = {
                **os.environ,
                "GITHUB_ACTION_PATH": str(action_path.parent),
                "RUNNER_TEMP": d,
                "GITHUB_OUTPUT": str(gh_out),
                "SITE": "https://example.com",
            }
            # Failing URL extraction: never fails the job, records count=0
            res_fail = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", script],
                env={**env_base, "GITHUB_ACTION_PATH": str(fake_action), "DIR": d},
                capture_output=True, text=True,
            )
            self.assertEqual(res_fail.returncode, 0, res_fail.stdout + res_fail.stderr)
            self.assertIn("::warning::", res_fail.stdout)
            self.assertIn("count=0", gh_out.read_text(encoding="utf-8").splitlines())
            # Empty directory: exit 0, records count=0
            empty_dir = Path(d, "empty")
            empty_dir.mkdir()
            gh_out.write_text("", encoding="utf-8")
            res_empty = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", script],
                env={**env_base, "DIR": str(empty_dir)},
                capture_output=True, text=True,
            )
            self.assertEqual(res_empty.returncode, 0, res_empty.stdout + res_empty.stderr)
            self.assertIn("count=0", gh_out.read_text(encoding="utf-8").splitlines())
        steps = re.split(r"(?m)^    - ", raw)[1:]
        for step_id in ("sent", "submit"):
            step = next((s for s in steps if re.search(rf"(?m)^\s*id:\s*{step_id}\b", s)), None)
            self.assertIsNotNone(step, f"step {step_id} not found")
            im = re.search(r"(?m)^(?:      )?if:\s*(.*)$", step)
            self.assertIsNotNone(im, f"step {step_id} has no if:")
            self.assertIn("steps.urls.outputs.count != '0'", im.group(1))


    def test_commented_meta_noindex_is_ignored(self):
        self.assertFalse(indexnow.noindex('<!-- <meta name="robots" content="noindex"> -->'))
        self.assertTrue(indexnow.noindex('<!-- ok --><meta name="robots" content="noindex">'))


if __name__ == "__main__":
    unittest.main()
