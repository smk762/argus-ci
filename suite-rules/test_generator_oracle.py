"""request-path-to-fs against an oracle: generated guard/loop/assignment layouts, each read's right answer computed.

Every generator change has to pass this. A read the oracle says can see an unchecked request value must be reported
(no misses, ever). A read it says is safe but the rule reports is a false positive: those are counted and may not
grow past FP_CEILING. Lower the ceiling when a generator removes false positives; never raise it.

The oracle is a small abstract interpreter over the layouts below. The value starts unchecked (a route parameter);
a rejecting guard leaves only checked values; `name = other` makes it unchecked again; a loop runs zero or more
times, iterated to a fixpoint. A read is a flow when an unchecked value can reach it.
"""
import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check

RULE = HERE / "semgrep" / "request-path-to-fs.yml"

# What the pre-rework generator (5f5ad80) scores today. Misses must stay 0.
FP_CEILING = 330

HEADERS = {"wt": "while True:", "wc": "while c:", "fx": "for x in xs:", "fy": "for y in ys:"}
# Outer/inner header pairs: identical text, same kind, and mixed kinds.
HEADER_PAIRS = (("wt", "wt"), ("wt", "wc"), ("wt", "fx"), ("fx", "fx"), ("fx", "fy"), ("fx", "wt"))
GUARD = ("if name not in ALLOWED:", "    raise ValueError()")


def _layout(g0: bool, g1: str, g2: str, a1: bool, a2: bool, outer: str, inner: str) -> list:
    """A guard before the loops (g0), in the outer loop before or after its first read (g1), in the inner loop before
    or after its read (g2); an assignment in the inner loop (a2) and in the outer loop after it (a1)."""
    def guard():
        return ["guard"]
    out_body = ([guard()] if g1 == "pre" else []) + [["use"]] + ([guard()] if g1 == "mid" else [])
    in_body = ([guard()] if g2 == "pre" else []) + [["use"]] + ([guard()] if g2 == "post" else [])
    in_body += [["assign"]] if a2 else []
    out_body += [["loop", inner, in_body], ["use"]] + ([["assign"]] if a1 else [])
    return ([guard()] if g0 else []) + [["loop", outer, out_body]]


def _run(stmts: list, state: set, flows: set) -> set:
    """The set of possible states (True = checked) after `stmts`; adds every read that can see False to `flows`."""
    for s in stmts:
        if s[0] == "guard":
            state = {True} if state else set()
        elif s[0] == "assign":
            state = {False} if state else set()
        elif s[0] == "use":
            if False in state:
                flows.add(id(s))
        else:
            cur = set(state)
            while True:
                nxt = cur | _run(s[2], cur, flows)
                if nxt == cur:
                    break
                cur = nxt
            state = cur
    return state


def _emit(stmts: list, indent: int, flows: set, lines: list, truth: dict, label: str) -> None:
    for s in stmts:
        pad = " " * indent
        if s[0] == "guard":
            lines.extend(pad + g for g in GUARD)
        elif s[0] == "assign":
            lines.append(pad + "name = other")
        elif s[0] == "use":
            lines.append(pad + "open(name)")
            truth[len(lines)] = (label, id(s) in flows)
        else:
            lines.append(pad + HEADERS[s[1]])
            _emit(s[2], indent + 4, flows, lines, truth, label)


# Hand-written cases: each `open(...)` line ends in `# FLOW` or `# SAFE`, its right answer.
EXTRA = '''
@app.get("/x/error-return")
def error_return(name):
    if name not in ALLOWED:
        return {"error": f"unknown {name}"}
    return open(name)  # SAFE


@app.get("/x/print-then-raise")
def print_then_raise(name):
    if name not in ALLOWED:
        print("rejected", name)
        raise ValueError()
    return open(name)  # SAFE


@app.get("/x/try-except")
def try_except(name):
    try:
        if name not in ALLOWED:
            raise ValueError()
    except ValueError:
        pass
    return open(name)  # FLOW


@app.get("/x/suppress")
def suppressed(name):
    with contextlib.suppress(ValueError):
        if name not in ALLOWED:
            raise ValueError()
    return open(name)  # FLOW


@app.get("/x/re-read")
def re_read():
    if request.args.get("name") not in ALLOWED:
        raise ValueError()
    return open(request.args.get("name"))  # SAFE
'''


