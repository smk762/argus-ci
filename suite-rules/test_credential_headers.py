"""credential-plain-http (suite-rules/credential_headers.py). Run: python3 -m unittest suite-rules/test_credential_headers.py"""
from __future__ import annotations

import ast
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check  # noqa: E402
import credential_headers as rule  # noqa: E402

FIXTURES = HERE / "fixtures" / "credential-plain-http"
RULE_ID = "credential-plain-http"


def lines(src: str) -> list[int]:
    return [line for line, _ in rule.analyze_source(textwrap.dedent(src))]


class Fixtures(unittest.TestCase):
    def functions_hit(self, name: str) -> list[tuple[str, int, bool]]:
        text = (FIXTURES / name).read_text(encoding="utf-8")
        return self._definitions_hit(text, lines(text))

    @classmethod
    def _top_defs(cls, stmts: list[ast.stmt]) -> list[ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]:
        out: list[ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef] = []
        for n in stmts:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.append(n)
            else:
                for attr in ("body", "orelse", "finalbody"):
                    if isinstance(sub := getattr(n, attr, None), list):
                        out.extend(cls._top_defs(sub))
                for h in getattr(n, "handlers", ()):
                    out.extend(cls._top_defs(h.body))
                for c in getattr(n, "cases", ()):
                    out.extend(cls._top_defs(c.body))
        return out

    @classmethod
    def _definitions_hit(cls, text: str, hits: list[int]) -> list[tuple[str, int, bool]]:
        return [
            (n.name, n.lineno, any(n.lineno <= h <= n.end_lineno for h in hits))
            for n in cls._top_defs(ast.parse(text).body)
        ]

    def test_functions_hit_checks_async_and_nested_definitions(self):
        src = textwrap.dedent("""
            async def async_hit(url, tok):
                get(url, headers={"Authorization": tok})

            if True:
                def nested_hit(url, tok):
                    get(url, headers={"Authorization": tok})
        """)
        found = self._definitions_hit(src, lines(src))
        self.assertEqual([(name, hit) for name, _lineno, hit in found], [("async_hit", True), ("nested_hit", True)])

    def test_duplicate_definitions_do_not_mask_missed_hit(self):
        src = textwrap.dedent("""
            def dup(url, tok):
                return url

            def dup(url, tok):
                get(url, headers={"Authorization": tok})
        """)
        found = self._definitions_hit(src, lines(src))
        self.assertEqual([(name, hit) for name, _lineno, hit in found], [("dup", False), ("dup", True)])
        self.assertNotEqual(found[0][1], found[1][1])

    def test_every_function_and_class_of_the_positives_is_a_hit(self):
        for name in ("positive.py", "positive_builders.py"):
            for fn, lineno, hit in self.functions_hit(name):
                with self.subTest(name, function=fn, line=lineno):
                    self.assertTrue(hit)

    def test_nothing_in_the_negative_is(self):
        self.assertEqual(lines((FIXTURES / "negative.py").read_text(encoding="utf-8")), [])

    def test_the_waived_line_is_a_hit_without_its_comment(self):
        text = (FIXTURES / "negative.py").read_text(encoding="utf-8")
        self.assertEqual(len(lines(text.replace("nosemgrep: credential-plain-http", "note:"))), 1)


