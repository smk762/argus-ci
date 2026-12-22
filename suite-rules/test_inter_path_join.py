"""Unit tests and #791 oracle for suite-rules/inter_path_join.py (stdlib unittest).

Oracle (ai-code-auditor#791):
- Must-flag: the 12 inter-function/data join sites from ai-code-auditor pre-#780 plus representative
  open cross-function path-traversal shapes (worker task.id, batch custom_id, rag repo, seed param).
- Must-not-flag: the corresponding #780 fixed sites using argus_cortex.fs (safe_join, safe_name,
  is_within, tree_file), plus safe basename extraction, regex/allow-list guards, constant iterables,
  and reasoned nosemgrep waivers.
"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inter_path_join as ipj  # noqa: E402


MUST_FLAG_ORACLE: dict[str, str] = {
    "agent_pack_load_pack_pre780": """
from pathlib import Path
def load_pack(output_dir: Path, pack_id: str, entries: list[dict]):
    rel = next((e.get("path") for e in entries if e.get("id") == pack_id), None)
    if not rel:
        return None
    path = Path(output_dir) / rel
    return path.read_text(encoding="utf-8")
""",
    "callers_enclosing_symbol_pre780": """
from pathlib import Path
def _rel(root: Path, file_path: str) -> str:
    p = Path(file_path)
    if not p.is_absolute():
        return file_path
    return str(p.relative_to(root))
def enclosing_symbol(root: Path, file_path: str) -> str:
    rel = _rel(root, file_path)
    path = root / rel
    return path.read_text(encoding="utf-8")
""",
    "class_gold_labels_path_pre780": """
from pathlib import Path
def labels_path(directory: Path, name: str) -> Path:
    return directory / f"finding_classes_{name}.jsonl"
""",
    "extraction_progress_pre780": """
from pathlib import Path
def _defines(path: Path, symbol: str) -> bool:
    return symbol in path.read_text(encoding="utf-8")
def progress(root: Path, units: list[dict]) -> list[bool]:
    return [_defines(Path(root) / str(u["path"]), str(u.get("symbol"))) for u in units]
""",
    "finding_class_council_pack_context_pre780": """
from pathlib import Path
def pack_context(pack_id: str, packs_dir: Path) -> str:
    p = packs_dir / f"{pack_id}.yaml"
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8")
""",
    "fix_loop_write_trace_pre780": """
from pathlib import Path
def atomic_write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
def _write_trace(output_dir: Path, session: str, body: str) -> None:
    path = Path(output_dir) / "pack_loop" / f"{session}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, body)
""",
    "fixer_eval_judge_pre780": """
from pathlib import Path
def judge(tree: Path, after: dict[str, bytes]) -> None:
    changed = sorted(after.keys())
    applied = [c for c in changed if not c.startswith("test_")]
    for c in applied:
        target = tree / c
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(after[c])
""",
    "guard_seeded_plantable_pre780": """
from pathlib import Path
def _plantable(tree: Path, rel: str) -> bool:
    f = tree / rel
    if f.is_symlink() or not f.is_file():
        return False
    return bool(f.read_text(encoding="utf-8"))
""",
    "pack_loop_make_worktree_pre780": """
from pathlib import Path
def make_worktree(checkout: Path, pack_id: str) -> tuple[Path, str]:
    slug = pack_id.removeprefix("pack-")[:60]
    branch = f"fix/{slug}"
    path = checkout.parent / f"{checkout.name}-pl-{slug}"
    return path, branch
""",
    "validate_node_projects_pre780": """
from pathlib import Path
def validate_node_projects(tree: Path, changed: list[str]) -> list[str]:
    loose = []
    for f in changed:
        if f.endswith(".js") and (tree / f).is_file():
            loose.append(f)
    return loose
""",
    "validator_loose_test_deps_and_tree_pre780": """
from pathlib import Path
def loose_test_deps(root: Path, tests: list[str]) -> list[str]:
    files = [Path(t) for t in tests]
    out = []
    while files:
        rel = files.pop()
        out.append((root / rel).read_text(encoding="utf-8"))
    return out
def validate_patch_tree(tree: Path, changed: list[str]) -> list[str]:
    return sorted({f for f in changed if f.endswith(".py") and (tree / f).is_file()})
""",
    "workaround_files_pre780": """
from pathlib import Path
def _files(root: Path, rel_paths: list[str]) -> list[Path]:
    return [root / p for p in rel_paths if p.endswith(".py")]
""",
    "workers_task_id": """
from pathlib import Path
def write_handoff(out_dir: Path, task) -> None:
    path = out_dir / f"{task.id}.md"
    path.write_text("hi", encoding="utf-8")