def build() -> tuple[str, dict]:
    """The scan file's text and {line: (label, is_flow)} for every read in it."""
    lines = ["import contextlib", "", "from flask import Flask, request", "", "app = Flask(__name__)",
             "ALLOWED = {'a'}", ""]
    truth: dict = {}
    n = 0
    for outer, inner in HEADER_PAIRS:
        for g0, g1, g2, a1, a2 in itertools.product((False, True), ("no", "pre", "mid"), ("no", "pre", "post"),
                                                    (False, True), (False, True)):
            body = _layout(g0, g1, g2, a1, a2, outer, inner)
            flows: set = set()
            _run(body, {False}, flows)
            n += 1
            label = f"f{n} {outer}/{inner} g0={int(g0)} g1={g1} g2={g2} a1={int(a1)} a2={int(a2)}"
            lines += ["", f"@app.get('/{n}')", f"def f{n}(name, other, xs, ys, c):  # {label}"]
            _emit(body, 4, flows, lines, truth, label)
    for i, text in enumerate(EXTRA.splitlines()):
        lines.append(text)
        if text.rstrip().endswith(("# FLOW", "# SAFE")):
            fn = next(t for t in reversed(EXTRA.splitlines()[:i]) if t.startswith("def "))
            truth[len(lines)] = (fn, text.rstrip().endswith("# FLOW"))
    return "\n".join(lines) + "\n", truth


def _semgrep_available() -> bool:
    return bool(os.environ.get("SEMGREP")) or shutil.which("semgrep") is not None


@unittest.skipUnless(_semgrep_available(), "needs semgrep ($SEMGREP or on PATH); CI sets $SEMGREP")
class GeneratorOracle(unittest.TestCase):
    def test_no_missed_flows_and_false_positives_under_the_ceiling(self):
        import json
        text, truth = build()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "layouts.py").write_text(text, encoding="utf-8")
            proc = subprocess.run([*check._cmd("SEMGREP", "semgrep"), "scan", "--json", "--metrics", "off", "--quiet",
                                   "--disable-version-check", "--no-git-ignore", "--config", str(RULE), "layouts.py"],
                                  cwd=d, capture_output=True, text=True, timeout=600, check=False)
        self.assertIn(proc.returncode, (0, 1), proc.stderr[-2000:])
        report = json.loads(proc.stdout)
        self.assertEqual(report["errors"], [], "semgrep errors (a time-out hides misses)")
        hit = {r["start"]["line"] for r in report["results"]}
        missed = sorted(ln for ln, (_, flow) in truth.items() if flow and ln not in hit)
        fps = sorted(ln for ln, (_, flow) in truth.items() if not flow and ln in hit)
        stray = sorted(hit - truth.keys())
        print(f"\ngenerator oracle: {len(truth)} reads, {sum(f for _, f in truth.values())} flows, "
              f"{len(missed)} missed, {len(fps)} false positives (ceiling {FP_CEILING})", file=sys.stderr)
        self.assertEqual(stray, [], "hits on lines that are not reads")
        self.assertEqual(missed, [], "missed flows:\n" + "\n".join(f"  line {ln}: {truth[ln][0]}" for ln in missed))
        self.assertLessEqual(len(fps), FP_CEILING,
                             "false positives grew:\n" + "\n".join(f"  line {ln}: {truth[ln][0]}" for ln in fps))


class Oracle(unittest.TestCase):
    """The interpreter itself, on layouts whose answer is plain."""

    def flows(self, body: list) -> list[bool]:
        flows: set = set()
        _run(body, {False}, flows)
        reads = []

        def walk(stmts):
            for s in stmts:
                if s[0] == "use":
                    reads.append(id(s) in flows)
                elif s[0] == "loop":
                    walk(s[2])
        walk(body)
        return reads

    def test_a_guard_checks_until_reassigned(self):
        self.assertEqual(self.flows([["use"], ["guard"], ["use"], ["assign"], ["use"]]), [True, False, True])

    def test_a_loop_carries_the_last_pass_value_to_the_next(self):
        self.assertEqual(self.flows([["guard"], ["loop", "fx", [["use"], ["assign"]]]]), [True])
        self.assertEqual(self.flows([["loop", "fx", [["guard"], ["use"], ["assign"]]]]), [False])

    def test_a_guard_in_an_outer_loop_does_not_check_an_inner_pass(self):
        body = [["loop", "wt", [["guard"], ["loop", "wt", [["use"], ["assign"]]]]]]
        self.assertEqual(self.flows(body), [True])


if __name__ == "__main__":
    unittest.main()