class Url(unittest.TestCase):
    """What counts as a URL that is fixed: `get(<expr>, headers=<credential>)` with module text before it."""

    def hit(self, expr: str, before: str = "") -> bool:
        return bool(lines(f"{before}\n\ndef f(url, tok, x):\n    get({expr}, headers={{'Authorization': tok}})\n"))

    def test_fixed(self):
        for expr in ("'https://a.example/x'", "f'https://{x}/v1'", "'https://a.example/' + x", "'https://a/%s' % x",
                     "'http://localhost:8/x'", "'http://[::1]/x'", "'HTTPS://a.example'",
                     "'https://a' if x else 'https://b'", "'https://a/{}'.format(x)"):
            with self.subTest(expr):
                self.assertFalse(self.hit(expr))

    def test_not_fixed(self):
        for expr in ("url", "f'{url}/x'", "'http://a.example/x'", "f'http://{x}'", "'http://localhost' + x",
                     "'http://localhost.evil.example/'", "'http://127.0.0.10/'", "url or 'https://a'",
                     "'https://a' if x else url", "x['https://a']", "'httpsx://a'"):
            with self.subTest(expr):
                self.assertTrue(self.hit(expr))

    def test_a_name_is_as_fixed_as_everything_assigned_to_it(self):
        self.assertFalse(self.hit("API", "API = 'https://a.example'"))
        self.assertFalse(self.hit("API", "API: str = 'https://a.example'"))
        self.assertTrue(self.hit("API", "import os\nAPI = os.getenv('API', 'https://a.example')"))
        self.assertTrue(self.hit("API", "API = 'https://a.example'\nAPI = other()"))
        self.assertTrue(self.hit("API", "for API in ('https://a.example', load()):\n    pass"))
        self.assertTrue(self.hit("API", "from elsewhere import API"))
        self.assertTrue(self.hit("url", "url = 'https://a.example'"))  # the parameter hides the constant

    def test_a_table_is_as_fixed_as_all_its_values(self):
        self.assertFalse(self.hit("T[x]", "T = {'a': 'https://a', 'b': 'https://b'}"))
        self.assertTrue(self.hit("T[x]", "T = {'a': 'https://a', 'b': load()}"))
        self.assertTrue(self.hit("T[x]", "T = {}"))

    def test_a_helper_is_as_fixed_as_all_its_returns(self):
        self.assertFalse(self.hit("at(x)", "def at(p):\n    return f'https://a.example/{p}'"))
        self.assertTrue(self.hit("at(x)", "def at(p):\n    if p:\n        return p\n    return 'https://a.example'"))
        self.assertTrue(self.hit("at(x)", "def at(p):\n    return at(p)"))  # and it ends
        self.assertTrue(self.hit("at(x)", "from elsewhere import at"))

    def test_the_url_is_found_after_a_method_or_a_client(self):
        for call in ("request('GET', 'https://a', headers=h)", "send(http, 'https://a', {}, headers=h)",
                     "Client(base_url='https://a', headers=h)", "request(method='GET', url='https://a', headers=h)"):
            with self.subTest(call):
                src = f"def f(http, tok):\n    h = {{'Authorization': tok}}\n    {call}\n"
                self.assertEqual(lines(src), [])
                self.assertEqual(lines(src.replace("'https://a'", "http.base")), [2])

    def test_unrelated_fixed_arg_does_not_mark_unjudged_url_safe(self):
        for call in (
            "send('https://fixed.example', user_url, headers=h)",
            "fetch('https://fixed.example', target, headers=h)",
            "get(user_url, 'https://fixed.example', headers=h)",
            "request('https://fixed.example', user_url, headers=h)",
            "send('https://fixed.example', url=user_url, headers=h)",
        ):
            with self.subTest(call=call):
                src = f"def f(user_url, target, tok):\n    h = {{'Authorization': tok}}\n    {call}\n"
                self.assertEqual(lines(src), [2])

    def test_tuple_augassign_and_annassign_header_writes_are_flagged(self):
        for stmt in (
            'h["Authorization"], other = tok, 1',
            'h["Authorization"] += tok',
            'h["Authorization"]: str = tok',
        ):
            with self.subTest(stmt=stmt):
                src = f"def f(url, tok):\n    h = {{}}\n    {stmt}\n    get(url, headers=h)\n"
                self.assertEqual(lines(src), [3])


class Judged(unittest.TestCase):
    CALL = "    get(url, headers={'Authorization': tok})\n"

    def test_the_answer_of_the_check_has_to_be_used(self):
        imp = "from argus_cortex.net import plaintext_credential_host as host_of\n\ndef f(url, tok):\n"
        self.assertEqual(lines(imp + "    if host_of(url):\n        return\n" + self.CALL), [])
        self.assertEqual(lines(imp + "    host_of(url)\n" + self.CALL), [5])

    def test_through_a_method_and_a_second_helper(self):
        src = """\
            from argus_cortex import net

            class C:
                def _host(self):
                    return net.plaintext_credential_host(self.url)

                def _check(self):
                    if self._host():
                        raise ValueError

                def go(self, tok):
                    self._check()
                    get(self.url, headers={'Authorization': tok})
            """
        self.assertEqual(lines(src), [])
        self.assertEqual(lines(src.replace("self._check()", "other._check()")), [13])  # another object's method

    def test_a_test_that_is_true_for_https_has_to_return_ahead(self):
        head = "def f(url, tok):\n    scheme = urlsplit(url).scheme\n"
        tests = ("scheme in {'https', 'wss'}", "scheme == 'https'", "url.startswith('https://')", "not scheme != 'https'")
        raising = [lines(head + f"    if {t}:\n        raise ValueError\n" + self.CALL) for t in tests]
        returning = [lines(head + f"    if {t}:\n        return\n" + self.CALL) for t in tests]
        self.assertEqual((raising, returning), ([[5]] * len(tests), [[]] * len(tests)))

    def test_https_told_apart_by_hand(self):
        head = "def f(url, tok):\n    scheme = urlsplit(url).scheme\n"
        for test, judged in (("scheme != 'https'", True), ("scheme not in {'https', 'wss'}", True),
                             ("not url.startswith('https://')", True), ("scheme not in ('http', 'https')", False),
                             ("not url.startswith(('http://', 'https://'))", False), ("scheme != 'http'", False)):
            with self.subTest(test):
                hits = lines(head + f"    if {test}:\n        raise ValueError\n" + self.CALL)
                self.assertEqual(hits, [] if judged else [5])
        self.assertEqual(lines(head + "    if scheme in {'https', 'wss'}:\n        return\n" + self.CALL), [])
        self.assertEqual(lines(head + "    if scheme != 'https':\n        log(url)\n" + self.CALL), [5])

    def test_refusing_https_does_not_judge_plain_http(self):
        head = "def f(url, tok):\n    scheme = urlsplit(url).scheme\n"
        for test in ("scheme == 'https'", "scheme in {'https', 'wss'}", "url.startswith('https://')"):
            with self.subTest(test):
                hits = lines(head + f"    if {test}:\n        raise ValueError\n" + self.CALL)
                self.assertEqual(hits, [5])

    def test_non_newline_linebreaks_do_not_shift_waiver_lines(self):
        # \f and \u2028 are split by str.splitlines() but do not increment ast line numbers.
        src = (
            "NOTE = 'a\\fb'\n"
            "def f(url, tok):\n"
            "    get(url, headers={'Authorization': tok})  # nosemgrep: credential-plain-http ok\n"
        ).replace("\\f", "\f")
        self.assertEqual(lines(src), [])
        unwaived = (
            "NOTE = 'a\\fb'  # nosemgrep: credential-plain-http decoy\n"
            "def f(url, tok):\n"
            "    get(url, headers={'Authorization': tok})\n"
        ).replace("\\f", "\f")
        self.assertEqual(lines(unwaived), [3])