""",
    "batch_custom_id": """
from pathlib import Path
def _result_path(out_dir: Path, custom_id: str) -> Path:
    return out_dir / f"{custom_id}.json"
""",
    "rag_repo_param": """
from pathlib import Path
def read_index(wiki_dir: Path, repo: str) -> str:
    return (wiki_dir / repo / "INDEX.json").read_text(encoding="utf-8")
""",
    "seeded_param_segment_791": """
from pathlib import Path
def _seeded_path_param_join(packs_dir: Path, pack_id: str) -> str:
    return (packs_dir / f"{pack_id}.yaml").read_text(encoding="utf-8")
""",
}

MUST_NOT_FLAG_ORACLE: dict[str, str] = {
    "agent_pack_load_pack_post780": """
from pathlib import Path
from argus_cortex.fs import PathRefused, safe_join
def load_pack(output_dir: Path, pack_id: str, entries: list[dict]):
    rel = next((e.get("path") for e in entries if e.get("id") == pack_id), None)
    if not isinstance(rel, str) or not rel:
        return None
    try:
        path = safe_join(output_dir, rel)
    except PathRefused:
        return None
    return path.read_text(encoding="utf-8")
""",
    "callers_enclosing_symbol_post780": """
from pathlib import Path
from argus_cortex.fs import PathRefused, safe_join
def enclosing_symbol(root: Path, file_path: str) -> str:
    try:
        path = safe_join(root, file_path, allow_absolute=True)
    except PathRefused:
        return ""
    return path.read_text(encoding="utf-8")
""",
    "class_gold_labels_path_post780": """
from pathlib import Path
from argus_cortex.fs import safe_name
def labels_path(directory: Path, name: str) -> Path:
    return directory / f"finding_classes_{safe_name(name)}.jsonl"
""",
    "extraction_progress_post780": """
from pathlib import Path
from argus_cortex.fs import PathRefused, safe_join
def _defines(path: Path, symbol: str) -> bool:
    return symbol in path.read_text(encoding="utf-8")
def progress(root: Path, units: list[dict]) -> list[bool]:
    out = []
    for u in units:
        try:
            path = safe_join(root, str(u["path"]))
        except PathRefused:
            continue
        out.append(_defines(path, str(u.get("symbol"))))
    return out
""",
    "finding_class_council_pack_context_post780": """
from pathlib import Path
from argus_cortex.fs import PathRefused, safe_name
def pack_context(pack_id: str, packs_dir: Path) -> str:
    try:
        p = packs_dir / f"{safe_name(pack_id)}.yaml"
    except PathRefused:
        return ""
    return p.read_text(encoding="utf-8") if p.exists() else ""
""",
    "fix_loop_write_trace_post780": """
from pathlib import Path
from argus_cortex.fs import safe_name
def _write_trace(output_dir: Path, session: str, body: str) -> None:
    path = Path(output_dir) / "pack_loop" / f"{safe_name(session)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
""",
    "fixer_eval_judge_post780": """
from pathlib import Path
from argus_cortex.fs import safe_join
def judge(tree: Path, after: dict[str, bytes]) -> None:
    for c in sorted(after.keys()):
        target = safe_join(tree, c)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(after[c])
""",
    "guard_seeded_plantable_post780": """
from pathlib import Path
from argus_cortex.fs import PathRefused, safe_join
def _plantable(tree: Path, rel: str) -> bool:
    if (tree / rel).is_symlink():
        return False
    try:
        f = safe_join(tree, rel)
    except PathRefused:
        return False
    return f.is_file() and bool(f.read_text(encoding="utf-8"))
""",
    "pack_loop_make_worktree_post780": """
from pathlib import Path
from argus_cortex.fs import safe_name
def make_worktree(checkout: Path, pack_id: str) -> tuple[Path, str]:
    slug = safe_name(pack_id.removeprefix("pack-")[:60])
    branch = f"fix/{slug}"
    path = checkout.parent / f"{checkout.name}-pl-{slug}"
    return path, branch
""",
    "validate_node_projects_post780": """
from pathlib import Path
def tree_file(tree: Path, rel: str) -> Path | None:
    return None
def validate_node_projects(tree: Path, changed: list[str]) -> list[str]:
    return [f for f in changed if f.endswith(".js") and tree_file(tree, f)]
""",
    "validator_loose_test_deps_and_tree_post780": """
from pathlib import Path
def tree_file(tree: Path, rel: str | Path) -> Path | None:
    return None
