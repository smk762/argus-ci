"""Unit tests for the workflow checks (stdlib unittest)."""
import io
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_workflows  # noqa: E402
from check_workflows import _call, compare, hygiene, main, pin_errors, templated_runs, unpinned  # noqa: E402

import yaml  # noqa: E402

OLD = {"inputs": {"a": {"type": "string", "default": "x"}, "b": {"type": "boolean", "default": False}},
       "secrets": {"s": {"required": False}}}


def errs(new):
    return compare("w.yml", OLD, new)[0]


class Compat(unittest.TestCase):
    def test_unchanged_and_additive_pass(self):
        self.assertEqual(errs(OLD), [])
        added = {**OLD, "inputs": {**OLD["inputs"], "c": {"type": "string", "default": ""}}}
        self.assertEqual(errs(added), [])

    def test_removed_input_or_secret_fails(self):
        self.assertTrue(errs({"inputs": {"a": OLD["inputs"]["a"]}, "secrets": OLD["secrets"]}))
        self.assertTrue(errs({"inputs": OLD["inputs"]}))

    def test_removed_output_fails(self):
        out = {"violations": {"value": "${{ jobs.j.outputs.v }}"}}
        self.assertEqual(compare("w.yml", {**OLD, "outputs": out}, {**OLD, "outputs": out})[0], [])
        self.assertTrue(compare("w.yml", {**OLD, "outputs": out}, OLD)[0])

    def test_type_change_fails(self):
        self.assertTrue(errs({**OLD, "inputs": {**OLD["inputs"], "b": {"type": "string", "default": ""}}}))

    def test_becoming_required_fails(self):
        self.assertTrue(errs({**OLD, "secrets": {"s": {"required": True}}}))
        self.assertTrue(errs({**OLD, "inputs": {**OLD["inputs"], "n": {"type": "string", "required": True}}}))

    def test_default_change_only_warns(self):
        new = {**OLD, "inputs": {**OLD["inputs"], "a": {"type": "string", "default": "y"}}}
        e, w = compare("w.yml", OLD, new)
        self.assertEqual(e, [])
        self.assertEqual(len(w), 1)

    def test_bare_on_key_is_read(self):
        self.assertEqual(_call(yaml.safe_load("on:\n  workflow_call:\n    inputs: {}\n")), {"inputs": {}})
        self.assertIsNone(_call(yaml.safe_load("on: [push]\n")))

    def test_shorthand_triggers_are_reusable(self):
        self.assertEqual(_call(yaml.safe_load("on: workflow_call\n")), {})
        self.assertEqual(_call(yaml.safe_load("on: [workflow_call, push]\n")), {})
        self.assertIsNone(_call(yaml.safe_load("on: push\n")))