class Header(unittest.TestCase):
    def test_names_and_values(self):
        for key, value, hit in (("Authorization", "tok", True), ("x-goog-api-key", "tok", True), ("Cookie", "f's={tok}'", True),
                                ("Accept", "tok", False), ("WWW-Authenticate", "tok", False), ("Authorization", "''", False)):
            with self.subTest(key, value=value):
                self.assertEqual(bool(lines(f"def f(url, tok):\n    get(url, headers={{'{key}': {value}}})\n")), hit)

    def test_a_builder_is_judged_by_every_caller(self):
        src = """\
            def hdr(tok):
                return {'Authorization': tok}

            def a(tok):
                get('https://a', headers=hdr(tok))
            """
        self.assertEqual(lines(src), [])
        self.assertEqual(lines(textwrap.dedent(src) + "\ndef b(url, tok):\n    get(url, headers=hdr(tok))\n"), [2])
        self.assertEqual(lines("def hdr(tok):\n    return {'Authorization': tok}\n"), [2])  # used elsewhere, or not at all

    def test_a_property_and_a_merged_copy_are_followed(self):
        src = """\
            class C:
                @property
                def _h(self):
                    return {'Authorization': self.t}

                def go(self, extra):
                    both = {**extra, **self._h}
                    get('https://a', headers=both)
            """
        self.assertEqual(lines(src), [])
        self.assertEqual(lines(src.replace("'https://a'", "self.base")), [4])

    def test_looking_at_the_headers_is_not_a_request(self):
        self.assertEqual(lines("""\
            def f(tok):
                h = {}
                if tok:
                    h['Authorization'] = tok
                if h and 'Authorization' in h:
                    h['Accept'] = 'j'
                get('https://a', headers=h or None)
            """), [])


class Scan(unittest.TestCase):
    BAD = "def f(url, tok):\n    get(url, headers={'Authorization': tok})\n"

    def test_tests_and_scripts_are_skipped_and_the_catalogue_runs_it(self):
        found = next(r for r in check.load_rules()[0] if r.id == RULE_ID)
        self.assertEqual((found.cls, found.kind), ("secret_exposure", "guard"))
        with tempfile.TemporaryDirectory() as d:
            for rel in ("src/app.py", "tests/app.py", "scripts/app.py", "src/test_app.py", "src/broken.py"):
                p = Path(d, rel)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("def (" if "broken" in rel else self.BAD, encoding="utf-8")
            Path(d, "src/latin.py").write_bytes(b"x = '\xff'\n")
            hits = check.scan(Path(d), rules=[found])
        self.assertEqual([(h.path, h.line) for h in hits], [("src/app.py", 2), ("src/latin.py", 1)])
        self.assertIn("cannot read file", hits[1].detail)
        self.assertNotIn("tok", hits[0].detail)

    def test_a_rule_new_to_a_baseline_may_enter_it_once(self):
        self.assertNotIn(RULE_ID, check.RULES_BEFORE_RECORDING)

    def test_recursion_error_records_a_hit(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "src/deep.py")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x = 1\n", encoding="utf-8")
            orig = rule.analyze_source
            def boom(*args, **kwargs):
                raise RecursionError("too deep")
            rule.analyze_source = boom
            try:
                hits = rule.scan(Path(d), [], (), RULE_ID)
            finally:
                rule.analyze_source = orig
        self.assertEqual([(rel, line) for rel, line, _ in hits], [("src/deep.py", 1)])
        self.assertIn("RecursionError", hits[0][2])


if __name__ == "__main__":
    unittest.main()