def loose_test_deps(root: Path, tests: list[str]) -> list[str]:
    out = []
    for t in tests:
        p = tree_file(root, t)
        if p:
            out.append(p.read_text(encoding="utf-8"))
    return out
def validate_patch_tree(tree: Path, changed: list[str]) -> list[str]:
    return sorted({f for f in changed if f.endswith(".py") and tree_file(tree, f)})
""",
    "workaround_files_post780": """
from pathlib import Path
def tree_file(tree: Path, rel: str) -> Path | None:
    return None
def _files(root: Path, rel_paths: list[str]) -> list[Path]:
    return [root / p for p in rel_paths if p.endswith(".py") and tree_file(root, p)]
""",
}


class OracleTest(unittest.TestCase):
    def test_must_flag_oracle_cases(self) -> None:
        for name, src in MUST_FLAG_ORACLE.items():
            with self.subTest(case=name):
                hits = ipj.analyze_source(src, f"{name}.py")
                self.assertTrue(hits, f"expected hit for {name}")

    def test_must_not_flag_oracle_cases(self) -> None:
        for name, src in MUST_NOT_FLAG_ORACLE.items():
            with self.subTest(case=name):
                hits = ipj.analyze_source(src, f"{name}.py")
                self.assertEqual(hits, [], f"unexpected hit for {name}: {hits}")

    def test_scan_skips_tests_scripts_and_outside_root(self) -> None:
        bad = "from pathlib import Path\ndef f(root: Path, name: str):\n    return (root / name).read_text()\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            outside = Path(tmp) / "outside.py"
            outside.write_text(bad, encoding="utf-8")
            for rel in ("pkg/app.py", "scripts/tool.py", "tests/test_app.py"):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(bad, encoding="utf-8")
            (root / "pkg" / "link.py").symlink_to(outside)
            hits = ipj.scan(root, [], ("tests",), "inter-path-join")
            self.assertEqual([h[0] for h in hits], ["pkg/app.py"])
            # Explicit diff-audit paths still respect scripts/tests/exclude and never escape root
            named = ipj.scan(root, ["scripts/tool.py", "tests/test_app.py", "../outside.py", "pkg/link.py"],
                             ("tests",), "inter-path-join")
            self.assertEqual(named, [])

    def test_waiver_requires_explicit_rule_id(self) -> None:
        silenced = (
            "from pathlib import Path\n"
            "def f(root: Path, name: str) -> str:\n"
            "    p = root / name  # nosemgrep: inter-path-join operator-owned\n"
            "    return p.read_text()\n"
        )
        self.assertEqual(ipj.analyze_source(silenced), [])
        for bare in ("# noqa", "# nosemgrep", "# nosem", "# noqa: S101"):
            src = f"from pathlib import Path\ndef f(root: Path, name: str) -> str:\n    p = root / name  {bare}\n    return p.read_text()\n"
            self.assertTrue(ipj.analyze_source(src), f"bare comment {bare!r} must not silence rule")

    def test_review_bypass_and_precision_regressions(self) -> None:
        # Compound sanitizer does not hide second untrusted segment
        self.assertTrue(ipj.analyze_source(
            "from pathlib import Path\ndef f(root: Path, a: str, name: str):\n"
            "    p = root / safe_name(a) / name\n    return p.read_text()\n"
        ))
        self.assertTrue(ipj.analyze_source(
            'from pathlib import Path\ndef f(root: Path, a: str, name: str):\n'
            '    return (root / f"{safe_name(a)}_{name}.json").read_text()\n'
        ))
        # Guard AFTER sink does not clear the sink; partial `".." in name` alone does not clear `/etc/passwd`
        self.assertTrue(ipj.analyze_source(
            "from pathlib import Path\ndef f(root: Path, name: str):\n"
            "    text = (root / name).read_text()\n    if '/' in name or '..' in name:\n        raise ValueError()\n    return text\n"
        ))
        self.assertTrue(ipj.analyze_source(
            "from pathlib import Path\ndef f(root: Path, name: str):\n"
            "    if '..' in name:\n        raise ValueError()\n    return (root / name).read_text()\n"
        ))
        # Reassignment un-sanitizes; .resolve() alone is not a sanitizer; multi-step join is tracked
        self.assertTrue(ipj.analyze_source(
            "from pathlib import Path\ndef f(root: Path, name: str, rel: str):\n"
            "    x = safe_name(name)\n    x = rel\n    return (root / x).read_text()\n"
        ))
        self.assertTrue(ipj.analyze_source(
            "from pathlib import Path\ndef f(root: Path, rel: str):\n"
            "    return (root / rel).resolve().read_text()\n"
        ))
        self.assertTrue(ipj.analyze_source(
            "from pathlib import Path\ndef f(root: Path, repo: str):\n"
            "    repo_dir = root / repo\n    return (repo_dir / 'INDEX.json').read_text()\n"
        ))
        # Path(x).name alone is not safe (Path('..').name == '..')
        self.assertTrue(ipj.analyze_source(
            "from pathlib import Path\ndef f(dest: Path, filename: str) -> bool:\n"
            "    name = Path(filename).name\n    return (dest / name).exists()\n"
        ))
        # Helper defined BEFORE caller (without 'path' in name) is caught via builders_used_in_sink
        self.assertTrue(ipj.analyze_source(
            "from pathlib import Path\n"
            "def _locate(root: Path, slug: str) -> Path:\n    return root / f'{slug}.md'\n"
            "def read_it(root: Path, slug: str) -> str:\n    return _locate(root, slug).read_text()\n"
        ))
        # Precision: numeric division, str().replace(), list.remove(), and NUL bytes must not false-positive or crash
        self.assertEqual(ipj.analyze_source("def file_ratio(total: int, file_count: int) -> float:\n    return total / file_count\n"), [])
        self.assertEqual(ipj.analyze_source("from pathlib import Path\ndef fmt(root: Path, name: str) -> str:\n    return str(root / name).replace('\\\\', '/')\n"), [])
        self.assertEqual(ipj.analyze_source("from pathlib import Path\ndef drop(items: list, root: Path, name: str) -> None:\n    items.remove(root / name)\n"), [])
        self.assertEqual(ipj.analyze_source("x = 1\x00"), [])

    def test_a_check_on_a_resolved_path_counts(self):
        def hits(check: str, joined: str = "(root / rel).resolve()") -> list[ipj.Finding]:
            return ipj.analyze_source(f"def f(root, rel, strict):\n    p = {joined}\n{check}    return p.read_text()\n")

        refuse = ":\n        raise ValueError\n"
        accepted = (
            "    if not p.is_relative_to(root)" + refuse,
            "    if root not in p.parents" + refuse,
            "    if root not in p.parents and p != root" + refuse,
            "    p.relative_to(root)\n",
            "    try:\n        p.relative_to(root)\n    except ValueError:\n        return None\n",
        )
        for check in accepted:
            with self.subTest(check=check):
                self.assertEqual(hits(check), [])
                self.assertTrue(hits(check, joined="root / rel"))  # lexical: `..` passes it
        for check in (
            "",
            "    if root not in p.parents and strict" + refuse,
            "    if root in p.parents" + refuse,
            "    try:\n        p.relative_to(root)\n    except ValueError:\n        pass\n",
            "    if strict:\n        p.relative_to(root)\n",
            "    p.relative_to(root, walk_up=True)\n",
            "    p = root / rel\n    if not p.is_relative_to(root)" + refuse,  # no longer the resolved path
        ):
            with self.subTest(check=check):
                self.assertTrue(hits(check))

    def test_a_temp_name_made_from_the_paths_own_name_is_not_a_join(self):
        src = "def f(root, path, name):\n    tmp = {}\n    tmp.write_text('x')\n"
        for own in ("path.with_name(path.name + '.tmp')", "path.with_name(f'.{path.stem}.part{path.suffix}')"):
            with self.subTest(own):
                self.assertEqual(ipj.analyze_source(src.format(own)), [])
        for other in ("path.with_name(name)", "path.with_name(path.name + name)", "root / path.name"):
            with self.subTest(other):
                self.assertTrue(ipj.analyze_source(src.format(other)))

    def test_os_functions_named_like_path_methods_are_sinks(self):
        for call in ("os.unlink(root / name)", "os.replace(tmp, root / name)", "os.path.exists(root / name)",
                     "os.mkdir(root / name)", "_drop(root / name)"):
            with self.subTest(call):
                src = f"import os\ndef _drop(p):\n    os.unlink(p)\ndef f(root, tmp, name):\n    {call}\n"
                self.assertEqual([h.line for h in ipj.analyze_source(src)], [5])

    def test_string_replace_is_not_a_filesystem_call(self):
        src = "def f(root, name):\n    p = str(root / name)\n    return p.replace('a', 'b')\n"
        self.assertEqual(ipj.analyze_source(src), [])
        self.assertTrue(ipj.analyze_source("def f(root, tmp, name):\n    p = root / name\n    p.replace(tmp)\n"))

    def test_a_file_nested_too_deeply_is_skipped_with_a_warning(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "generated.py").write_text("def f():\n    return " + " + ".join(["'a'"] * 3000) + "\n")
            Path(d, "app.py").write_text("def f(root, name):\n    return (root / name).read_text()\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                hits = ipj.scan(Path(d), [], (), "inter-path-join")
        self.assertEqual([h[0] for h in hits], ["app.py"])
        self.assertIn("::warning::inter-path-join: 'generated.py'", err.getvalue())

    def test_scan_deduplicates_symlinked_python_files(self):
        with tempfile.TemporaryDirectory() as d:
            real = Path(d, "app.py")
            real.write_text("def f(root, name):\n    return (root / name).read_text()\n")
            Path(d, "alias.py").symlink_to(real)
            hits = ipj.scan(Path(d), [], (), "inter-path-join")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], "app.py")

    def test_match_and_trystar_bodies_are_analyzed(self):
        match_src = (
            "def f(root, name, kind):\n"
            "    match kind:\n"
            "        case 'a':\n"
            "            return (root / name).read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(match_src))
        trystar_src = (
            "def f(root, name):\n"
            "    try:\n"
            "        pass\n"
            "    except* ValueError:\n"
            "        return (root / name).read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(trystar_src))

    def test_augassign_tracks_path_joins(self):
        div_src = (
            "def f(root, name):\n"
            "    p = root\n"
            "    p /= name\n"
            "    return p.read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(div_src))
        add_src = (
            "def f(root, name):\n"
            "    rel = 'prefix'\n"
            "    rel += name\n"
            "    return (root / rel).read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(add_src))

    def test_clean_reassignment_clears_stale_join_state(self):
        src = (
            "def f(root, name):\n"
            "    p = root / name\n"
            "    p = root / 'fixed.txt'\n"
            "    return p.read_text()\n"
        )
        self.assertEqual(ipj.analyze_source(src), [])

    def test_retaint_inside_if_branch_persists_after_merge(self):
        src = (
            "def f(root, name, filename, cond):\n"
            "    p = safe_join(root, name)\n"
            "    if cond:\n"
            "        p = root / filename\n"
            "    return p.read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(src))

    def test_dictcomp_return_builder_is_tracked(self):
        src = (
            "def _build(root, files):\n"
            "    return {k: root / k for k in files}\n"
            "def use(root, files):\n"
            "    return _build(root, files)\n"
        )
        fn = next(n for n in __import__("ast").parse(src).body if n.name == "_build")
        res = ipj._return_joined(fn.body[0].value, {"files"}, set(), {}, {}, set())
        self.assertIsNotNone(res)

    def test_comprehension_target_over_clean_iterable_shadows_taint(self):
        builder_src = (
            "def _build(root, name):\n"
            "    return [root / name for name in ('a', 'b')]\n"
        )
        fn = __import__("ast").parse(builder_src).body[0]
        self.assertIsNone(ipj._return_joined(fn.body[0].value, {"name"}, set(), {}, {}, set()))
        sink_src = (
            "def f(root, name):\n"
            "    return [(root / name).read_text() for name in ('a', 'b')]\n"
        )
        self.assertEqual(ipj.analyze_source(sink_src), [])

    def test_comprehension_filter_respects_polarity_and_target(self):
        negated_src = (
            "def f(root, paths):\n"
            "    return [(root / p).read_text() for p in paths if not is_within(root, p)]\n"
        )
        self.assertTrue(ipj.analyze_source(negated_src))
        other_target_src = (
            "def f(root, paths, files):\n"
            "    return [(root / p / f).read_text() for p in paths for f in files if is_within(root, p)]\n"
        )
        self.assertTrue(ipj.analyze_source(other_target_src))
        safe_src = (
            "def f(root, paths):\n"
            "    return [(root / p).read_text() for p in paths if is_within(root, p)]\n"
        )
        self.assertEqual(ipj.analyze_source(safe_src), [])

    def test_sink_helper_requires_dominating_validation_before_sink(self):
        after_src = (
            "def _read(path):\n"
            "    data = path.read_text()\n"
            "    safe_name(path)\n"
            "    return data\n"
            "def caller(root, name):\n"
            "    return _read(root / name)\n"
        )
        self.assertTrue(ipj.analyze_source(after_src))
        branch_src = (
            "def _read(path, flag):\n"
            "    if flag:\n"
            "        if not is_within(path):\n"
            "            raise ValueError\n"
            "    return path.read_text()\n"
            "def caller(root, name, flag):\n"
            "    return _read(root / name, flag)\n"
        )
        self.assertTrue(ipj.analyze_source(branch_src))


if __name__ == "__main__":
    unittest.main()