class Hygiene(unittest.TestCase):
    def test_permissions_required_and_pull_request_target_refused(self):
        self.assertEqual(hygiene("w", yaml.safe_load("on: [push]\npermissions:\n  contents: read\n")), [])
        self.assertEqual(len(hygiene("w", yaml.safe_load("on: [push]\n"))), 1)
        self.assertEqual(len(hygiene("w", yaml.safe_load("on:\n  pull_request_target:\npermissions: {}\n"))), 1)

    def test_a_top_level_write_grant_is_refused(self):
        for grant, named in (("write-all", "`write-all`"), ("{contents: write}", "`contents: write`"),
                             ("{contents: read, id-token: write}", "`id-token: write`")):
            with self.subTest(grant):
                errors = hygiene("w", yaml.safe_load(f"on: [push]\npermissions: {grant}\n"))
                self.assertEqual(len(errors), 1, errors)
                self.assertIn(named, errors[0])
        for fine in ("{}", "read-all", "{contents: read, issues: none}"):
            with self.subTest(fine):
                self.assertEqual(hygiene("w", yaml.safe_load(f"on: [push]\npermissions: {fine}\n")), [])
        job = "on: [push]\npermissions: {contents: read}\njobs:\n  a:\n    permissions: {contents: write}\n"
        self.assertEqual(hygiene("w", yaml.safe_load(job)), [])

    def test_third_party_actions_must_be_sha_pinned(self):
        sha = "3d3c42e5aac5ba805825da76410c181273ba90b1"
        digest = "sha256:" + "a" * 64
        wf = yaml.safe_load(
            "jobs:\n"
            "  a:\n    steps:\n"
            f"      - uses: actions/checkout@{sha} # v7.0.1\n"
            "      - uses: actions/setup-node@v7\n"
            "      - uses: actions/checkout@11d5960\n"  # a short SHA is still movable
            "      - uses: ./.github/actions/local\n"
            "      - uses: docker://alpine:3\n"
            f"      - uses: docker://alpine:3@{digest}\n"
            "      - run: echo\n"
            "  b:\n    uses: other/repo/.github/workflows/x.yml@main\n"
            "  c:\n    uses: smk762/argus-ci/.github/workflows/suite-check.yml@v1\n"
            "  d:\n    uses: smk762/argus-ci/.github/workflows/suite-check.yml@main\n"
            "  e:\n    uses: smk762/argus-ci/.github/workflows/suite-check.yml@feature-branch\n"
        )
        found = unpinned("w", wf)
        self.assertEqual(len(found), 6)
        text = " ".join(found)
        self.assertIn("actions/setup-node@v7", text)
        self.assertIn("actions/checkout@11d5960", text)
        self.assertIn("docker://alpine:3", text)
        self.assertNotIn(digest, text)
        self.assertIn("other/repo", text)
        self.assertIn("suite-check.yml@main", text)
        self.assertIn("suite-check.yml@feature-branch", text)
        self.assertNotIn("@v1", text)
        self.assertNotIn("./.github", text)
        composite = yaml.safe_load("runs:\n  using: composite\n  steps:\n    - uses: actions/cache/save@v4\n")
        self.assertEqual(len(unpinned("action.yml", composite)), 1)

    def test_pkg_template_33_before_fails_and_after_passes(self):
        # argus-pkg-template#33 pinned render.yml's actions/checkout@v7 and astral-sh/setup-uv@v7.
        fixtures = Path(__file__).resolve().parent / "fixtures" / "unpinned"
        before = fixtures / "argus-pkg-template-33-before.yml"
        after = fixtures / "argus-pkg-template-33-after.yml"
        missed = pin_errors(before)
        self.assertEqual(len(missed), 6)
        self.assertTrue(all("@v7" in line for line in missed))
        self.assertEqual(pin_errors(after), [])
        self.assertEqual(main(["--pins", str(before)]), 1)
        self.assertEqual(main(["--pins", str(after)]), 0)


class ScriptRefs(unittest.TestCase):
    """A checkout of argus-ci's scripts is at the called commit, and falls back to nothing (ADR-0015)."""

    def found(self, ref: str) -> list[str]:
        step = {"uses": "actions/checkout@" + "a" * 40, "with": {"repository": "smk762/argus-ci", "ref": ref}}
        return check_workflows.loose_script_refs("w.yml", {"jobs": {"j": {"steps": [step]}}})

    def test_only_the_failing_fallback_passes(self):
        good = "job.workflow_sha || 'job.workflow_sha-is-empty' }}"
        self.assertEqual(self.found("${{ " + good), [])
        self.assertEqual(self.found("${{ inputs.rules-ref || " + good), [])
        for ref in ("${{ job.workflow_sha || 'v1' }}", "${{ job.workflow_sha }}", "v1", "", "dev"):
            self.assertEqual(len(self.found(ref)), 1, ref)

    def test_this_repos_workflows_pass(self):
        root = Path(__file__).resolve().parent.parent / ".github/workflows"
        docs = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in root.glob("*.yml")]
        self.assertEqual([m for d in docs for m in check_workflows.loose_script_refs("w", d)], [])


if __name__ == "__main__":
    unittest.main()


class PythonCi(unittest.TestCase):
    """python-ci.yml's own promises to its callers."""

    def test_post_test_runs_with_the_test_venv_active(self):
        # The input says it runs "in the test env": a bare `pytest` or `python -m pkg` there must see the
        # editable install in .venv, not the runner's system Python.
        wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github/workflows/python-ci.yml").read_text())
        step = next(s for s in wf["jobs"]["test"]["steps"] if s.get("name") == "Post-test checks")
        lines = [ln.strip() for ln in step["run"].splitlines() if ln.strip()]
        self.assertEqual(lines[0], "source .venv/bin/activate")
        self.assertEqual(lines[-1], 'eval "$POST_TEST"')
        # The input reaches the script through env, so the step script itself is never templated.
        self.assertEqual(step["env"]["POST_TEST"], "${{ inputs.post-test }}")
        self.assertNotIn("${{", step["run"])

    def _pytest_calls(self, workers, cov="0"):
        """The pytest command lines the test step runs, with `uv` replaced by a recorder."""
        wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github/workflows/python-ci.yml").read_text())
        step = next(s for s in wf["jobs"]["test"]["steps"] if s.get("name") == "pytest")
        self.assertEqual(step["env"]["TEST_WORKERS"], "${{ inputs.test-workers }}")
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp, "uv")
            fake.write_text('#!/bin/sh\necho "$@" >> "$UV_LOG"\n', encoding="utf-8")
            fake.chmod(0o755)
            log = Path(tmp, "log")
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "UV_LOG": str(log),
                   "TEST_WORKERS": workers, "COV_FAIL_UNDER": cov}
            subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp, env=env, check=True)
            return [ln for ln in log.read_text(encoding="utf-8").splitlines() if " pytest " in f"{ln} "]

    def test_test_workers_reaches_pytest_with_and_without_coverage(self):
        self.assertEqual(self._pytest_calls("0"), ["run --no-sync pytest --tb=short -q"])
        self.assertEqual(self._pytest_calls("4"), ["run --no-sync pytest --tb=short -q -n 4"])
        self.assertIn("-q -n 4 --cov", self._pytest_calls("4", cov="70")[0])


