"""Unit tests for the baseline and ratchet (stdlib unittest; the fixtures prove the rules)."""
import ast
import io
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402


ALL_RULES = sorted(r.id for r in check.load_rules()[0])


def hit(rule="r", path="a.py", line=1, text="x = 1"):
    return check.Hit(rule, path, line, text)


class Baseline(unittest.TestCase):
    def test_key_ignores_line_numbers(self):
        self.assertEqual(hit(line=3).key, hit(line=90).key)

    def test_new_hits_beyond_the_baseline_fail(self):
        base = Counter({hit().key: 1})
        self.assertEqual(check.compare([hit()], base)["new"], [])
        self.assertEqual(len(check.compare([hit(), hit(line=9)], base)["new"]), 1)  # a second copy is new
        self.assertEqual(len(check.compare([hit(text="y = 2")], base)["new"]), 1)

    def test_fixed_hits_are_reported(self):
        base = Counter({hit().key: 2})
        self.assertEqual(check.compare([hit()], base)["fixed"], 1)

    def test_ratchet_rejects_a_growing_baseline(self):
        mine = Counter({hit().key: 2, hit(text="z").key: 1})
        base = Counter({hit().key: 2})
        self.assertEqual(check.compare([], mine, base)["grew"], [hit().rule])
        self.assertEqual(check.compare([], Counter({hit().key: 1}), base)["grew"], [])  # shrinking is fine
        self.assertEqual(check.compare([], mine, None)["grew"], [])  # no base: first adoption

    def test_ratchet_allows_a_hit_to_move_to_a_new_key(self):
        base = Counter({hit(path="app/api.py").key: 1})
        mine = Counter({hit(path="app/routes.py").key: 1})  # renamed file, same hit
        self.assertEqual(check.compare([hit(path="app/routes.py")], mine, base)["grew"], [])

    def test_a_rule_new_to_the_base_baseline_may_enter_once(self):
        mine = Counter({hit(rule="new-rule").key: 3, hit().key: 1})
        base = Counter({hit().key: 1})
        # The base baseline was written before new-rule existed: its hits may be baselined.
        self.assertEqual(check.compare([], mine, base, frozenset({"r"}))["grew"], [])
        # Once the base baseline knows the rule, it only shrinks.
        self.assertEqual(check.compare([], mine, base, frozenset({"r", "new-rule"}))["grew"], ["new-rule"])
        # A rule the base knows still can't grow alongside a new one.
        grown = Counter({hit(rule="new-rule").key: 3, hit().key: 2})
        self.assertEqual(check.compare([], grown, base, frozenset({"r"}))["grew"], ["r"])

    def test_a_baseline_records_its_rules_and_an_old_one_knows_the_old_catalogue(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "b.json"
            check.write_baseline(p, [hit()], {"ruff": "1"}, ["r", "q"])
            self.assertEqual(check.baseline_rules(p), frozenset({"r", "q"}))
            p.write_text(json.dumps({"version": 1, "tools": {}, "entries": []}))  # written before rules were recorded
            old = check.baseline_rules(p)
            self.assertIn("missing-timeout", old)
            self.assertNotIn("service-peer-label", old)
            self.assertNotIn("handrolled-health", old)
            self.assertIsNone(check.baseline_rules(Path(d) / "missing.json"))

    def test_a_new_rule_must_be_recorded_by_the_baseline_that_takes_its_hits(self):
        mine = Counter({hit(rule="new-rule").key: 3, hit().key: 1})
        base = Counter({hit().key: 1})
        rep = check.compare([], mine, base, frozenset({"r"}), frozenset({"r"}))
        # Not recorded: the next base would still not know new-rule, and it could grow again.
        self.assertEqual((rep["grew"], rep["unrecorded"]), ([], ["new-rule"]))
        rep = check.compare([], mine, base, frozenset({"r"}), frozenset({"r", "new-rule"}))
        self.assertEqual((rep["grew"], rep["unrecorded"], rep["dropped"]), ([], [], []))

    def test_a_baseline_may_not_stop_recording_a_rule(self):
        base = Counter({hit().key: 1})
        known = frozenset({"r", "q"})
        # `"rules": []` would make every rule new to the next base, and so free to grow.
        self.assertEqual(check.compare([], base, base, known, frozenset())["dropped"], ["q", "r"])
        self.assertEqual(check.compare([], base, base, known, frozenset({"r"}))["dropped"], ["q"])
        # A rule that left the catalogue is dropped by regenerating: that is not a failure.
        self.assertEqual(check.compare([], base, base, known, frozenset({"r"}), frozenset({"r"}))["dropped"], [])
        self.assertEqual(check.compare([], base, base, known, known | {"new-rule"})["dropped"], [])

    def _check(self, head: dict | None, base: dict, *paths: str, found: tuple[dict, ...] = ()) -> tuple[int, str]:
        """`check` on a repo with the hits *found*, its baseline *head* (None: no file) and the base branch's *base*."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "repo"
            root.mkdir()
            if head is not None:
                (root / check.BASELINE).write_text(json.dumps({"version": 1, "tools": {}, **head}))
            base_file = Path(d) / "base.json"
            base_file.write_text(json.dumps({"version": 1, "tools": {}, **base}))
            out = io.StringIO()
            seen = [hit(rule=e["rule"], path=e["path"], text=e["text"]) for e in found]
            with mock.patch.object(check, "scan", lambda *a, **kw: seen), redirect_stdout(out):
                code = check.main(["check", "--root", str(root), "--base-baseline", str(base_file), *paths])
            return code, out.getvalue()

    def test_check_lets_a_new_rule_into_the_baseline_and_then_ratchets_it(self):
        entry = {"rule": "service-peer-label", "path": "compose.yaml", "text": "db:", "count": 1}
        old = sorted(check.RULES_BEFORE_RECORDING)
        head = {"rules": ALL_RULES, "entries": [entry]}
        self.assertEqual(self._check(head, {"entries": []}, found=(entry,))[0], 0)  # the base predates the rule
        code, out = self._check(head, {"rules": [*old, "service-peer-label"], "entries": []})
        self.assertEqual(code, 1)
        self.assertIn("grew", out)

    def test_a_stale_entry_fails_a_whole_repo_check(self):
        entry = {"rule": "data-path-join", "path": "scripts/a.py", "text": "x", "count": 1}
        baseline = {"rules": ALL_RULES, "entries": [entry]}
        code, out = self._check(baseline, baseline)
        self.assertEqual(code, 1)
        self.assertIn("1 baselined hit(s) are fixed or gone", out)
        # A scan of part of the repo doesn't see the rest.
        self.assertEqual(self._check(baseline, baseline, "src")[0], 0)
        self.assertEqual(self._check({"rules": ALL_RULES, "entries": []}, baseline)[0], 0)

    def test_a_baseline_must_record_the_whole_catalogue(self):
        for known in ({}, {"rules": ALL_RULES[1:]}):  # written before rules were recorded, or before the newest rule
            code, out = self._check({**known, "entries": []}, {"entries": []})
            self.assertEqual(code, 1)
            self.assertIn("does not record", out)
            self.assertIn(ALL_RULES[0], out)
        self.assertEqual(self._check({"rules": ALL_RULES, "entries": []}, {"entries": []})[0], 0)

    def test_a_repo_with_no_baseline_is_warned(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(check, "scan", lambda *a, **kw: []):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(check.main(["check", "--root", d]), 0)
        self.assertIn("::warning::No .suite-rules-baseline.json", out.getvalue())

    def test_check_refuses_a_hand_added_entry_for_a_rule_the_baseline_does_not_record(self):
        # An old baseline with no `rules` list, never regenerated: hand-added entries for a newer rule
        # would pass in every PR, because the base never learns the rule.
        entry = {"rule": "service-peer-label", "path": "compose.yaml", "text": "db:", "count": 1}
        code, out = self._check({"entries": [entry]}, {"entries": []})
        self.assertEqual(code, 1)
        self.assertIn("without recording", out)

    def test_check_refuses_a_baseline_that_drops_rules(self):
        every = sorted(r.id for r in check.load_rules()[0])
        for head in ({"rules": [], "entries": []}, {"entries": []}, None):  # emptied, key removed, file deleted
            code, out = self._check(head, {"rules": every, "entries": []})
            self.assertEqual(code, 1, head)
            self.assertIn("no longer records", out)
        self.assertEqual(self._check({"rules": every, "entries": []}, {"rules": every, "entries": []})[0], 0)
        # An old baseline on both sides knows the same rules: nothing was dropped. (It fails for what it never recorded.)
        self.assertNotIn("no longer records", self._check({"entries": []}, {"entries": []})[1])
        # A rule that is no longer in the catalogue goes when the baseline is regenerated.
        self.assertEqual(self._check({"rules": every, "entries": []}, {"rules": [*every, "retired"], "entries": []})[0], 0)

    def test_baseline_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "b.json"
            n = check.write_baseline(p, [hit(), hit(line=5), hit(rule="q", text="a | b")], {"ruff": "1"})
            self.assertEqual(n, 3)
            self.assertEqual(check.read_baseline(p), Counter({hit().key: 2, hit(rule="q", text="a | b").key: 1}))
            self.assertEqual(json.loads(p.read_text())["tools"], {"ruff": "1"})
        self.assertEqual(check.read_baseline(Path("/nonexistent")), Counter())

    def test_read_baseline_accumulates_duplicates_and_avoids_pipe_aliasing(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "b.json"
            entries = [
                {"rule": "a", "path": "b|c", "text": "d", "count": 2},
                {"rule": "a", "path": "b", "text": "c|d", "count": 3},
                {"rule": "a", "path": "b", "text": "c|d", "count": 4},
            ]
            p.write_text(json.dumps({"entries": entries}), encoding="utf-8")
            got = check.read_baseline(p)
            self.assertEqual(len(got), 2)
            self.assertEqual(sum(got.values()), 9)
            self.assertEqual(got[hit(rule="a", path="b|c", text="d").key], 2)
            self.assertEqual(got[hit(rule="a", path="b", text="c|d").key], 7)

    def test_a_count_below_one_is_refused(self):
        # Totals are compared per rule: a -3 entry would make room for 3 new hits under another key.
        entry = {"rule": "r", "path": "a.py", "text": "x"}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "b.json"
            for bad in ([{**entry, "count": 5}, {**entry, "text": "dummy", "count": -3}],
                        [{**entry, "count": 0}], [{**entry, "count": 1.5}], [{**entry, "count": "2"}],
                        [{**entry, "count": True}]):
                p.write_text(json.dumps({"entries": bad}), encoding="utf-8")
                with self.subTest(bad), self.assertRaises(ValueError):
                    check.read_baseline(p)
            p.write_text(json.dumps({"entries": [entry, {**entry, "text": "y", "count": 2}]}), encoding="utf-8")
            self.assertEqual(sum(check.read_baseline(p).values()), 3)


class SemgrepRun(unittest.TestCase):
    """A semgrep that crashed must fail the check, never read as a clean run."""

    def _run(self, code):
        rule = next(r for r in check.load_rules()[0] if r.tool == "semgrep")
        fake = f"{sys.executable} -c {code!r}"
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"SEMGREP": fake}):
            Path(d, "a.py").write_text("x = 1\n")
            return check.run_semgrep([rule], Path(d), [])

    def test_a_crash_with_exit_1_and_no_report_fails(self):
        # what semgrep did with an unwritable HOME: a traceback on stderr, exit 1, nothing on stdout
        with self.assertRaisesRegex(RuntimeError, "semgrep failed"):
            self._run("import sys; sys.stderr.write('PermissionError'); sys.exit(1)")

    def test_a_report_with_no_results_is_a_clean_run(self):
        self.assertEqual(self._run("import json; print(json.dumps({'results': [], 'errors': []}))"), [])

    def test_a_timeout_is_a_warning_naming_the_file_and_rule(self):
        # semgrep's shape for a rule that hit --timeout on a file: exit 0, no result, an errors entry
        err = {"code": 2, "level": "warn", "type": "Timeout", "rule_id": "semgrep.request-path-to-fs",
               "message": "Timeout when running semgrep.request-path-to-fs on a.py", "path": "a.py"}
        parse = {"code": 3, "level": "warn", "type": ["PartialParsing", []], "path": "b.py"}
        out = io.StringIO()
        with redirect_stderr(out):
            hits = self._run(f"import json; print(json.dumps({{'results': [], 'errors': {[err, parse]!r}}}))")
        self.assertEqual(hits, [])
        lines = out.getvalue().splitlines()
        self.assertTrue(any(ln.startswith("::warning file=a.py::semgrep Timeout running request-path-to-fs on a.py")
                            for ln in lines), lines)
        self.assertIn("1 PartialParsing", out.getvalue())
        self.assertNotIn("b.py", out.getvalue())

    def test_a_file_name_cannot_break_out_of_the_warning(self):
        # the path is the scanned repo's file name, contributor-controlled on a PR
        err = {"level": "warn", "type": "Timeout", "rule_id": "semgrep.x", "path": "a,b:c\n::stop-commands::t 100%.py"}
        out = io.StringIO()
        with redirect_stderr(out):
            check._report_semgrep_errors([err], Path("/repo"))
        self.assertEqual(out.getvalue().splitlines(), [
            "::warning file=a%2Cb%3Ac%0A%3A%3Astop-commands%3A%3At 100%25.py::semgrep Timeout running x on "
            "a,b:c%0A::stop-commands::t 100%25.py: that rule did not check this file, so it may hide a violation."])


class Prompts(unittest.TestCase):
    def test_prompt_named_values_are_collected(self):
        src = (
            'run(user_prompt="a cat", negative_prompt="blurry", prompt_id="not-a-prompt")\n'
            'body = {"prompt": f"a {role}  on\\n a rug", "negative": ""}\n'
            'prompts = ["x", ("y",)]\n'
            'expanded_prompt: str = "z"\n'
            'other = "not collected"\n'
        )
        self.assertEqual(sorted(check.prompts_in_py(src)), ["a cat", "a {} on a rug", "blurry", "x", "y", "z"])

    def test_prompts_in_py_reads_augassign_subscripts_and_list_mutations(self):
        src = (
            'prompt = "base"\n'
            'prompt += "extra"\n'
            'cfg["system_prompt"] = "sub"\n'
            'prompts.append("app")\n'
            'prompts.extend(["ext1", "ext2"])\n'
            'prompts.insert(0, "ins")\n'
        )
        self.assertEqual(sorted(check.prompts_in_py(src)), ["app", "base", "ext1", "ext2", "extra", "ins", "sub"])

    def test_jsonl_skips_comments_and_reads_prompt_keys(self):
        text = '// header\n{"prompt": "a lake", "negative": "blurry", "group": "safe"}\nnot json\n'
        self.assertEqual(check.prompts_in_jsonl(text), ["a lake", "blurry"])

    def test_only_tests_and_eval_are_scanned_unless_listed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for rel, text in {
                "tests/test_a.py": 'run(prompt="in a test")',
                "src/pkg/app.py": 'run(prompt="in the app")',
                "demo/markers.py": 'run(prompt="a demo marker")',
                "eval/probes.jsonl": '{"prompt": "a probe"}',
                ".venv/lib/test_x.py": 'run(prompt="vendored")',
            }.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text)
            self.assertEqual(sorted(check.collect_prompts(root)), ["a probe", "in a test"])
            self.assertIn("a demo marker", check.collect_prompts(root, ["demo"]))

    def test_an_unlisted_prompt_fails_until_allowlisted(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "tests" / "test_a.py").write_text('run(prompt="a cat")')
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(check.main(["prompts", "--root", d]), 1)
                self.assertEqual(check.main(["prompts", "--root", d, "--write"]), 0)
                self.assertEqual(check.main(["prompts", "--root", d]), 0)
                (root / "tests" / "test_a.py").write_text('run(prompt="a cat")\nrun(prompt="a dog")')
                self.assertEqual(check.main(["prompts", "--root", d]), 1)
            self.assertIn("'a dog'", out.getvalue())
            self.assertEqual(check.read_allowlist(root / check.PROMPT_ALLOWLIST), {"a cat"})

    def test_a_prompt_starting_with_a_hash_round_trips(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "tests" / "test_a.py").write_text('run(prompt="# Summarise this")\nrun(prompt="\\\\x")')
            with redirect_stdout(io.StringIO()):
                self.assertEqual(check.main(["prompts", "--root", d, "--write"]), 0)
                self.assertEqual(check.main(["prompts", "--root", d]), 0)
            self.assertEqual(check.read_allowlist(root / check.PROMPT_ALLOWLIST), {"# Summarise this", "\\x"})

    def test_unparseable_python_fails_the_prompt_scan(self):
        with self.assertRaises(ValueError):
            check.prompts_in_py("this is not python {{{")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            (root / "tests" / "test_a.py").write_text("this is not python {{{\n")
            (root / check.PROMPT_ALLOWLIST).write_text("# empty\n")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(check.main(["prompts", "--root", d]), 1)
            self.assertIn("cannot parse", out.getvalue())


class Catalogue(unittest.TestCase):
    def test_catalogue_loads_and_every_rule_has_fixtures(self):
        rules, tools = check.load_rules()
        self.assertIn("ruff", tools)
        self.assertIn("semgrep", tools)
        self.assertIn("pyyaml", tools)
        for r in rules:
            d = check.HERE / "fixtures" / r.id
            self.assertTrue(check._fixture_cases(d, "positive"), r.id)
            self.assertTrue(check._fixture_cases(d, "negative"), r.id)

    def test_bad_catalogue_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.toml"
            p.write_text('[[rules]]\nid = "a"\nclass = "c"\ntool = "ruff"\nkind = "guard"\nmessage = "m"\n')
            with self.assertRaisesRegex(ValueError, "needs codes"):
                check.load_rules(p)  # a ruff rule without codes
            p.write_text('[[rules]]\nid = "a"\nclass = "c"\ntool = "ruff"\ncodes = ["S1"]\nkind = "vibes"\nmessage = "m"\n')
            with self.assertRaisesRegex(ValueError, "kind must be"):
                check.load_rules(p)

    def test_run_ruff_emits_hits_for_all_rules_claiming_same_code(self):
        import subprocess
        r1 = check.Rule("rule-one", "c1", "ruff", "MEDIUM", "m1", codes=("S108",))
        r2 = check.Rule("rule-two", "c2", "ruff", "MEDIUM", "m2", codes=("S108",))
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.py").write_text('p = "/tmp/x"\n')
            fake = subprocess.CompletedProcess(
                ["ruff"], 0,
                stdout=json.dumps([{"code": "S108", "filename": str(root / "a.py"), "location": {"row": 1}, "message": "tmp"}]),
                stderr="",
            )
            with mock.patch.object(check.subprocess, "run", return_value=fake):
                hits = check.run_ruff([r1, r2], root, [])
        self.assertEqual([h.rule for h in hits], ["rule-one", "rule-two"])

    def test_predictable_tmp_skips_a_named_test_file(self):
        rules = [r for r in check.load_rules()[0] if r.id == "predictable-tmp"]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tests").mkdir()
            for name in ("tests/helpers.py", "test_a.py", "a_test.py", "conftest.py", "app.py"):
                (root / name).write_text('p = "/tmp/x"\n')  # noqa: S108 source text for the scan, never opened
            named = check.scan(root, ["tests/helpers.py", "test_a.py", "a_test.py", "conftest.py", "app.py"], rules=rules)
            tree = check.scan(root, rules=rules)
        self.assertEqual([h.path for h in named], ["app.py"])
        self.assertEqual([h.path for h in tree], ["app.py"])

    def test_walk_raises_on_unreadable_directory(self):
        err = PermissionError(13, "Permission denied", "/unreadable")

        def fake_walk(top, *, onerror=None, **kwargs):
            if onerror is not None:
                onerror(err)
            return iter(())

        with mock.patch.object(check.os, "walk", side_effect=fake_walk):
            with self.assertRaises(PermissionError):
                check._walk(Path("/nonexistent"))


class Fixtures(unittest.TestCase):
    """fixtures() with scanning stubbed: `fires` is the set of file names the fake rule hits."""

    def run_fixtures(self, files: dict[str, str], fires: set[str]) -> dict:
        rule = check.Rule("r", "c", "semgrep", "LOW", "m")
        with tempfile.TemporaryDirectory() as d:
            fx = Path(d) / "fixtures" / "r"
            fx.mkdir(parents=True)
            for name, text in files.items():
                (fx / name).write_text(text)

            def fake_scan(root, paths, **kw):
                return [check.Hit("r", p, 1, "x") for p in paths if p in fires]

            with mock.patch.object(check, "HERE", Path(d)), mock.patch.object(check, "scan", fake_scan):
                return check.fixtures([rule])[0]

    def test_non_python_fixtures_are_found(self):
        res = self.run_fixtures({"positive.yml": "a", "negative.yml": "b"}, {"positive.yml"})
        self.assertTrue(res["ok"], res)

    def test_every_positive_file_must_fire(self):
        files = {"positive.py": "a", "positive_2.py": "a", "negative.py": "b"}
        res = self.run_fixtures(files, {"positive.py"})
        self.assertFalse(res["ok"])
        self.assertIn("positive_2.py", res["note"])
        self.assertTrue(self.run_fixtures(files, {"positive.py", "positive_2.py"})["ok"])

    def test_a_positive_directory_is_its_own_repo(self):
        rule = check.Rule("r", "c", "codeowners", "LOW", "m")
        with tempfile.TemporaryDirectory() as d:
            fx = Path(d) / "fixtures" / "r"
            good = fx / "negative_clean"
            bad = fx / "positive_bare"
            good.mkdir(parents=True)
            bad.mkdir()
            (good / "README").write_text("no stubs")
            (bad / "AGENTS.md").write_text("redirect\n")

            def fake_scan(root, paths, **kw):
                if (Path(root) / "AGENTS.md").is_file():
                    return [check.Hit("r", "AGENTS.md", 1, "redirect")]
                return []

            with mock.patch.object(check, "HERE", Path(d)), mock.patch.object(check, "scan", fake_scan):
                res = check.fixtures([rule])[0]
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["positive_hits"], 1)
        self.assertEqual(res["negative_hits"], 0)


sys.path.insert(0, str(check.HERE / "semgrep"))
import _generate  # noqa: E402


class Generate(unittest.TestCase):
    def test_message_and_class_cannot_break_the_yaml(self):
        msg, cls = "line one: x\n  - id: zz-smuggled\n# not a comment", "[a]: b # c"
        lines = _generate.rule("r", cls, msg, "").splitlines()
        message = next(ln for ln in lines if ln.startswith("    message:"))
        klass = next(ln for ln in lines if ln.startswith("      class:"))
        self.assertEqual(json.loads(message.split(":", 1)[1]), msg)
        self.assertEqual(json.loads(klass.split(":", 1)[1]), cls)
        self.assertFalse(any("zz-smuggled" in ln for ln in lines if ln is not message))

    def test_only_a_plain_rule_id_is_written(self):
        for text in (_generate.rule("a-rule-2", "c", "m", ""), _generate.data_rule("a-rule-2", "c", "m")):
            self.assertIn('\n  - id: "a-rule-2"\n    mode: taint\n', text)
        for bad in ("a: b", "a #b", "[a", "a\nmode: search", '"a"', "", "A", "../a", "a-"):
            for write in (_generate.rule, _generate.data_rule):
                with self.subTest(bad), self.assertRaises(ValueError):
                    write(bad, "c", "m", *([""] if write is _generate.rule else []))

    def test_starlette_request_sources(self):
        src = _generate.sources()
        for p in ("request.headers", "request.cookies", "request.url", "await request.body()", "request.stream()"):
            self.assertIn(f"- pattern: {p}\n", src + "\n", p)

    def test_validator_names_are_anchored(self):
        import re
        raising, predicate = re.compile(_generate.RAISING_VALIDATOR), re.compile(_generate.PREDICATE)
        for name in ("re.match", "fnmatch", "log_check", "shallow_copy", "checksum", "subprocess.check_output",
                     "require", "ensure_dir", "safely_log",
                     "argus_cortex.fs.safe_join", "safe_name", "safe_join", "safe_path"):
            self.assertFalse(raising.match(name) or predicate.match(name), name)
        for name in ("validate_name", "get_or_404", "ensure_within_root"):
            self.assertTrue(raising.match(name), name)
        # `_or_404` is a lookup's name only: a fetch or a load of the value is no check of it.
        for name in ("get_object_or_404", "models.get_or_404", "first_or_404", "one_or_404", "find_site_or_404",
                     "lookup_or_404"):
            self.assertTrue(raising.match(name), name)
        for name in ("fetch_or_404", "load_or_404", "download_or_404", "client.fetch_or_404", "or_404", "forget_or_404"):
            self.assertFalse(raising.match(name), name)
        for name in ("is_safe_name", "allowed_file", "host_is_allowed", "is_within_root", "is_domain_valid",
                     "is_url_safe", "obj.is_safe_url"):
            self.assertTrue(predicate.match(name), name)
        for name in ("is_unsafe", "is_invalid", "is_disallowed", "is_unpermitted", "is_not_safe",
                     "is_not_allowed", "obj.is_unsafe_url", "host_not_allowed", "deny_allowed",
                     "block_list_allowed", "disallowed_permitted"):
            self.assertFalse(predicate.match(name), name)

    def test_allowlist_name_rejects_denylist_containers(self):
        import re
        rx = re.compile(_generate.ALLOWLIST_NAME)
        for bad in ("DISALLOWED", "DENY_ALLOW_LIST", "BLOCKED", "FORBIDDEN_HOSTS", "disallowed_hosts", "unpermitted",
                    "KNOWN", "SEEN", "CACHE", "KNOWN_UNSAFE", "HOSTS_DISALLOWED", "unsafe_names", "block_list_allowed",
                    "safetensors_seen", "SAFETENSORS", "models.safetensors_files", "SHALLOW_CACHE", "THREADSAFE_CACHE"):
            self.assertIsNone(rx.match(bad), bad)
        for good in ("ALLOWED", "ALLOWED_HOSTS", "allowed_hosts", "permitted", "settings.ALLOWED_HOSTS",
                     "allowed_accounts", "allowed_functions", "allowed_discs", "SAFE_NAMES", "safe_names", "NAMES_SAFE",
                     "safe", "SAFELIST", "safeNames", "_ALLOWED", "HOSTS_ALLOWED", "cfg.host_allowlist"):
            self.assertIsNotNone(rx.match(good), good)

    def test_no_sanitizer_clears_a_value_without_a_check(self):
        san = _generate.SANITIZERS
        # A bare resolve(), an unguarded membership test or a bare commonpath() checks nothing.
        for gone in ("- pattern: $X.resolve(...)\n", "- pattern: $X in $C\n", "- pattern: $X not in $C\n",
                     "- pattern: os.path.commonpath([..., $X, ...])\n", "if <... $X.resolve() ...>:"):
            self.assertNotIn(gone, san + "\n", gone)
        # Every guard that is not a raising call has to reject: no `if X in C: pass`-style sanitizer.
        # The three by side effect are the raising validator and relative_to() on a resolved path, twice.
        self.assertEqual(san.count("by-side-effect: true"), 3)
        self.assertEqual(len(re.findall(r"- pattern: \$X(?:\.resolve\(\.\.\.\))?\.relative_to\(\.\.\.\)\n", san)), 2)
        # The one other use clears only the statements after the call, in the call's own block.
        for region in re.findall(r"- pattern-inside: \|\n +(\S*(?: = \S*)?\.relative_to\(\.\.\.\)\n +\S+)", san):
            self.assertRegex(region, r"\n +\.\.\.$")

    def test_containment_checks_need_a_resolved_path(self):
        # Neither is_relative_to() nor commonpath() collapses `..`: on an unresolved path they confine nothing.
        san = _generate.SANITIZERS
        # The checks on a bare $X count only where $X was assigned from resolve(): each block that
        # holds one also holds that assignment.
        blocks = san.split("\n      - ")
        for bare in ("if not $X.is_relative_to(...):", "os.path.commonpath([..., $X, ...]) != $B",
                     "$B != os.path.commonpath([..., $X, ...])", "- pattern: $X.relative_to(...)", "if $X.parent != $B:"):
            holding = [b for b in blocks if bare in b]
            self.assertEqual(len(holding), 1, bare)
            self.assertIn("- pattern-inside: |\n              $X = $R.resolve(...)\n              ...\n", holding[0], bare)
        for kept in ("if not $X.resolve(...).is_relative_to(...):", "os.path.commonpath([..., $X.resolve(...), ...]) != $B",
                     "os.path.commonpath([..., os.path.$NORM($X), ...]) != $B", "regex: ^realpath$"):
            self.assertIn(kept, san, kept)

    def test_werkzeug_safe_join_is_not_a_raising_validator(self):
        # It returns None for a path outside the root, so only a rejecting `is None` guard clears it.
        san = _generate.SANITIZERS
        for name in ("werkzeug.utils.safe_join", "werkzeug.security.safe_join", "flask.safe_join"):
            self.assertIn(f"- pattern-not: {name}(...)\n", san, name)
            self.assertIn(f"if {name}($BASE, ..., $X, ...) is None:", san, name)

    def test_url_templates_are_sinks_at_their_leading_part(self):
        sinks = _generate.URL_SINKS
        self.assertIn('- pattern: f"{$U}..."', sinks)
        self.assertIn("- pattern: $U + $R", sinks)
        self.assertNotIn('pattern-not: $X.$M("..." + $Y, ...)', sinks)

    def test_rejecting_guard_requires_the_check_to_dominate(self):
        # `<... c ...>` matches an `and` operand and a negated test, so neither can be a guard.
        self.assertNotIn("<...", _generate.SANITIZERS)
        guard = _generate._guard(["$X not in $C"], "c")
        self.assertIn("if $X not in $C:\n", guard)
        self.assertIn("if $X not in $C or ...:\n", guard)
        self.assertIn("if ... or $X not in $C:\n", guard)
        self.assertIn("if ... or $X not in $C or ...:\n", guard)

    def test_a_guard_clears_only_the_code_after_it(self):
        guard = _generate._guard(["$X not in $C"], "c")
        # Not its own body, where the check failed, and not once $X is assigned again.
        self.assertIn("- pattern-not-inside: |\n              if $X not in $C:\n                  ...\n", guard)
        for form in _generate._GUARD_FORMS:
            self.assertEqual(guard.count("- pattern-not-inside: |\n              " + form.format(c="$X not in $C") + "\n"), 1)
            # The assignment is anchored after the guard ...
            self.assertIn("- pattern-inside: |\n                        " + form.format(c="$X not in $C")
                          + "\n                            ...\n                        ...\n                        $X = $V\n", guard)
        # ... but the region it clears starts at the assignment (or the statement holding it), not at the guard, so
        # the reads between the guard and the assignment stay checked.
        self.assertIn("- pattern-not-inside:\n              patterns:\n                - pattern-either:\n"
                      "                    - pattern-inside: |\n                        $X = $V\n                        ...\n", guard)
        self.assertIn("                    - pattern-inside: |\n                        for $I in $S:\n", guard)

    def test_a_keyword_host_is_its_whole_value(self):
        import re
        for value in ("host", '"api." + host', "DEFAULT if not host else host", "pick(host, (1, [2]))", "f(g([host]))"):
            text = '"https://{host}/x/{id}".format(id=1, host=%s, z=2)' % value
            self.assertEqual(re.search(_generate._unpinned_keyword(0), text).group("U"), value)
        # Too deep to read: no binding at all, never the callee alone.
        self.assertIsNone(re.search(_generate._unpinned_keyword(0), '"https://{host}/".format(host=f(g(h([host]))))'))
        text = '"https://{host}/x/{id}".format(**{"id": uid, "host": h.lower()})'
        self.assertEqual(re.search(_generate._unpinned_keyword(0), text).group("U"), "h.lower()")
        # A dict literal is read by key, so its path entries don't make the whole dict the sink.
        self.assertIsNone(re.search(_generate._UNPINNED_KWARGS, text))
        self.assertEqual(re.search(_generate._UNPINNED_KWARGS, '"https://{host}/".format(**cfg(a))').group("U"), "cfg(a)")


    def test_a_keyword_host_is_a_top_level_argument(self):
        import re
        kw = re.compile(_generate._unpinned_keyword(0))

        def bound(args):
            m = kw.search('"https://{host}/x/{id}".format(%s)' % args)
            return m and m.group("U")

        # A same-named keyword in an earlier argument's nested call doesn't fill the field.
        self.assertEqual(bound("p=enc(host=a), host=h"), "h")
        self.assertIsNone(bound("p=enc(host=a)"))
        self.assertEqual(bound('p=enc(**{"host": a}), host=h'), "h")
        # `host ==` is a comparison, not a keyword, in any argument.
        self.assertEqual(bound("id=1 if host == q else 2, host=h"), "h")
        self.assertIsNone(bound("host == q"))
        # A comma or bracket inside a string doesn't end the value.
        self.assertEqual(bound('host="api," + h'), '"api," + h')
        self.assertEqual(bound("host=PEER if ', (' in h else h, id=1"), "PEER if ', (' in h else h")
        self.assertEqual(bound('id="a,b", host=h'), "h")
        self.assertEqual(bound(r'host="a\",b" + h'), r'"a\",b" + h')
        # Whitespace and newlines between arguments.
        self.assertEqual(bound("\n    id=1,\n    host = h ,\n"), "h")
        # A dict literal is read by key only at the top level.
        self.assertEqual(bound('**{"id": 1, "host": h}'), "h")
        self.assertIsNone(bound('p=f({"host": h})'))


    def test_double_star_kwargs_is_a_top_level_argument(self):
        import re

        def bound(args):
            m = re.search(_generate._UNPINNED_KWARGS, '"https://{host}/x/{n}".format(%s)' % args)
            return m and m.group("U")

        # `**` as an exponent is not an unpacking.
        self.assertIsNone(bound("n=2**k, host=CONST"))
        self.assertIsNone(bound("n=f(a, 2 ** k), host=CONST"))
        self.assertEqual(bound("n=2**k, **params"), "params")
        self.assertEqual(bound("**params"), "params")
        self.assertEqual(bound("n=1,\n    **cfg(a)"), "cfg(a)")
        self.assertIsNone(bound('n="x, **y", host=CONST'))


    def test_request_method_takes_the_url_second(self):
        sinks = _generate.URL_SINKS
        for pat in ("requests.request($METHOD, $U, ...)", "httpx.request($METHOD, $U, ...)",
                    "$C.request($METHOD, $U, ...)", "$C.request(url=$U, ...)"):
            self.assertIn(pat, sinks, pat)
        # The first-positional method list must not include request() or stream(), or the method string is the sink.
        self.assertNotIn("|request", sinks)
        self.assertNotIn("|stream", sinks)
        for pat in ("httpx.stream($METHOD, $U, ...)", "$C.stream($METHOD, $U, ...)", "$C.stream(url=$U, ...)"):
            self.assertIn(pat, sinks, pat)
        self.assertNotIn("requests.stream", sinks)  # requests has no stream()

    def test_a_pinned_template_in_second_place_is_not_a_sink(self):
        sinks = _generate.URL_SINKS
        for t in _generate.TEMPLATES:
            for m in ("request", "stream"):
                self.assertIn(f"- pattern-not: $O.{m}($METHOD, {t}, ...)\n", sinks)
        # Not `$F($METHOD, <template>, ...)`: that would also drop `requests.post(url, f"...")`.
        self.assertNotIn("pattern-not: $F($METHOD", sinks)

    def test_only_the_part_in_the_authority_is_the_sink(self):
        import re
        hole = [re.compile(_generate._unpinned_fstring(k)) for k in range(_generate._HOLES)]

        def holes(s):
            return sorted(m.group("U") for rx in hole for m in rx.finditer(s))

        self.assertEqual(holes('f"https://{HOST}/users/{uid}"'), ["HOST"])
        self.assertEqual(holes('f"https://{sub}.{host}:{port}/x/{uid}"'), ["host", "port", "sub"])
        self.assertEqual(holes('f"{scheme}://{host}/x"'), ["host"])
        self.assertEqual(holes('f"https://api.example.com/users/{uid}"'), [])

        def args(s):
            return [i for i in range(_generate._HOLES) if re.match(_generate._unpinned_format(i), s)]

        self.assertEqual(args('"{}/users/{}"'), [0])
        self.assertEqual(args('"https://{}:{}/users/{}"'), [0, 1])
        self.assertEqual(args('"{}://{}/users"'), [0, 1])
        self.assertEqual(args('"https://{1}/users/{0}"'), [1])
        self.assertEqual(args('"https://api.example.com/orgs/{}"'), [])
        self.assertEqual(args('"/orgs/{}"'), [])

    def test_the_authority_ends_at_a_query_or_fragment(self):
        import re
        hole = [re.compile(_generate._unpinned_fstring(k)) for k in range(_generate._HOLES)]
        for s in ('f"https://api.example.com?next={url}"', 'f"https://example.com#{frag}"'):
            self.assertFalse(any(rx.search(s) for rx in hole), s)
        self.assertFalse([i for i in range(_generate._HOLES) if re.match(_generate._unpinned_format(i), '"https://x.com?{}"')])
        self.assertTrue(re.match(_generate._PINNED_PREFIX, '"https://api.example.com?q="'))


    def test_auto_fields_with_attribute_or_index_access_count(self):
        import re

        def args(s):
            return [i for i in range(_generate._HOLES) if re.match(_generate._unpinned_format(i), s)]

        self.assertEqual(args('"https://{[host]}/x"'), [0])
        self.assertEqual(args('"{.netloc}/users"'), [0])
        self.assertEqual(args('"https://{!s}.{[h]}/x"'), [0, 1])


    def test_named_fields_take_no_positional_argument(self):
        import re

        def args(s):
            return [i for i in range(_generate._HOLES) if re.match(_generate._unpinned_format(i), s)]

        self.assertEqual(args('"{scheme}://{}/x"'), [0])
        self.assertEqual(args('"https://{sub}.{}.{}/x"'), [0, 1])

    def test_nested_format_specs_in_authority_are_matched(self):
        import re

        def args(s):
            return [i for i in range(_generate._HOLES) if re.match(_generate._unpinned_format(i), s)]

        self.assertEqual(args('"{0:{w}}/users/{1}"'), [0])
        self.assertEqual(args('"{0:>{width}}://{1}/x"'), [0, 1])
        self.assertEqual(args('"{:{w}}://{}/x"'), [0, 1])
        self.assertEqual(args('"{scheme:{w}}://{}/x"'), [0])
        self.assertEqual(args('"https://api.example.com/{0:{w}}"'), [])


    def test_a_keyword_that_fills_the_host_is_a_sink(self):
        import re
        kw = [re.compile(_generate._unpinned_keyword(k)) for k in range(_generate._HOLES)]

        def bound(call):
            return sorted({m.group("U") for rx in kw if (m := rx.search(call))})

        self.assertEqual(bound('"https://{host}/api/{id}".format(id=uid, host=h)'), ["h"])
        self.assertEqual(bound('"https://{sub}.{host}/x".format(sub=a, host=req.host)'), ["a", "req.host"])
        self.assertEqual(bound('"https://{host}/users/{uid}".format(host=PEER, uid=u)'), ["PEER"])
        self.assertEqual(bound('"https://api.example.com/{uid}".format(uid=u)'), [])
        self.assertEqual(re.search(_generate._UNPINNED_KWARGS, '"https://{host}/api".format(**params)').group("U"), "params")
        self.assertIsNone(re.search(_generate._UNPINNED_KWARGS, '"https://api.example.com/{id}".format(**params)'))
        sinks = _generate.URL_SINKS
        self.assertIn(json.dumps(_generate._unpinned_keyword(0)), sinks)
        self.assertIn(json.dumps(_generate._UNPINNED_KWARGS), sinks)


    def test_holes_past_the_ones_told_apart_still_sink(self):
        import re
        self.assertTrue(re.search(_generate._OVERFLOW_FSTRING, 'f"https://{a}{b}{c}{d}{host}/x"'))
        self.assertFalse(re.search(_generate._OVERFLOW_FSTRING, 'f"https://{a}{b}{c}{host}/x/{e}"'))
        self.assertTrue(re.match(_generate._OVERFLOW_FORMAT, '"{}{}{}{}://{}/"'))
        self.assertFalse(re.match(_generate._OVERFLOW_FORMAT, '"https://api.example.com/{}/{}/{}/{}/{}"'))
        self.assertIn(json.dumps(_generate._OVERFLOW_FSTRING), _generate.URL_SINKS)
        self.assertIn(json.dumps(_generate._OVERFLOW_FORMAT), _generate.URL_SINKS)


    def test_urlopen_keyword_is_a_sink(self):
        sinks = _generate.URL_SINKS
        self.assertIn("urllib.request.urlopen(url=$U, ...)", sinks)
        self.assertIn("\n              - pattern: urlopen(url=$U, ...)\n", sinks)

    def test_unpinned_host_template_stays_a_sink(self):
        sinks = _generate.URL_SINKS
        # A constant prefix is a sink-exclusion only when it is scheme, host and a slash.
        # `BASE + user` is `$L + $U`; an f-string hole in the authority is a pattern-regex.
        self.assertIn("$L + $U", sinks)
        self.assertIn('pattern-regex: "://', sinks)
        self.assertIn("[a-zA-Z][a-zA-Z0-9+.-]*://", sinks)

    def test_basename_and_path_name_are_not_sanitizers(self):
        san = _generate.SANITIZERS
        for gone in ("os.path.basename(...)", "Path(...).name", "PurePath(...).name"):
            self.assertNotIn(f"- pattern: {gone}", san, gone)
        # Dropping the sanitizer is not enough: taint_assume_safe_functions would still drop the
        # call. The argument's taint has to reach the result.
        text = _generate.rule("r", "c", "m", "")
        self.assertIn("^(.*\\.)?basename$", text)
        self.assertIn("^(.*\\.)?(Pure)?(Posix|Windows)?Path$", text)
        import re
        for cls in ("Path", "PurePath", "PurePosixPath", "PureWindowsPath", "PosixPath", "WindowsPath", "pathlib.PurePosixPath"):
            self.assertTrue(re.match(r"^(.*\.)?(Pure)?(Posix|Windows)?Path$", cls), cls)
        self.assertIn("by-side-effect: false", text)

    def test_conversions_and_path_building_pass_the_value_through(self):
        # taint_assume_safe_functions clears a call's result. These hand back what they were given, so
        # str(root / X), Path(root, X), X.strip() and "/srv/{}".format(X) must stay tainted.
        import re
        props = _generate.PROPAGATORS
        for m in ("strip", "lower", "replace", "joinpath", "with_suffix"):
            self.assertIn(f"- pattern: $X.{m}\n", props, m)
        converts = re.compile(_generate._CONVERTS)
        for name in ("str", "os.fspath", "Path", "pathlib.Path", "PurePosixPath"):
            self.assertTrue(converts.match(name), name)
        for name in ("int", "len", "hash", "safe_join", "os.path.basename"):
            self.assertFalse(converts.match(name), name)
        for m in ("joinpath", "with_name", "format", "join"):
            self.assertIn(f"- pattern: $R.{m}\n", props, m)
        self.assertIn(_generate._CONVERTS, props)
        # semgrep 1.180 fails a whole file on a metavariable-regex inside a propagator's metavariable-pattern.
        self.assertNotIn("metavariable: $M", props)

    def test_resolve_passes_its_path_through(self):
        # taint_assume_safe_functions would clear `p = (root / X).resolve()`; resolving confines nothing.
        self.assertIn("pattern: $X.resolve\n", _generate.PROPAGATORS)


class TokenCompare(unittest.TestCase):
    """token-compare's name regex, read from the rule (the fixtures prove the semgrep side)."""

    def regexes(self):
        import re
        text = (check.HERE / "semgrep" / "token-compare.yml").read_text()
        found = re.findall(r"metavariable: \$[AB]\n\s+regex: '(.*)'$", text, re.MULTILINE)
        self.assertEqual(len(found), 2)
        self.assertEqual(found[0], found[1])  # $A and $B read one regex
        return re.compile(found[0])

    def test_an_exclusion_word_inside_another_word_does_not_hide_a_secret(self):
        rx = self.regexes()
        for name in ("admin_token", "ADMIN_API_KEY", "shared_secret", "SHARED_SECRET", "settings.admin_token",
                     "account_token", "id_token", "x_api_token", "tokenizer_api_token"):
            self.assertTrue(rx.match(name), name)

    def test_counts_limits_hashes_and_names_are_not_secrets(self):
        rx = self.regexes()
        for name in ("max_tokens", "MAX_TOKENS", "maxTokens", "total_tokens", "token_counter", "tokenLength",
                     "token_type", "token_hashes", "password_hash", "hashed_key", "expected_sha256", "token_id",
                     "token.id", "token_expires_at", "TOKEN_TTL", "secret_name", "api_key_prefix",
                     "tokenize.COMMENT", "self.tokenizer", "Tokenizer", "tokenised"):
            self.assertFalse(rx.match(name), name)


class RuleExclusions(unittest.TestCase):
    """What the two rules let pass, read from their regexes, so this holds without semgrep too."""

    def regex(self, rule: str, metavariable: str) -> re.Pattern[str]:
        text = (check.HERE / "semgrep" / f"{rule}.yml").read_text()
        found = set(re.findall(rf"metavariable: {re.escape(metavariable)}\n\s+regex: '(.*)'$", text, re.MULTILINE))
        self.assertEqual(len(found), 1, found)  # every use of it reads one regex
        return re.compile(found.pop().replace("''", "'"))

    def test_only_a_capitalised_member_of_a_token_module_is_a_lexer_constant(self):
        module, member = self.regex("token-compare", "$M"), self.regex("token-compare", "$C")
        for name in ("token", "tokenize"):
            self.assertTrue(module.match(name), name)
        for name in ("settings", "self", "access_token", "tokenizer", "Token", "tokens", "settings.tokens"):
            self.assertFalse(module.match(name), name)
        self.assertTrue(member.match("COMMENT"))
        for name in ("value", "secret", "_raw"):
            self.assertFalse(member.match(name), name)

    def test_a_type_or_kind_is_compared_with_a_token_or_enum_constant(self):
        rx = self.regex("token-compare", "$L")
        for name in ("Token.COMMA", "lexer.Token.COMMA", "token.OP", "Token.Comment.Single", "TOKEN_COMMA",
                     "lexer.TOKEN_COMMA", "AuthMethod.BEARER", "models.Credential.API_KEY"):
            self.assertTrue(rx.match(name), name)
        for name in ("api_token", "token.value", "tokens.ADMIN", "tokens.OP", "API_TOKEN", "settings.API_TOKEN",
                     "client_secret", "Settings.api_token"):
            self.assertFalse(rx.match(name), name)

    def test_only_http_and_https_are_a_scheme_allowlist(self):
        rx = self.regex("urllib-scheme-allowlist", "$SCHEMES")
        for ok in ('("http", "https")', "{'https', 'http'}", '["https"]', 'frozenset({"http", "https"})',
                   "SCHEMES", "config.SCHEMES"):
            self.assertTrue(rx.match(ok), ok)
        for bad in ('("ftp",)', '("http", "https", "file")', '{"file"}', "()", 'frozenset({"data"})'):
            self.assertFalse(rx.match(bad), bad)


def _semgrep_available() -> bool:
    """Whether the command the tests would run exists: $SEMGREP's first word (`uvx --from semgrep semgrep`), else semgrep."""
    cmd = check._cmd("SEMGREP", "semgrep")
    return bool(cmd) and shutil.which(cmd[0]) is not None


def _in_ci() -> bool:
    return os.environ.get("CI", "").lower() in {"1", "true", "yes"} or bool(os.environ.get("GITHUB_ACTIONS"))


class SemgrepProbe(unittest.TestCase):
    def test_semgrep_env_must_name_a_command_that_exists(self):
        for value, there in ((f"{shlex.quote(sys.executable)} -m semgrep", True), ("/nonexistent/semgrep-old", False),
                             ("no-such-command --from semgrep semgrep", False), (" ", False)):
            with self.subTest(value), mock.patch.dict(os.environ, {"SEMGREP": value}):
                self.assertIs(_semgrep_available(), there)


@unittest.skipUnless(_semgrep_available() or _in_ci(), "needs semgrep ($SEMGREP or on PATH); CI sets $SEMGREP")
class ExclusionScan(unittest.TestCase):
    """A positive fixture passes on one hit, so this counts the functions the rule reports in it."""

    def hits(self, rule_id: str, fixture: str) -> int:
        rule = next(r for r in check.load_rules()[0] if r.id == rule_id)
        with tempfile.TemporaryDirectory() as d:
            Path(d, "mod.py").write_text((check.HERE / "fixtures" / rule_id / fixture).read_text())
            return len(check.run_semgrep([rule], Path(d), []))

    def test_every_function_in_the_new_positive_fixtures_is_a_hit(self):
        self.assertEqual(self.hits("token-compare", "positive_type_and_token_fields.py"), 4)
        self.assertEqual(self.hits("token-compare", "positive_token_constants.py"), 4)
        self.assertEqual(self.hits("token-compare", "positive_hmac_constructors.py"), 4)
        self.assertEqual(self.hits("urllib-scheme-allowlist", "positive_scheme_denylist.py"), 3)
        self.assertEqual(self.hits("urllib-scheme-allowlist", "positive_check_not_before.py"), 4)
        self.assertEqual(self.hits("urllib-scheme-allowlist", "negative_check_before.py"), 0)

    def test_unbounded_read_sees_every_whole_body_reader_of_a_route(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "unbounded-read")
        head = "from fastapi import FastAPI, Request\n\napp = FastAPI()\n\n\n"
        reads = ("await request.json()", "await request.form()", "await request.form(max_files=2)",
                 "[c async for c in request.stream()]")
        routes = [f'@app.post("/{n}")\nasync def r{n}(request: Request):\n    return {read}\n' for n, read in enumerate(reads)]
        routes.append('@app.post("/named")\nasync def named(http_request: Request):\n    return await http_request.body()\n')
        text = head + "\n\n".join(routes)
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(text)
            lines = sorted({h.line for h in check.run_semgrep([rule], Path(d), [])})
        want = [n for n, line in enumerate(text.splitlines(), 1) if line.startswith("    return")]
        self.assertEqual(lines, want)

    def test_admin_fail_open_leaves_only_a_whole_opt_out_then_raise_alone(self):
        self.assertEqual(self.hits("admin-fail-open", "negative.py"), 0)
        rule = next(r for r in check.load_rules()[0] if r.id == "admin-fail-open")
        text = (check.HERE / "fixtures" / "admin-fail-open" / "positive.py").read_text()
        with tempfile.TemporaryDirectory() as d:
            Path(d, "mod.py").write_text(text)
            lines = {h.line for h in check.run_semgrep([rule], Path(d), [])}
        found = {f.name for f in ast.walk(ast.parse(text)) if isinstance(f, ast.FunctionDef)
                 and any(f.lineno <= n <= f.end_lineno for n in lines)}
        for name in ("check_caller", "open_before_the_opt_out", "open_after_the_opt_out", "open_in_the_else",
                     "open_on_a_call_that_is_no_opt_out", "open_on_a_method_of_an_opt_out_object"):
            self.assertIn(name, found)


@unittest.skipUnless(_semgrep_available(), "needs semgrep ($SEMGREP or on PATH); CI sets $SEMGREP")
class CortexPrivateImport(unittest.TestCase):
    """The positive fixture passes on one hit, so this holds every import shape in it."""

    def scan(self, files: dict[str, str]) -> list[check.Hit]:
        rule = next(r for r in check.load_rules()[0] if r.id == "cortex-private-import")
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                Path(d, name).parent.mkdir(parents=True, exist_ok=True)
                Path(d, name).write_text(text)
            return check.run_semgrep([rule], Path(d), [])

    def test_every_import_in_the_positive_fixture_is_a_hit(self):
        text = (check.HERE / "fixtures" / "cortex-private-import" / "positive.py").read_text()
        want = [n for n, line in enumerate(text.splitlines(), 1) if "argus_cortex" in line]
        self.assertEqual(sorted({h.line for h in self.scan({"app.py": text})}), want)

    def test_each_private_name_in_a_list_over_several_lines_is_its_own_hit(self):
        text = ("from argus_cortex.net import (\n    plaintext_credential_host,\n    _opener,\n"
                "    _kept,  # nosemgrep: cortex-private-import until cortex 0.24\n    _new as new,\n)\n")
        self.assertEqual([(h.line, h.text) for h in self.scan({"app.py": text})], [(3, "_opener,"), (5, "_new as new,")])

    def test_cortex_itself_and_a_reasoned_exemption_are_left_alone(self):
        line = "from argus_cortex.moderation._http import post_json"
        hits = self.scan({"src/argus_cortex/moderation/ocr.py": line + "\n",
                          "kept.py": line + "  # nosemgrep: cortex-private-import until cortex 0.24\n",
                          "app.py": line + "\n"})
        self.assertEqual([h.path for h in hits], ["app.py"])


@unittest.skipUnless(_semgrep_available(), "needs semgrep ($SEMGREP or on PATH); CI sets $SEMGREP")
class CortexUtilCopyDecorated(unittest.TestCase):
    def test_the_hit_and_its_waiver_are_on_the_def_line(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "cortex-util-copy")
        method = "    @staticmethod\n    @lru_cache\n    def sha256_file(path):{}\n        return hashlib.sha256(path.read_bytes()).hexdigest()\n"
        with tempfile.TemporaryDirectory() as d:
            for name, waiver in (("app.py", ""), ("kept.py", "  # nosemgrep: cortex-util-copy its own chunk size")):
                Path(d, name).write_text("import hashlib\nfrom functools import lru_cache\nclass A:\n" + method.format(waiver))
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual([(h.path, h.text) for h in hits], [("app.py", "def sha256_file(path):")])


@unittest.skipUnless(_semgrep_available(), "needs semgrep ($SEMGREP or on PATH); CI sets $SEMGREP")
class EveryPositiveCase(unittest.TestCase):
    """The positive fixture passes on one hit, so these hold each function in it."""

    def test_each_function_in_the_positive_fixture_is_a_hit(self):
        for rule_id in ("subprocess-timeout", "unbounded-read"):
            rule = next(r for r in check.load_rules()[0] if r.id == rule_id)
            text = (check.HERE / "fixtures" / rule_id / "positive.py").read_text()
            with tempfile.TemporaryDirectory() as d:
                Path(d, "app.py").write_text(text)
                lines = {h.line for h in check.run_semgrep([rule], Path(d), [])}
            for fn in ast.parse(text).body:
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    with self.subTest(rule=rule_id, function=fn.name):
                        self.assertTrue(lines & set(range(fn.lineno, fn.end_lineno + 1)))


@unittest.skipUnless(_semgrep_available(), "needs semgrep ($SEMGREP or on PATH); CI sets $SEMGREP")
class TaintFixtures(unittest.TestCase):
    """The taint rules against their fixtures: each positive file is one bypass the sanitizers must not clear."""

    def test_taint_rules_hold_on_their_fixtures(self):
        rules = [r for r in check.load_rules()[0] if r.id in ("request-path-to-fs", "request-url-outbound", "data-path-join")]
        self.assertEqual(len(rules), 3)
        for res in check.fixtures(rules):
            self.assertTrue(res["ok"], f"{res['rule']}: {res['note']}")

    def test_the_else_and_elif_of_a_compound_is_within_are_unchecked(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-path-to-fs")
        text = (check.HERE / "fixtures" / rule.id / "positive_within_compound_else.py").read_text()
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(text)
            lines = sorted({h.line for h in check.run_semgrep([rule], Path(d), [])})
        self.assertEqual(lines, [n for n, ln in enumerate(text.splitlines(), 1) if "FileResponse(p)" in ln])

    def test_a_lexical_commonpath_guard_and_a_tainted_safe_join_base_confine_nothing(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-path-to-fs")
        text = (check.HERE / "fixtures" / rule.id / "positive_guard_that_confines_nothing.py").read_text()
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(text)
            lines = sorted({h.line for h in check.run_semgrep([rule], Path(d), [])})
        self.assertEqual(lines, [n for n, ln in enumerate(text.splitlines(), 1) if "return FileResponse(" in ln])

    def test_cortex_safe_join_checks_the_path_not_its_root(self):
        heads = {
            "request-path-to-fs": "from fastapi import FastAPI\n\napp = FastAPI()\n\n\n@app.get('/f/{x}')\ndef f(x: str):\n",
            "data-path-join": "import json\n\n\ndef f(text):\n    x = json.loads(text)['folder']\n",
        }
        for rule in [r for r in check.load_rules()[0] if r.id in heads]:
            for call, hits in (("fs.safe_join(x, 'index.json')", 1), ("fs.safe_join('/srv', x)", 0)):
                with self.subTest(rule=rule.id, call=call), tempfile.TemporaryDirectory() as d:
                    code = f"from argus_cortex import fs\n{heads[rule.id]}    {call}\n    return open('/srv/' + x).read()\n"
                    Path(d, "app.py").write_text(code)
                    self.assertEqual(len(check.run_semgrep([rule], Path(d), [])), hits)

    def test_a_request_key_into_a_fixed_table_is_not_a_path(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-path-to-fs")
        head = ("from fastapi import FastAPI, Request\n\napp = FastAPI()\nPATHS = {'a': '/srv/a'}\n\n\n"
                "@app.get('/f')\ndef f(request: Request):\n")
        for expr, hits in (("PATHS[request.query_params['k']]", 0), ("request.query_params['k']", 1)):
            with self.subTest(expr), tempfile.TemporaryDirectory() as d:
                Path(d, "app.py").write_text(f"{head}    return open({expr})\n")
                self.assertEqual(len(check.run_semgrep([rule], Path(d), [])), hits)

    def test_a_move_or_link_destination_is_a_sink(self):
        # `src.rename(root / dest)` writes wherever dest points; a string's two-argument replace() is no file call.
        rule = next(r for r in check.load_rules()[0] if r.id == "request-path-to-fs")
        code = (
            "import os\nfrom pathlib import Path\nfrom fastapi import FastAPI\n\napp = FastAPI()\nROOT = Path('/srv')\n\n\n"
            "@app.post('/m/{dest}')\ndef move(dest: str):\n"
            "    (ROOT / 'in').rename(ROOT / dest)\n"  # line 11
            "    (ROOT / 'in').replace(ROOT / dest)\n"
            "    (ROOT / 'in').symlink_to(ROOT / dest)\n"
            "    (ROOT / 'in').hardlink_to(ROOT / dest)\n"
            "    os.rename(ROOT / 'in', ROOT / dest)\n"
            "    os.replace(ROOT / dest, ROOT / 'out')\n"  # line 16
            "    return 'x'.replace(dest, '')\n"
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual(sorted(h.line for h in hits), [11, 12, 13, 14, 15, 16])

    def test_url_rule_does_not_trust_name_only_safe_join_or_safe_name(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-url-outbound")
        code = (
            "import requests\nfrom fastapi import FastAPI\n\napp = FastAPI()\nBASE = 'https://ex.com'\n\n\n"
            "@app.get('/a')\ndef a(url: str):\n    safe_join(BASE, url)\n    requests.get(url)\n\n"
            "@app.get('/b')\ndef b(url: str):\n    safe_name(url)\n    requests.get(url)\n\n"
            "@app.get('/c')\ndef c(url: str):\n    safe_path(url)\n    requests.get(url)\n"
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual(sorted(h.line for h in hits), [11, 16, 21])

    def test_hardlink_to_and_symlink_to_taint_receiver(self):
        code = (
            "import json\nfrom pathlib import Path\nfrom fastapi import FastAPI\n\n"
            "app = FastAPI()\nROOT = Path('/srv')\nSAFE_TARGET = Path('/srv/ok')\n\n\n"
            "@app.post('/l')\ndef link(name: str):\n"
            "    p = ROOT / name\n    p.hardlink_to(SAFE_TARGET)\n    p.symlink_to(SAFE_TARGET)\n\n"
            "def data_link(text: str):\n"
            "    p = ROOT / json.loads(text)['name']\n    p.hardlink_to(SAFE_TARGET)\n    p.symlink_to(SAFE_TARGET)\n"
        )
        rules = {r.id: r for r in check.load_rules()[0]}
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            req_hits = check.run_semgrep([rules["request-path-to-fs"]], Path(d), [])
            data_hits = check.run_semgrep([rules["data-path-join"]], Path(d), [])
        self.assertEqual(sorted(h.line for h in req_hits), [13, 14])
        self.assertEqual(sorted(h.line for h in data_hits), [18, 19])

    def test_allowlist_body_cancelled_by_other_rebindings(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-path-to-fs")
        code = (
            "from pathlib import Path\nfrom fastapi import FastAPI\n\n"
            "app = FastAPI()\nALLOWED = {'a', 'b'}\nROOT = Path('/srv')\n\n"
            "@app.get('/aug')\ndef aug(name: str, other: str):\n"
            "    if name in ALLOWED:\n        name += other\n        open(ROOT / name)\n\n"
            "@app.get('/t1')\ndef t1(name: str, other: str):\n"
            "    if name in ALLOWED:\n        name, _ = (other, '')\n        open(ROOT / name)\n\n"
            "@app.get('/t2')\ndef t2(name: str, other: str):\n"
            "    if name in ALLOWED:\n        _, name = ('', other)\n        open(ROOT / name)\n\n"
            "@app.get('/for')\ndef fl(name: str, other: str):\n"
            "    if name in ALLOWED:\n        for name in [other]:\n            open(ROOT / name)\n\n"
            "@app.get('/with')\ndef wm(name: str, other: str):\n"
            "    if name in ALLOWED:\n        with other as name:\n            open(ROOT / name)\n\n"
            "@app.get('/wal')\ndef wal(name: str, other: str):\n"
            "    if name in ALLOWED:\n        if (name := other):\n            open(ROOT / name)\n"
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual(sorted(h.line for h in hits), [12, 18, 24, 30, 36, 42])

    def test_only_argus_cortex_fs_clears_a_data_path(self):
        # The same call clears the value when it is cortex's and nothing when it is a local function of that name.
        rule = next(r for r in check.load_rules()[0] if r.id == "data-path-join")
        body = (
            "\n\ndef read(root: Path, text: str) -> str:\n"
            "    name = json.loads(text)['id']\n"
            "    safe_name(name)\n"
            "    return (root / name).read_text()\n"  # line 8 in both files
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "cortex.py").write_text("import json\nfrom pathlib import Path\nfrom argus_cortex.fs import safe_name" + body)
            Path(d, "local.py").write_text("import json\nfrom pathlib import Path\nfrom mylib import safe_name" + body)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual([(h.path, h.line) for h in hits], [("local.py", 8)])

    def test_a_data_path_under_scripts_or_in_a_test_is_skipped(self):
        # ai-code-auditor#791: by path only. The same join fires everywhere else, a module named scripts.py included.
        # exclude=() so the rule's own paths do the skipping, not check.py's EXCLUDE.
        rule = next(r for r in check.load_rules()[0] if r.id == "data-path-join")
        code = ("import json\nfrom pathlib import Path\n\n\ndef read(root: Path, text: str) -> str:\n"
                "    name = json.loads(text)['file']\n    return (root / name).read_text()\n")
        skipped = ["scripts/a.py", "tools/scripts/b.py", "tests/c.py", "test_d.py", "src/e_test.py", "conftest.py"]
        reported = ["src/f.py", "src/scripts.py", "scripts_g.py"]
        with tempfile.TemporaryDirectory() as d:
            for rel in skipped + reported:
                Path(d, rel).parent.mkdir(parents=True, exist_ok=True)
                Path(d, rel).write_text(code)
            hits = check.run_semgrep([rule], Path(d), [], exclude=())
        self.assertEqual(sorted(h.path for h in hits), sorted(reported))


LABELLED = """services:
  argus-widget:
    build: .
    ports: ["127.0.0.1:8199:8199"]  # loopback, so compose-loopback stays silent here
    labels:
      argus.peer: widget
      argus.service: argus-widget
      argus.health: /health
      argus.port: "8199"
"""
INSTALLED = """from argus_cortex.service import install_health
from fastapi import FastAPI

app = FastAPI()
install_health(app, service="argus-widget")
"""


@unittest.skipUnless(_semgrep_available(), "needs semgrep ($SEMGREP or on PATH); CI sets $SEMGREP")
class ServiceDirectory(unittest.TestCase):
    """service-peer-label and handrolled-health against small repos (argus-cortex#212)."""

    def hits(self, files: dict[str, str]) -> list[tuple[str, str, str]]:
        rules = [r for r in check.load_rules()[0] if r.id in (check.PEER_LABEL, "handrolled-health")]
        self.assertEqual(len(rules), 2)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for rel, text in files.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text)
            return [(h.rule, h.path, h.text) for h in check.scan(root, rules=rules)]

    def test_a_labelled_service_with_install_health_passes(self):
        self.assertEqual(self.hits({"compose.yaml": LABELLED, "src/argus_widget/server.py": INSTALLED}), [])

    def test_a_repo_with_no_compose_file_has_nothing_to_label(self):
        self.assertEqual(self.hits({"src/argus_widget/server.py": INSTALLED}), [])

    def test_an_unlabelled_service_container_fails(self):
        compose = LABELLED.replace("      argus.peer: widget\n", "")
        self.assertEqual(self.hits({"docker-compose.yaml": compose}),
                         [(check.PEER_LABEL, "docker-compose.yaml", "argus-widget:")])

    def test_an_allowlisted_container_passes_and_a_plain_comment_does_not(self):
        compose = LABELLED + (
            "  postgres:  # nosemgrep: service-peer-label  third-party image\n"
            "    image: postgres:17\n"
            "  trainer:  # nosemgrep: service-peer-label  one-shot trainer, serves nothing\n"
            "    build: .\n"
            "    profiles: [train]\n"
            "  ollama:  # third-party\n"
            "    image: ollama/ollama:0.12.0\n")
        self.assertEqual(self.hits({"compose.yaml": compose}),
                         [(check.PEER_LABEL, "compose.yaml", "ollama: # third-party")])

    def test_a_baselined_container_passes_check(self):
        compose = LABELLED + "  kubo:\n    image: ipfs/kubo:v0.43.1\n"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "compose.yaml").write_text(compose)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(check.main(["check", "--root", d]), 1)
                self.assertEqual(check.main(["baseline", "--root", d]), 0)
                self.assertEqual(check.main(["check", "--root", d]), 0)
            written = json.loads((Path(d) / check.BASELINE).read_text())
            self.assertEqual([e["text"] for e in written["entries"]], ["kubo:"])
            self.assertIn(check.PEER_LABEL, written["rules"])

    def test_an_overlay_entry_is_the_service_its_base_file_labels(self):
        overlay = "services:\n  argus-widget:\n    build:\n      context: ../argus-widget\n"
        self.assertEqual(self.hits({"compose.yaml": LABELLED, "compose.build.yaml": overlay}), [])
        # Without a labelled base beside it, or with the base in another directory, it is an unlabelled service.
        want = [(check.PEER_LABEL, "compose.build.yaml", "argus-widget:")]
        self.assertEqual(self.hits({"compose.build.yaml": overlay}), want)
        self.assertEqual(self.hits({"stack/compose.yaml": LABELLED, "compose.build.yaml": overlay}), want)

    def test_other_yaml_with_a_services_key_is_not_a_compose_file(self):
        workflow = "jobs:\n  test:\n    services:\n      postgres:\n        image: postgres:17\n"
        self.assertEqual(self.hits({".github/workflows/ci.yml": workflow, "config.yaml": LABELLED.replace(
            "      argus.peer: widget\n", "")}), [])
        # Nor is a workflow whose own name says compose: its `services` are job containers.
        self.assertEqual(self.hits({".github/workflows/compose-smoke.yml": workflow}), [])

    def test_a_hand_rolled_health_route_fails(self):
        app = ("from fastapi import FastAPI\n\napp = FastAPI()\n\n\n"
               '@app.get("/health")\ndef health():\n    return {"status": "ok"}\n')
        self.assertEqual(self.hits({"src/argus_widget/server.py": app}),
                         [("handrolled-health", "src/argus_widget/server.py", '@app.get("/health")')])

    def test_install_health_behind_an_asgi_guard_passes(self):
        # argus-echo's shape: a guard in front of the app answers its own 503 body; install_health serves the route.
        guard = INSTALLED + (
            "\n\nclass Guard:\n"
            "    def __init__(self, inner):\n        self.inner = inner\n\n"
            "    async def __call__(self, scope, receive, send):\n"
            '        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"] == "/health":\n'
            "            pass\n"
            "        await self.inner(scope, receive, send)\n")
        self.assertEqual(self.hits({"engines/widget/server.py": guard}), [])


class PathAndTimeout(unittest.TestCase):
    def test_line_refuses_path_escaping_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            outside = parent / "outside.txt"
            outside.write_text("SECRET\n", encoding="utf-8")
            root = parent / "repo"
            root.mkdir()
            (root / "link.py").symlink_to(outside)
            self.assertEqual(check._line(root, "../outside.txt", 1), "")
            self.assertEqual(check._line(root, "link.py", 1), "")

    def test_run_ruff_passes_timeout(self):
        import subprocess
        from unittest import mock

        rule = next(r for r in check.load_rules()[0] if r.tool == "ruff")
        fake = subprocess.CompletedProcess([], 0, "[]", "")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(check.subprocess, "run", return_value=fake) as run_mock:
                check.run_ruff([rule], Path(tmp), [])
        timeout = run_mock.call_args.kwargs.get("timeout")
        self.assertIsInstance(timeout, (int, float))
        self.assertGreater(timeout, 0)

    def test_semgrep_gets_a_longer_rule_timeout_and_never_gives_up_on_a_file(self):
        # At semgrep's defaults (5 s, then the file is dropped after 3 rules) large files went unchecked.
        import subprocess
        from unittest import mock

        rule = next(r for r in check.load_rules()[0] if r.tool == "semgrep")
        fake = subprocess.CompletedProcess([], 0, '{"results": []}', "")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(check.subprocess, "run", return_value=fake) as run_mock:
                check.run_semgrep([rule], Path(tmp), [])
        cmd = run_mock.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--timeout") + 1], str(check.SEMGREP_RULE_TIMEOUT))
        self.assertGreater(check.SEMGREP_RULE_TIMEOUT, 5)
        self.assertLess(check.SEMGREP_RULE_TIMEOUT, check.TOOL_TIMEOUT)
        self.assertEqual(cmd[cmd.index("--timeout-threshold") + 1], "0")
        self.assertEqual(run_mock.call_args.kwargs.get("timeout"), check.TOOL_TIMEOUT)

    def test_fixtures_refuses_rule_id_escaping_fixtures_root(self):
        for bad_id in ("../escape", "/tmp/evil"):  # noqa: S108 a rule id, never opened
            rule = check.Rule(
                id=bad_id, cls="test", tool="ruff", severity="MEDIUM", message="desc", codes=("E",), kind="guard"
            )
            res = check.fixtures([rule])
            self.assertEqual(len(res), 1)
            self.assertFalse(res[0]["ok"])
            self.assertIn("outside fixtures root", res[0]["note"])


class Batch3Semgrep(unittest.TestCase):
    def test_cortex_util_copy_ignores_unrelated_cortex_calls(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "cortex-util-copy")
        code = (
            "import argus_cortex\n"
            "from datetime import datetime, timezone\n\n"
            "def utc_now():\n"
            "    argus_cortex.other()\n"
            "    return datetime.now(timezone.utc)\n"
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual([h.line for h in hits], [4])

    def test_url_validator_does_not_clear_taint_when_result_is_captured_or_branched(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-url-outbound")
        code = (
            "import requests\nfrom fastapi import FastAPI\n\napp = FastAPI()\n\n"
            "@app.get('/a')\ndef captured(url: str):\n    ok = validate_url(url)\n    requests.get(url)\n\n"
            "@app.get('/b')\ndef branched(url: str):\n    if validate_url(url):\n        pass\n    requests.get(url)\n\n"
            "@app.get('/c')\ndef standalone(url: str):\n    validate_url(url)\n    requests.get(url)\n\n"
            "@app.get('/d')\ndef returned(url: str):\n    requests.get(validate_url(url))\n"
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual(sorted(h.line for h in hits), [9, 15])

    def test_disallowed_container_does_not_sanitize_path_body(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-path-to-fs")
        code = (
            "from pathlib import Path\nfrom fastapi import FastAPI\n\n"
            "app = FastAPI()\nROOT = Path('/srv')\nDISALLOWED = {'secret'}\nALLOWED = {'ok'}\n\n"
            "@app.get('/bad')\ndef bad(name: str):\n    if name in DISALLOWED:\n        return open(ROOT / name).read()\n\n"
            "@app.get('/good')\ndef good(name: str):\n    if name in ALLOWED:\n        return open(ROOT / name).read()\n"
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual([h.line for h in hits], [12])

    def test_malformed_baseline_in_baseline_rules_returns_usage_error(self):
        import io
        from contextlib import redirect_stderr
        from unittest import mock

        with tempfile.TemporaryDirectory() as d:
            Path(d, "baseline.json").write_text('{"entries": []}', encoding="utf-8")
            err = io.StringIO()
            with mock.patch.object(check, "load_rules", return_value=([], {})), \
                    mock.patch.object(check, "scan", return_value=[]), \
                    mock.patch.object(check, "baseline_rules", side_effect=ValueError("bad rules")), \
                    redirect_stderr(err):
                code = check.main(["check", "--root", d, "--baseline", "baseline.json"])
        self.assertEqual(code, 2)
        self.assertIn("bad rules", err.getvalue())


class Batch5Semgrep(unittest.TestCase):
    def test_flask_request_sources_reach_outbound_url(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-url-outbound")
        code = (
            "import requests\n"
            "def f(request):\n"
            "    requests.get(request.json['url'])\n"
            "    requests.get(request.data)\n"
            "    requests.get(request.get_data())\n"
            "    requests.get(request.full_path)\n"
            "    requests.get(request.view_args['url'])\n"
            "    requests.get(request.base_url)\n"
            "    requests.get(request.host)\n"
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual(sorted(h.line for h in hits), [3, 4, 5, 6, 7, 8, 9])

    def test_path_sinks_cover_keyword_args_and_os_fs_calls(self):
        rule = next(r for r in check.load_rules()[0] if r.id == "request-path-to-fs")
        code = (
            "import os\n"
            "from fastapi import FastAPI\n"
            "from fastapi.responses import FileResponse\n"
            "from flask import send_file\n"
            "app = FastAPI()\n"
            "@app.get('/a')\n"
            "def kw(p: str):\n"
            "    open(file=p)\n"
            "    FileResponse(path=p)\n"
            "    send_file(path_or_file=p)\n"
            "@app.get('/b')\n"
            "def calls(p: str):\n"
            "    os.stat(p)\n"
            "    os.listdir(p)\n"
            "    os.path.exists(p)\n"
            "    os.makedirs(p)\n"
        )
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(code)
            hits = check.run_semgrep([rule], Path(d), [])
        self.assertEqual(sorted(h.line for h in hits), [8, 9, 10, 13, 14, 15, 16])


class Batch5Rules(unittest.TestCase):
    """What the rules' text lets pass, so these hold without semgrep; Batch5Scan runs the same cases through it."""

    regex = RuleExclusions.regex

    def test_a_type_compared_with_a_settings_constant_is_a_credential_check(self):
        rx = self.regex("token-compare", "$L")
        for name in ("settings.tokens.ADMIN", "Config.API_TOKEN", "app.settings.Token.ADMIN", "secrets.TOKEN_ADMIN",
                     "self.config.Tokens.ADMIN", "Settings.TOKEN_ADMIN", "os.environ.TOKEN_ADMIN", "cfg.tokens.ADMIN"):
            self.assertFalse(rx.match(name), name)
        # A lexer or an enum that only sounds like one is still exempt.
        for name in ("Token.COMMA", "lexer.Token.COMMA", "AuthMethod.API_KEY", "ConfigKind.TOKEN", "Environment.PROD",
                     "envelope.Token.COMMA"):
            self.assertTrue(rx.match(name), name)

    def test_a_record_copy_is_not_a_path_replace(self):
        receiver, argument = self.regex("cortex-util-copy", "$P"), self.regex("cortex-util-copy", "$Q")
        for name in ("dataclasses", "copy"):
            self.assertFalse(receiver.match(name), name)
        for name in ("tmp", "self.tmp", "path.with_suffix('.tmp')", "copy_path", "dataclasses_dir"):
            self.assertTrue(receiver.match(name), name)
        self.assertFalse(argument.match("**changes"))
        self.assertFalse(argument.match("*args"))
        self.assertTrue(argument.match("path"))

    def test_a_named_scheme_constant_set_in_the_file_must_be_http_only(self):
        text = (check.HERE / "semgrep" / "urllib-scheme-allowlist.yml").read_text()
        # Every `not in $SCHEMES` check is held to the constant's own assignment.
        held = len(re.findall(r"\$SCHEMES = \$VALUE\n\s+\.\.\.\n", text))
        self.assertEqual(text.count("not in $SCHEMES ...>:"), held)
        self.assertGreater(held, 0)
        wide = self.regex("urllib-scheme-allowlist", "$VALUE")  # matches a value that is not an http(s)-only literal
        for value in ('("http", "https", "file")', 'frozenset({"https", "ftp"})', "load_schemes()", "OTHER", "()"):
            self.assertTrue(wide.match(value), value)
        for value in ('("http", "https")', "{'https'}", 'frozenset({"http", "https"})', '["https", "http"]'):
            self.assertFalse(wide.match(value), value)

    def test_a_scheme_helper_returns_the_url_it_checked(self):
        text = (check.HERE / "semgrep" / "urllib-scheme-allowlist.yml").read_text()
        helpers = re.findall(r"def \$HELPER\(\.\.\.\):\n(?:\s+.*\n)*?\s+if <\.\.\. <\.\.\. (\S+)\.scheme \.\.\.>.*\n"
                             r"\s+\.\.\.\n\s+\.\.\.\n\s+(.*)\n", text)
        self.assertGreater(len(helpers), 0)
        self.assertNotIn("$X.scheme", text)  # no check on just any object
        for checked, after in helpers:
            self.assertIn(checked, ("$PARSE($U)", "$P"))
            self.assertIn(after, ("return <... $U ...>", "return <... $P ...>"), after)
        self.assertEqual(len(helpers), text.count("def $HELPER(...):"))

    def test_a_local_literal_is_assigned_before_the_check_and_unchanged(self):
        body = _generate._in_allowlist_body()
        for lit in _generate._LITERALS:
            # The read is in the code after the assignment, not merely in a function that holds one.
            self.assertIn(f"              - pattern-inside: |\n                  $C = {lit}\n                  ...\n", body)
        for change in ("$C += $V", "$C |= $V", "del $C"):
            self.assertIn(f"                - pattern-inside: |\n                    {change}\n                    ...\n", body)
            self.assertIn(f"                    if $COND:\n                        ...\n                        {change}\n", body)
        self.assertIn("                        if $COND:\n                            ...\n                            $C = $NEW\n", body)
        # A plain reassignment is read at any depth after the literal, in whatever statement it sits (a `try` with a
        # tuple handler, a `match` arm), as it was before the check was ordered.
        for lit in _generate._LITERALS:
            self.assertIn(f"                    - pattern-inside: |\n                        $C = {lit.replace('$L', '$R')}\n"
                          "                        ...\n                        $C = $NEW\n                        ...\n", body)
        # A literal's own metavariables: one shared with `$X = $V` or `except $E:` would have to be the same code there.
        used = set(re.findall(r"\$[A-Z]+", " ".join(_generate._LITERALS)))
        others = set(re.findall(r"\$[A-Z]+", " ".join(_generate._ASSIGNED + _generate._EXTRA_REBIND_STMTS)))
        self.assertEqual(used & others, set())

    def test_baseline_rules_and_read_baseline_reject_non_object_json(self):
        with tempfile.TemporaryDirectory() as d:
            for raw in ("[]", '"hello"', "42"):
                p = Path(d) / "base.json"
                p.write_text(raw, encoding="utf-8")
                with self.subTest(raw=raw):
                    with self.assertRaisesRegex(ValueError, "must be an object"):
                        check.baseline_rules(p)
                    with self.assertRaisesRegex(ValueError, "must be an object"):
                        check.read_baseline(p)

    def test_path_sinks_exclude_two_arg_str_replace(self):
        self.assertNotIn("replace", _generate._PATH_METHODS)
        self.assertIn("- pattern: $P.replace($DST)", _generate.PATH_SINKS)
        self.assertIn("- pattern: $P.replace($DST)", _generate.DATA_SINKS)

    def test_relative_to_sanitizer_rejects_swallowed_try_except(self):
        text = (check.HERE / "semgrep" / "request-path-to-fs.yml").read_text()
        self.assertIn("- pattern: $X.resolve(...).relative_to(...)", text)
        self.assertIn("- pattern: $X.relative_to(...)", text)
        for pat in ("- pattern: $X.resolve(...).relative_to(...)", "- pattern: $X.relative_to(...)"):
            after = text.split(pat, 1)[1].split("- focus-metavariable: $X", 1)[0]
            self.assertIn("pattern-not-inside:", after, pat)
            self.assertIn("except $E as $N:", after, pat)

    def test_urllib_validator_requires_leaving_and_literal_checks_reassignment(self):
        text = (check.HERE / "semgrep" / "urllib-scheme-allowlist.yml").read_text()
        # Literal exemption excludes later reassignment to a non-literal
        lit_block = text.split("$URL = $LITERAL", 1)[1].split("# urlopen(Request(...))", 1)[0]
        self.assertIn("$URL = $OTHER", lit_block)
        # Validator-first exemption requires raise or sys.exit, not a bare ellipsis body
        val_block = text.split("def $HELPER($U, ...):", 1)[1]
        self.assertIn("raise ...", val_block)
        self.assertIn("sys.exit(...)", val_block)

    def test_unbounded_read_narrows_stream_if_and_catches_tar_none_or_negative(self):
        text = (check.HERE / "semgrep" / "unbounded-read.yml").read_text()
        self.assertNotIn("if $COND:\n                          ...", text)
        self.assertIn("if <... len($B) ...>:", text)
        self.assertIn(".read(None)", text)
        self.assertIn("comparison: $N < 0", text)

    def test_load_rules_rejects_string_codes(self):
        with tempfile.TemporaryDirectory() as d:
            cat = Path(d) / "catalogue.toml"
            cat.write_text(
                '[[rules]]\nid = "r"\nclass = "c"\ntool = "ruff"\nmessage = "m"\ncodes = "S603"\n',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "list of strings"):
                check.load_rules(cat)

    def test_admin_fail_open_matches_additional_credential_names(self):
        text = (check.HERE / "semgrep" / "admin-fail-open.yml").read_text(encoding="utf-8")
        found = set(re.findall(r"regex: (\(\?i\)\^\[\\w\.\]\*\(token.*)$", text, re.MULTILINE))
        self.assertEqual(len(found), 1, found)  # every use of it reads one regex
        rx = re.compile(found.pop())
        for name in ("password", "passwd", "credential", "expected", "admin_key", "api_token"):
            self.assertIsNotNone(rx.match(name), name)


@unittest.skipUnless(_semgrep_available(), "needs semgrep ($SEMGREP or on PATH); CI sets $SEMGREP")
class Batch5Scan(unittest.TestCase):
    """A positive fixture passes on one hit, so these hold every case in the batch's fixtures."""

    def lines(self, rule_id: str, fixture: str) -> tuple[str, set[int]]:
        rule = next(r for r in check.load_rules()[0] if r.id == rule_id)
        text = (check.HERE / "fixtures" / rule_id / fixture).read_text()
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(text)
            return text, {h.line for h in check.run_semgrep([rule], Path(d), [])}

    def assert_every_function_hit(self, rule_id: str, fixture: str, helpers: tuple[str, ...] = ()) -> None:
        text, lines = self.lines(rule_id, fixture)
        functions = [f for f in ast.parse(text).body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.assertGreater(len(functions), len(helpers))
        for fn in functions:
            with self.subTest(rule=rule_id, fixture=fixture, function=fn.name):
                hit = bool(lines & set(range(fn.lineno, fn.end_lineno + 1)))
                self.assertEqual(hit, fn.name not in helpers)

    def test_a_type_compared_with_a_settings_constant_is_reported(self):
        self.assert_every_function_hit("token-compare", "positive_type_from_settings.py")
        self.assertEqual(self.lines("token-compare", "negative_lexer_constants.py")[1], set())

    def test_a_record_copy_under_a_write_name_is_not_reported(self):
        self.assertEqual(self.lines("cortex-util-copy", "negative.py")[1], set())
        text, lines = self.lines("cortex-util-copy", "positive.py")
        fn = next(f for f in ast.parse(text).body if getattr(f, "name", "") == "write_atomic_record")
        self.assertIn(fn.lineno, lines)  # the rename beside the copy is still one

    def test_or_404_clears_a_url_for_a_lookup_only(self):
        self.assert_every_function_hit("request-url-outbound", "positive_or_404_not_a_lookup.py")
        self.assertEqual(self.lines("request-url-outbound", "negative_lookup_or_404.py")[1], set())

    def test_a_wide_named_scheme_constant_is_reported(self):
        self.assert_every_function_hit("urllib-scheme-allowlist", "positive_named_constant_wide.py",
                                       helpers=("_endpoint", "_require"))
        self.assertEqual(self.lines("urllib-scheme-allowlist", "negative_named_constant.py")[1], set())

    def test_a_helper_that_returns_another_url_is_reported(self):
        self.assert_every_function_hit("urllib-scheme-allowlist", "positive_helper_returns_other_url.py",
                                       helpers=("_callback", "_mirror", "_later"))
        for fixture in ("negative_helper_returns_checked_url.py", "negative_lightbox71.py"):
            self.assertEqual(self.lines("urllib-scheme-allowlist", fixture)[1], set(), fixture)

    def test_a_local_literal_assigned_later_or_changed_is_reported(self):
        for fixture in ("positive_local_literal_assigned_later.py", "positive_local_literal_changed.py"):
            self.assert_every_function_hit("request-path-to-fs", fixture)
        self.assertEqual(self.lines("request-path-to-fs", "negative_local_literal.py")[1], set())

    def test_relative_to_swallowed_in_try_except_is_reported(self):
        self.assert_every_function_hit("request-path-to-fs", "positive_relative_to_swallowed.py")
        self.assert_every_function_hit("request-path-to-fs", "positive_relative_to_handlers.py")
        for fixture in ("negative_relative_to_reraised.py", "negative_relative_to_handlers.py"):
            self.assertEqual(self.lines("request-path-to-fs", fixture)[1], set(), fixture)

    def test_urllib_validator_that_only_logs_and_reassigned_literal_are_reported(self):
        self.assert_every_function_hit("urllib-scheme-allowlist", "positive_validator_logs_only.py",
                                       helpers=("_check_log_only",))
        self.assert_every_function_hit("urllib-scheme-allowlist", "positive_literal_reassigned.py")
        self.assertEqual(self.lines("urllib-scheme-allowlist", "negative_validator.py")[1], set())
        self.assertEqual(self.lines("urllib-scheme-allowlist", "negative_literal.py")[1], set())
        self.assertEqual(self.lines("urllib-scheme-allowlist", "negative_literal_order.py")[1], set())

    def test_unbounded_read_stream_non_cap_if_and_tar_none_or_negative_are_reported(self):
        self.assert_every_function_hit("unbounded-read", "positive_stream_if_and_tar_args.py")
        self.assert_every_function_hit("unbounded-read", "positive_stream_if_no_cap.py")
        self.assertEqual(self.lines("unbounded-read", "negative.py")[1], set())
        self.assertEqual(self.lines("unbounded-read", "negative_stream_caps.py")[1], set())

    def test_unbounded_read_stream_non_cap_exit_is_reported(self):
        src = (
            "from fastapi import FastAPI, Request\n"
            "app = FastAPI()\n"
            "@app.post('/eof')\n"
            "async def eof(request: Request):\n"
            "    data = bytearray()\n"
            "    async for chunk in request.stream():\n"
            "        if chunk == b'':\n"
            "            break\n"
            "        data += chunk\n"
            "    return len(data)\n"
            "@app.post('/prefix')\n"
            "async def prefix(request: Request):\n"
            "    data = bytearray()\n"
            "    async for chunk in request.stream():\n"
            "        if chunk.startswith(b'--'):\n"
            "            break\n"
            "        data += chunk\n"
            "    return len(data)\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "unbounded-read")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        self.assertEqual(len([h for h in hits if h.rule == "unbounded-read"]), 2)

    def test_unbounded_read_stream_size_check_without_exit_is_reported(self):
        src = (
            "from fastapi import FastAPI, Request\n"
            "app = FastAPI()\n"
            "@app.post('/log-total')\n"
            "async def log_total(request: Request, log):\n"
            "    data, total = bytearray(), 0\n"
            "    async for chunk in request.stream():\n"
            "        total += len(chunk)\n"
            "        if total > 1024:\n"
            "            log.warning('big')\n"
            "        data += chunk\n"
            "    return len(data)\n"
            "@app.post('/log-len')\n"
            "async def log_len(request: Request, log):\n"
            "    data = bytearray()\n"
            "    async for chunk in request.stream():\n"
            "        if len(data) > 1024:\n"
            "            log.warning('big')\n"
            "        data += chunk\n"
            "    return len(data)\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "unbounded-read")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        self.assertEqual(len([h for h in hits if h.rule == "unbounded-read"]), 2)

    def test_unbounded_read_unrelated_comparison_raise_is_reported(self):
        src = (
            "from fastapi import FastAPI, Request\n"
            "app = FastAPI()\n"
            "@app.post('/unrelated-cmp')\n"
            "async def unrelated_cmp(request: Request, hdr: str):\n"
            "    data = bytearray()\n"
            "    async for chunk in request.stream():\n"
            "        if int(hdr) < 0:\n"
            "            raise ValueError('bad')\n"
            "        data += chunk\n"
            "    return len(data)\n"
            "@app.post('/unrelated-len')\n"
            "async def unrelated_len(request: Request, header: str):\n"
            "    data = bytearray()\n"
            "    async for chunk in request.stream():\n"
            "        if len(header) > 10:\n"
            "            raise ValueError('too long')\n"
            "        data += chunk\n"
            "    return len(data)\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "unbounded-read")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        self.assertEqual(len([h for h in hits if h.rule == "unbounded-read"]), 2)

    def test_http_middleware_reports_qualified_subclass_after_bare_import(self):
        src = (
            "import starlette.middleware.base\n"
            "from starlette.middleware.base import BaseHTTPMiddleware\n"
            "class Qualified(starlette.middleware.base.BaseHTTPMiddleware):\n"
            "    pass\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "http-middleware")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        lines = sorted(h.line for h in hits if h.rule == "http-middleware")
        self.assertEqual(lines, [2, 3])

    def _lines(self, rule_id, src):
        rule = next(r for r in check.load_rules()[0] if r.id == rule_id)
        with tempfile.TemporaryDirectory() as d:
            Path(d, "app.py").write_text(src, encoding="utf-8")
            return sorted(h.line for h in check.scan(Path(d), ["app.py"], rules=[rule], exclude=()) if h.rule == rule_id)

    def test_http_middleware_names_only_the_module_that_exists(self):
        src = ("from fastapi.middleware.base import BaseHTTPMiddleware\n"
               "from starlette.middleware.base import BaseHTTPMiddleware\n")
        self.assertEqual(self._lines("http-middleware", src), [2])

    def test_subprocess_timeout_follows_a_popen_kept_on_self(self):
        src = (
            "import asyncio\n"
            "from subprocess import Popen\n"
            "class Child:\n"
            "    def start(self, cmd):\n"
            "        if cmd:\n"
            "            self.proc = Popen(cmd)\n"
            "    def stop(self):\n"
            "        self.proc.wait()\n"
            "        self.proc.communicate()\n"
            "        self.proc.wait(timeout=5)\n"
            "        self.proc.communicate(None, 5)\n"
            "class Other:\n"
            "    async def start(self, cmd):\n"
            "        self.proc = await asyncio.create_subprocess_exec(cmd)\n"
            "    async def stop(self):\n"
            "        await self.proc.wait()\n"
        )
        self.assertEqual(self._lines("subprocess-timeout", src), [8, 9])

    def test_unbounded_read_flags_variable_size_tar_extractfile(self):
        src = (
            "def f(tf, member, size):\n"
            "    a = tf.extractfile(member).read(member.size)\n"
            "    fh = tf.extractfile(member)\n"
            "    b = fh.read(size)\n"
            "    with tf.extractfile(member) as h:\n"
            "        c = h.read(size)\n"
            "        ok = h.read(65536)\n"
            "    return a, b, c, ok\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "unbounded-read")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        lines = sorted(h.line for h in hits if h.rule == "unbounded-read")
        self.assertEqual(lines, [2, 4, 6])

    def test_token_compare_flags_plural_tokens_credential_constant(self):
        src = (
            "import token\n"
            "def check_auth(tok, tokens, Token):\n"
            "    a = tok.type == tokens.ADMIN\n"
            "    b = tok.type == Token.COMMA\n"
            "    c = tok.type == token.OP\n"
            "    return a, b, c\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "token-compare")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        lines = sorted(h.line for h in hits if h.rule == "token-compare")
        self.assertEqual(lines, [3])

    def test_data_path_join_propagates_taint_through_unlisted_helper(self):
        src = (
            "import json\n"
            "from pathlib import Path\n"
            "def load(raw, root, normalize):\n"
            "    data = json.loads(raw)\n"
            "    rel = normalize(data['name'])\n"
            "    return (Path(root) / rel).read_text()\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "data-path-join")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        self.assertEqual(len([h for h in hits if h.rule == "data-path-join"]), 1)

    def test_unbounded_read_flags_break_based_stream_cap(self):
        src = (
            "from fastapi import FastAPI, Request\n"
            "app = FastAPI()\n"
            "@app.post('/break-cap')\n"
            "async def break_cap(request: Request):\n"
            "    data = bytearray()\n"
            "    async for chunk in request.stream():\n"
            "        if len(data) > 1024:\n"
            "            break\n"
            "        data += chunk\n"
            "    return len(data)\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "unbounded-read")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        self.assertEqual(len([h for h in hits if h.rule == "unbounded-read"]), 1)

    def test_token_compare_flags_credential_object_token_attribute_chains(self):
        src = (
            "import token\n"
            "def f(auth, request, self_obj, Token):\n"
            "    a = auth.type == request.token.VALUE\n"
            "    b = auth.kind == self_obj.token.ADMIN\n"
            "    c = auth.type == token.OP\n"
            "    d = auth.type == Token.COMMA\n"
            "    return a, b, c, d\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "token-compare")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        lines = sorted(h.line for h in hits if h.rule == "token-compare")
        self.assertEqual(lines, [3, 4])

    def test_unbounded_read_flags_unannotated_request_parameter(self):
        src = (
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "@app.post('/raw')\n"
            "async def raw(request):\n"
            "    return await request.body()\n"
        )
        rule = next(r for r in check.load_rules()[0] if r.id == "unbounded-read")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "app.py"
            p.write_text(src, encoding="utf-8")
            hits = check.scan(Path(d), ["app.py"], rules=[rule], exclude=())
        self.assertEqual([h.line for h in hits if h.rule == "unbounded-read"], [5])

    def test_subprocess_timeout_skips_kwargs_communicate(self):
        src = (
            "import subprocess\n"
            "def f(cmd, opts):\n"
            "    p = subprocess.Popen(cmd)\n"
            "    p.communicate(**opts)\n"
            "    p.communicate()\n"
        )
        self.assertEqual(self._lines("subprocess-timeout", src), [5])

    def test_subprocess_timeout_skips_awaited_waits(self):
        src = (
            "import subprocess\n"
            "async def f(cmd):\n"
            "    p = subprocess.Popen(cmd)\n"
            "    await p.wait()\n"
            "    await p.communicate()\n"
            "    p.wait()\n"
        )
        self.assertEqual(self._lines("subprocess-timeout", src), [6])


class BaselineCli(unittest.TestCase):
    def test_baseline_refuses_explicit_paths_and_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "src").mkdir()
            baseline = root / check.BASELINE
            original = '{"version": 1, "entries": [{"rule": "r", "path": "other.py", "line": 1}]}\n'
            baseline.write_text(original, encoding="utf-8")
            rc = check.main(["baseline", "--root", str(root), "src/"])
            self.assertEqual(rc, 2)
            self.assertEqual(baseline.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