class DocsCheck(unittest.TestCase):
    def test_allow_pattern_applies_per_finding_and_never_skips_denylist(self):
        wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github/workflows/docs-check.yml").read_text())
        step = next(s for s in wf["jobs"]["hygiene"]["steps"] if s.get("name") == "Scan published docs")
        run_src = step["run"]
        script = textwrap.dedent(run_src.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0])
        with tempfile.TemporaryDirectory() as tmp:
            lst = Path(tmp, "docs.lst")
            lst.write_bytes(b"README.md\0")
            Path(tmp, "README.md").write_text("example secretword 192.168.1.5\n", encoding="utf-8")
            env = {**os.environ, "ALLOW": "example", "DENYLIST": "secretword"}
            res = subprocess.run([sys.executable, "-c", script, str(lst)], cwd=tmp, env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 1)
            self.assertIn("private term: (denylisted)", res.stdout)
            self.assertIn("private or link-local IP: 192.168.1.5", res.stdout)

            Path(tmp, "README.md").write_text("doc 192.168.1.5\n", encoding="utf-8")
            env_ok = {**os.environ, "ALLOW": r"192\.168\.1\.5", "DENYLIST": "secretword"}
            res_ok = subprocess.run([sys.executable, "-c", script, str(lst)], cwd=tmp, env=env_ok, capture_output=True, text=True)
            self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)

            Path(tmp, "README.md").write_text("doc secretword\n", encoding="utf-8")
            env_deny = {**os.environ, "ALLOW": "secretword", "DENYLIST": "secretword"}
            res_deny = subprocess.run([sys.executable, "-c", script, str(lst)], cwd=tmp, env=env_deny, capture_output=True, text=True)
            self.assertEqual(res_deny.returncode, 1)
            self.assertIn("private term: (denylisted)", res_deny.stdout)

    def test_an_unset_denylist_is_said_out_loud(self):
        # A fork's pull request gets no secret: the denylist can't run there, and the run has to show that.
        wf = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github/workflows/docs-check.yml").read_text())
        step = next(s for s in wf["jobs"]["hygiene"]["steps"] if s.get("name") == "Scan published docs")
        script = textwrap.dedent(step["run"].split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0])
        with tempfile.TemporaryDirectory() as tmp:
            lst = Path(tmp, "docs.lst")
            lst.write_bytes(b"README.md\0")
            Path(tmp, "README.md").write_text("clean\n", encoding="utf-8")
            for denylist, warned in (("", True), (" \n", True), ("secretword", False)):
                with self.subTest(denylist=denylist):
                    r = subprocess.run([sys.executable, "-c", script, str(lst)], cwd=tmp, capture_output=True, text=True,
                                       env={**os.environ, "ALLOW": "", "DENYLIST": denylist})
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertEqual("::warning::docs-check: denylist secret is unset" in r.stdout, warned, r.stdout)


class ScriptInjection(unittest.TestCase):
    """No `${{ }}` in a run script: the value would be spliced into the script as code."""

    ROOT = Path(__file__).resolve().parent.parent

    def test_templated_run_is_flagged_and_env_passes(self):
        bad = yaml.safe_load('jobs:\n  j:\n    steps:\n      - run: pip install ".[${{ inputs.extras }}]"\n')
        self.assertEqual(len(templated_runs("w", bad)), 1)
        good = yaml.safe_load('jobs:\n  j:\n    steps:\n      - env:\n          X: ${{ inputs.extras }}\n'
                              '        run: pip install ".[$X]"\n')
        self.assertEqual(templated_runs("w", good), [])
        composite = yaml.safe_load('runs:\n  using: composite\n  steps:\n      - run: echo ${{ github.head_ref }}\n'
                                   '        shell: bash\n')
        self.assertEqual(len(templated_runs("action.yml", composite)), 1)

    def test_no_workflow_or_action_here_templates_a_run_script(self):
        files = [*(self.ROOT / ".github/workflows").glob("*.y*ml"), *(self.ROOT / ".github/actions").glob("**/action.y*ml")]
        found = [e for p in files for e in templated_runs(p.name, yaml.safe_load(p.read_text(encoding="utf-8")))]
        self.assertEqual(found, [])


class JobsShape(unittest.TestCase):
    def test_jobs_that_are_not_a_mapping_are_reported_not_crashed_on(self):
        doc = {"jobs": ["a"]}
        try:
            found = templated_runs("w", doc), unpinned("w", doc)
        except AttributeError as exc:
            self.fail(f"crashed: {exc}")
        self.assertEqual(found, ([], ["w: `jobs` is not a mapping"]))


class Ownership(unittest.TestCase):
    """Domains other repos own stay out of this one (CLAUDE.md, "Must never happen")."""

    ROOT = Path(__file__).resolve().parent.parent

    def files(self):
        # Everything under .github: `*.yaml` workflows, composite actions and the scripts beside them too.
        github = self.ROOT / ".github"
        out = [*github.rglob("*.yml"), *github.rglob("*.yaml"), *github.rglob("*.py"),
               *(self.ROOT / "scripts").glob("*.py"), *(self.ROOT / "adr").glob("*.py"), *self.ROOT.glob("*/check.py")]
        return [p for p in dict.fromkeys(out) if not p.name.startswith("test_")]

    def test_the_scan_covers_yaml_workflows_and_composite_actions(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wanted = [".github/workflows/a.yml", ".github/workflows/b.yaml", ".github/actions/x/action.yml",
                      ".github/actions/x/action.yaml", ".github/actions/x/run.py", "scripts/s.py"]
            for rel in [*wanted, ".github/actions/x/test_run.py"]:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("env: DARKROOM_URL\n", encoding="utf-8")
            scan = Ownership("files")
            scan.ROOT = root
            self.assertEqual(sorted(p.relative_to(root).as_posix() for p in scan.files()), sorted(wanted))
        here = {p.relative_to(self.ROOT).as_posix() for p in self.files()}
        self.assertIn(".github/actions/indexnow/action.yml", here)

    def test_no_rag_or_qdrant_logic(self):
        # agent-composer owns rag_and_chat; a job that needs it calls agent-composer's API.
        import re
        rx = re.compile(r"qdrant|\bRAG_[A-Z]", re.IGNORECASE)
        self.assertEqual([str(p.relative_to(self.ROOT)) for p in self.files() if rx.search(p.read_text())], [])

    def test_no_suite_service_url_is_read_here(self):
        # A reusable workflow passes a caller's service URL through; it never names one itself. The peer
        # names are the ones peer-url-fallback lists.
        import re
        rule = (self.ROOT / "suite-rules/semgrep/peer-url-fallback.yml").read_text()
        peers = re.search(r"\(\[A-Z\]\[A-Z0-9\]\*_\)\*\(([A-Z0-9|]+)\)_URL\$", rule).group(1)
        self.assertIn("DARKROOM", peers.split("|"))
        rx = re.compile(rf"\b([A-Z][A-Z0-9]*_)*({peers})_URL\b")
        self.assertEqual([str(p.relative_to(self.ROOT)) for p in self.files() if rx.search(p.read_text())], [])

    def test_at_passes_timeout(self):
        import subprocess
        from unittest import mock

        fake = subprocess.CompletedProcess([], 0, "on: push\n", "")
        with mock.patch.object(check_workflows.subprocess, "run", return_value=fake) as run_mock:
            check_workflows._at("v1", Path(".github/workflows/ci.yml"))
        timeout = run_mock.call_args.kwargs.get("timeout")
        self.assertIsInstance(timeout, (int, float))
        self.assertGreater(timeout, 0)

    def test_readme_suite_rules_ref_default_matches_workflow(self):
        import re
        import yaml

        wf = yaml.safe_load((self.ROOT / ".github/workflows/suite-rules.yml").read_text(encoding="utf-8"))
        on_block = wf.get("on") or wf[True]
        self.assertEqual(on_block["workflow_call"]["inputs"]["rules-ref"]["default"], "")
        readme = (self.ROOT / "README.md").read_text(encoding="utf-8")
        m = re.search(r"^\|\s*`rules-ref`\s*\|\s*([^|]+)\|", readme, re.MULTILINE)
        self.assertIsNotNone(m)
        self.assertIn("job.workflow_sha", m.group(1))

    def test_malformed_yaml_is_a_reported_error_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "broken.yml"
            path.write_text(":\n  - [\n", encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                rc = main(["--pins", str(path)])
        self.assertEqual(rc, 2)
        self.assertIn("broken.yml", out.getvalue())
        self.assertIn("YAML parse error", out.getvalue())
