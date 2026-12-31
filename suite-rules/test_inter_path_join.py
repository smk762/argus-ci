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

    def test_non_os_sep_attribute_is_not_treated_as_path_separator(self):
        non_path = (
            "def f(prefix, config, name):\n"
            "    return open(f'{prefix}{config.sep}{name}').read()\n"
        )
        self.assertEqual(ipj.analyze_source(non_path), [])
        for sep_expr in ("os.sep", "os.path.sep", "os.altsep", "posixpath.sep", "ntpath.altsep"):
            with self.subTest(sep_expr=sep_expr):
                path_src = (
                    "import os, posixpath, ntpath\n"
                    f"def f(prefix, name):\n    return open(f'{{prefix}}{{{sep_expr}}}{{name}}').read()\n"
                )
                self.assertTrue(ipj.analyze_source(path_src))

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

    def test_silence_regex_does_not_match_rule_id_prefix_or_miss_trailing_dash(self):
        self.assertFalse(ipj._silenced(["# nosemgrep: path-join-legacy"], "path-join", 1))
        self.assertFalse(ipj._silenced(["# noqa: path-join.v2"], "path-join", 1))
        self.assertTrue(ipj._silenced(["# nosemgrep: path-join"], "path-join", 1))
        self.assertTrue(ipj._silenced(["# nosemgrep: foo-"], "foo-", 1))

    def test_backslash_only_check_does_not_clear_posix_paths(self):
        src = (
            "def f(root, name):\n"
            "    if '\\\\' in name or '..' in name:\n"
            "        raise ValueError\n"
            "    return (root / name).read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(src))

    def test_nested_base_join_in_join_joinpath_and_path(self):
        for expr in (
            "os.path.join(os.path.join(root, name), 'f')",
            "Path(Path(root, name), 'f')",
            "(root / name).joinpath('f')",
        ):
            with self.subTest(expr=expr):
                src = (
                    "import os\nfrom pathlib import Path\n"
                    f"def f(root, name):\n    open({expr})\n"
                )
                self.assertTrue(ipj.analyze_source(src))

    def test_passthru_guard_detection_is_flow_sensitive(self):
        src = (
            "def pick(path, cond):\n"
            "    if cond:\n"
            "        return path\n"
            "    if not is_within(path):\n"
            "        raise ValueError\n"
            "    return path\n"
        )
        fn = __import__("ast").parse(src).body[0]
        self.assertEqual(ipj._fn_passthru_params(fn), {0})

    @staticmethod
    def _passthru(body: str) -> set[int]:
        src = "def pick(p, flag, raw, items):\n" + "".join(f"    {line}\n" for line in body.splitlines())
        return ipj._fn_passthru_params(__import__("ast").parse(src).body[0])

    def test_an_unguarded_reassignment_in_a_nested_block_outlives_the_block(self):
        cases = {
            "if": "safe_name(p)\nif flag:\n    p = raw\nreturn p",
            "else": "safe_name(p)\nif flag:\n    pass\nelse:\n    p = raw\nreturn p",
            "else of a rejecting if": "if not is_safe_name(p):\n    raise ValueError\nelse:\n    p = raw\nreturn p",
            "try": "safe_name(p)\ntry:\n    p = raw\nexcept OSError:\n    pass\nreturn p",
            "except": "safe_name(p)\ntry:\n    flag()\nexcept OSError:\n    p = raw\nreturn p",
            "finally": "safe_name(p)\ntry:\n    flag()\nfinally:\n    p = raw\nreturn p",
            "for": "safe_name(p)\nfor i in items:\n    p = raw\nreturn p",
            "while": "safe_name(p)\nwhile flag:\n    p = raw\nreturn p",
            "with": "safe_name(p)\nwith flag:\n    p = raw\nreturn p",
            "match": "safe_name(p)\nmatch flag:\n    case 1:\n        p = raw\nreturn p",
            "nested": "safe_name(p)\nif flag:\n    for i in items:\n        with i:\n            p = raw\nreturn p",
        }
        for name, body in cases.items():
            with self.subTest(name):
                self.assertEqual(self._passthru(body), {0})

    def test_a_guard_in_a_nested_block_counts_only_when_every_path_has_it(self):
        guarded = {
            "try, handler raises": "try:\n    p = safe_basename(p)\nexcept ValueError:\n    raise\nreturn p",
            "with": "with flag:\n    p = safe_name(p)\nreturn p",
            "both branches": "if flag:\n    p = safe_name(p)\nelse:\n    safe_basename(p)\nreturn p",
            "else raises": "if flag:\n    p = safe_name(p)\nelse:\n    raise ValueError\nreturn p",
            "finally": "try:\n    flag()\nfinally:\n    p = safe_name(p)\nreturn p",
        }
        for name, body in guarded.items():
            with self.subTest(name):
                self.assertEqual(self._passthru(body), set())
        unguarded = {
            "one branch": "if flag:\n    p = safe_name(p)\nreturn p",
            "try, handler falls through": "try:\n    p = safe_basename(p)\nexcept ValueError:\n    pass\nreturn p",
            "loop may not run": "for i in items:\n    p = safe_name(p)\nreturn p",
            "a later iteration": "safe_name(p)\nfor i in items:\n    if i:\n        return p\n    p = raw",
            "break before the guard": "safe_name(p)\nwhile flag:\n    p = raw\n    if raw:\n        break\n    p = safe_name(p)\nreturn p",
            "a case that does not guard": "match flag:\n    case 1:\n        p = safe_name(p)\n    case _:\n        pass\nreturn p",
            "positive check does not outlive its body": "if is_safe_name(p):\n    flag()\nreturn p",
            "return in finally": "safe_name(p)\ntry:\n    p = raw\n    p = safe_name(p)\nfinally:\n    return p",
        }
        for name, body in unguarded.items():
            with self.subTest(name):
                self.assertEqual(self._passthru(body), {0})

    def test_a_helper_that_unguards_its_parameter_in_a_branch_taints_the_callers_join(self):
        helper = (
            "def pick(name, raw):\n"
            "    safe_name(name)\n"
            "    if raw:\n"
            "        name = raw + name\n"
            "    return name\n"
        )
        caller = "def f(root, filename):\n    open(root / pick(filename, None))\n"
        self.assertEqual([h.line for h in ipj.analyze_source(helper + caller)], [7])
        kept = helper.replace("        name = raw + name\n", "        name = safe_name(raw)\n")
        self.assertEqual(ipj.analyze_source(kept + caller), [])

    def test_pass4_only_flags_the_class_method_actually_used_in_a_sink(self):
        src = (
            "class A:\n"
            "    def build(self, root, name):\n"
            "        return root / name\n"
            "    def run(self, root, name):\n"
            "        return self.build(root, name).read_text()\n"
            "class B:\n"
            "    def build(self, root, name):\n"
            "        return root / name\n"
        )
        hits = ipj.analyze_source(src)
        self.assertEqual([h.line for h in hits], [3])

    def test_unreadable_file_emits_finding_instead_of_silent_skip(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d, "bad.py")
            bad.write_bytes(b"\xff\xfe\x00invalid utf-8")
            hits = ipj.scan(Path(d), [], (), "inter-path-join")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], "bad.py")
        self.assertIn("cannot read file", hits[0][2])

    def test_multi_step_div_recurses_into_wrapped_and_call_joins(self):
        for expr in (
            "Path(root / name) / 'x'",
            "str(root / name) / 'x'",
            "root.joinpath(name) / 'x'",
            "os.path.join(root, name) / 'x'",
            "Path(root, name) / 'x'",
        ):
            with self.subTest(expr=expr):
                src = (
                    "import os\nfrom pathlib import Path\n"
                    f"def f(root, name):\n    open({expr})\n"
                )
                self.assertEqual([h.line for h in ipj.analyze_source(src)], [4])

    def test_comprehension_target_shadows_outer_tainted_name(self):
        silent_const = (
            "CONSTANT_DIRS = ('a', 'b')\n"
            "def f(root, name):\n"
            "    return [open(root / name) for name in CONSTANT_DIRS]\n"
        )
        silent_lit = (
            "def f(root, name):\n"
            "    return [open(root / name) for name in ('a', 'b')]\n"
        )
        still_fires = (
            "def f(root, name):\n"
            "    return [open(root / name) for _ in ('a',)]\n"
        )
        self.assertEqual(ipj.analyze_source(silent_const), [])
        self.assertEqual(ipj.analyze_source(silent_lit), [])
        self.assertEqual([h.line for h in ipj.analyze_source(still_fires)], [2])

    def test_comprehension_target_shadows_an_outer_join_when_the_iterable_is_tainted(self):
        # `p` in the element is a loop element of `files`, not the join on line 3.
        returned = (
            "import os\n"
            "def file_paths(base, name, files):\n"
            "    p = os.path.join(base, name)\n"
            "    return [p / 'INDEX.json' for p in files]\n"
        )
        sink = (
            "import os\n"
            "def f(root, name, files):\n"
            "    p = os.path.join(root, name)\n"
            "    return [open(p) for p in files]\n"
        )
        self.assertEqual(ipj.analyze_source(returned), [])
        self.assertEqual(ipj.analyze_source(sink), [])
        # A target of another name leaves the outer join in reach.
        self.assertEqual([h.line for h in ipj.analyze_source(returned.replace("for p in", "for _ in"))], [3])
        self.assertEqual([h.line for h in ipj.analyze_source(sink.replace("for p in", "for _ in"))], [3])

    def test_a_check_in_a_try_body_does_not_hold_where_a_handler_falls_through(self):
        head = (
            "def f(root, name):\n"
            "    p = root / name\n"
            "    try:\n"
            "        if not inside(p):\n"
            "            raise ValueError(p)\n"
        )
        swallowed = head + "    except ValueError:\n        pass\n    open(p)\n"
        reraised = head + "    except ValueError:\n        raise\n    open(p)\n"
        in_handler = head + "    except ValueError:\n        open(p)\n        raise\n"
        in_else = head + "    except ValueError:\n        pass\n    else:\n        open(p)\n"
        statement = (
            "def f(root, name):\n"
            "    try:\n"
            "        safe_name(name)\n"
            "    except ValueError:\n"
            "        log('bad name')\n"
            "    open(root / name)\n"
        )
        self.assertEqual([h.line for h in ipj.analyze_source(swallowed)], [2])
        self.assertEqual([h.line for h in ipj.analyze_source(in_handler)], [2])
        self.assertEqual([h.line for h in ipj.analyze_source(statement)], [6])
        self.assertEqual(ipj.analyze_source(reraised), [])
        self.assertEqual(ipj.analyze_source(in_else), [])

    def test_passthru_function_tracks_keyword_arguments(self):
        src_kw = (
            "def pick(base, name):\n"
            "    return name\n"
            "def f(root, filename):\n"
            "    open(root / pick(root, name=filename))\n"
        )
        src_kwonly = (
            "def pick_kw(*, name):\n"
            "    return name\n"
            "def f(root, filename):\n"
            "    open(root / pick_kw(name=filename))\n"
        )
        src_posonly = (
            "def pick_pos(name, /):\n"
            "    return name\n"
            "def f(root, filename):\n"
            "    open(root / pick_pos('fixed', name=filename))\n"
        )
        self.assertEqual([h.line for h in ipj.analyze_source(src_kw)], [4])
        self.assertEqual([h.line for h in ipj.analyze_source(src_kwonly)], [4])
        self.assertEqual(ipj.analyze_source(src_posonly), [])

    def test_a_helper_that_returns_another_passthrough_is_one(self):
        chained = (
            "def outer(name):\n"
            "    return middle(0, value=name)\n"
            "def middle(n, value):\n"
            "    return inner(value)\n"
            "def inner(v):\n"
            "    return v\n"
            "def f(root, filename):\n"
            "    open(root / outer(filename))\n"
        )
        guarded = chained.replace("    return middle(0, value=name)\n",
                                  "    name = safe_name(name)\n    return middle(0, value=name)\n")
        other_arg = chained.replace("middle(0, value=name)", "middle(name, value='fixed')")
        recursive = "def loop(v):\n    return loop(v)\ndef f(root, filename):\n    open(root / loop(filename))\n"
        self.assertEqual([h.line for h in ipj.analyze_source(chained)], [8])
        self.assertEqual(ipj.analyze_source(guarded), [])
        self.assertEqual(ipj.analyze_source(other_arg), [])
        self.assertEqual(ipj.analyze_source(recursive), [])

    def test_taint_propagates_through_pathlib_div_operator(self):
        src_div = (
            "from pathlib import Path\n"
            "def f(root, req):\n"
            "    open(root / (Path('sub') / req['path']))\n"
        )
        src_join = (
            "import os\nfrom pathlib import Path\n"
            "def f(root, req):\n"
            "    open(os.path.join(root, Path('sub') / req['path']))\n"
        )
        src_numeric = (
            "def f(root, size):\n"
            "    open(root / str(size / 1024))\n"
        )
        self.assertEqual([h.line for h in ipj.analyze_source(src_div)], [3])
        self.assertEqual([h.line for h in ipj.analyze_source(src_join)], [4])
        self.assertEqual(ipj.analyze_source(src_numeric), [])

    def test_startswith_dot_requires_full_separator_check_not_is_absolute(self):
        bad = (
            "from pathlib import Path\n"
            "def f(root, name):\n"
            "    if Path(name).is_absolute() or name.startswith('.'):\n"
            "        raise ValueError\n"
            "    return (root / name).read_text()\n"
        )
        ok_sep = (
            "def f(root, name):\n"
            "    if '/' in name or name.startswith('.'):\n"
            "        raise ValueError\n"
            "    return (root / name).read_text()\n"
        )
        ok_abs_dotdot = (
            "from pathlib import Path\n"
            "def f(root, name):\n"
            "    if Path(name).is_absolute() or '..' in Path(name).parts:\n"
            "        raise ValueError\n"
            "    return (root / name).read_text()\n"
        )
        self.assertEqual([h.line for h in ipj.analyze_source(bad)], [5])
        self.assertEqual(ipj.analyze_source(ok_sep), [])
        self.assertEqual(ipj.analyze_source(ok_abs_dotdot), [])

    def test_a_containment_check_validates_the_path_not_its_base(self):
        for check in (
            "    if not is_within(name, rel):\n        raise ValueError\n",
            "    if _escapes(name, rel):\n        raise ValueError\n",
        ):
            with self.subTest(check=check):
                src = "def f(root, name, rel):\n" + check + "    return (root / {}).read_text()\n"
                self.assertEqual(ipj.analyze_source(src.format("rel")), [])  # what was checked
                self.assertTrue(ipj.analyze_source(src.format("name")))  # the base it was held to
        # argus-mask faces.py: is_safe_name's second argument is the pattern the name must match.
        self.assertEqual(ipj.analyze_source("def f(root, name):\n    if not is_safe_name(name, _FACE_ID):\n"
                                            "        return False\n    return (root / name).is_dir()\n"), [])
        positive = "def f(root, name, rel):\n    if inside(name, rel):\n        return (root / {}).read_text()\n"
        self.assertEqual(ipj.analyze_source(positive.format("rel")), [])
        self.assertTrue(ipj.analyze_source(positive.format("name")))

    def test_a_parent_mismatch_counts_only_against_a_trusted_directory(self):
        def hits(base: str, setup: str = "") -> list[ipj.Finding]:
            return ipj.analyze_source(
                f"def f(self, root, rel, target, settings):\n{setup}    p = (root / rel).resolve()\n"
                f"    if p.parent != {base}:\n        raise ValueError\n    return p.read_text()\n")

        for base in ("root", "root.resolve()", "Path(root)", "self.jobs_dir", "settings.data_dir.resolve()", "ROOT",
                     "root / 'sub'", "Path.cwd()", "Path(__file__).parent"):
            with self.subTest(base=base):
                self.assertEqual(hits(base), [])
        self.assertEqual(hits("here", "    here = root.resolve()\n"), [])
        for base in ("target", "target.resolve()", "rel", "root / target", "pick(target)"):
            with self.subTest(base=base):
                self.assertTrue(hits(base))
        self.assertTrue(hits("file_path", "    file_path = target.resolve()\n"))

    def test_dict_unpacking_is_not_treated_as_constant_iterable(self):
        for expr in ("{**name}", "{**name, 'k': 1}"):
            with self.subTest(expr=expr):
                src = (
                    "def f(root, name):\n"
                    f"    for filename in {expr}:\n"
                    "        open(root / filename)\n"
                )
                self.assertEqual([h.line for h in ipj.analyze_source(src)], [3])

    def test_dict_values_and_items_check_non_constant_values(self):
        bad_values = (
            "def f(root, name):\n"
            "    for v in {'a': name}.values():\n"
            "        open(root / v)\n"
        )
        bad_items = (
            "def f(root, name):\n"
            "    for k, v in {'a': name}.items():\n"
            "        open(root / v)\n"
        )
        ok_keys = (
            "def f(root, name):\n"
            "    for k in {'a': name}:\n"
            "        open(root / k)\n"
        )
        ok_const = (
            "def f(root, name):\n"
            "    for v in {'a': 'fixed'}.values():\n"
            "        open(root / v)\n"
        )
        self.assertEqual([h.line for h in ipj.analyze_source(bad_values)], [3])
        self.assertEqual([h.line for h in ipj.analyze_source(bad_items)], [3])
        self.assertEqual(ipj.analyze_source(ok_keys), [])
        self.assertEqual(ipj.analyze_source(ok_const), [])

    def test_outside_root_requires_matching_root_in_neq(self):
        bad = (
            "from pathlib import Path\n"
            "def f(root, name, other):\n"
            "    p = (Path(root) / name).resolve()\n"
            "    if root not in p.parents and p != other:\n"
            "        raise ValueError\n"
            "    return open(p)\n"
        )
        good = (
            "from pathlib import Path\n"
            "def f(root, name):\n"
            "    p = (Path(root) / name).resolve()\n"
            "    if root not in p.parents and p != root:\n"
            "        raise ValueError\n"
            "    return open(p)\n"
        )
        self.assertEqual(ipj._outside_root(ipj.ast.parse("root not in p.parents and p != other", mode="eval").body, {"p"}), None)
        self.assertEqual(ipj._outside_root(ipj.ast.parse("root not in p.parents and p != root", mode="eval").body, {"p"}), "p")
        self.assertEqual(ipj._outside_root(ipj.ast.parse("root not in p.parents and root != p", mode="eval").body, {"p"}), "p")
        self.assertTrue(ipj.analyze_source(bad))
        self.assertEqual(ipj.analyze_source(good), [])

    def test_not_in_only_validates_against_allowlist_comparators(self):
        for expr in (
            "x not in request.args",
            "x not in request.ROOT",
            "x not in user_input.ALLOWED_DIR",
            "x not in request.args.ALLOWED",
            "x not in get_cfg().ALLOWED",
            "x not in {request.ALLOWED_DIR}",
            "x not in [user.ALLOWED_DIR]",
            "x not in {get_cfg().ALLOWED}",
            "x not in cache",
            "x not in DISALLOWED",
            "x not in DENY_LIST",
            "x not in BLOCK_LIST",
            "x not in UNSAFE_PATHS",
            "x not in DENYLIST_NAMES",
            "x not in DENYLIST",
            "x not in BLOCKLIST_PATHS",
            "x not in BLACKLIST_NAMES",
            "x not in BANLIST",
            "x not in EXCLUDED_DIRS",
            "x not in EXCLUDES",
            "x not in NOT_ALLOWED",
            "x not in settings.DENYLIST_PATHS",
        ):
            with self.subTest(expr=expr):
                test = ipj.ast.parse(expr, mode="eval").body
                self.assertEqual(ipj._vars_validated_by_rejecting_if(test), set())
        for expr in (
            "x not in ALLOWED",
            "x not in settings.ALLOWED",
            "x not in {settings.ALLOWED_DIR}",
            "x not in UNIT_TEST_ROOTS",
            "x not in BANNER_DIRS",
            "x not in DENYLISTED_BY",
            "x not in BLACK_THEMES",
            "x not in EXCLUDER_ROOTS",
            "x not in NOTES_DIRS",
            "x not in DISTRO_PATHS",
            "x not in {'a', 'b'}",
            "x not in os.listdir(root)",
        ):
            with self.subTest(expr=expr):
                test = ipj.ast.parse(expr, mode="eval").body
                self.assertEqual(ipj._vars_validated_by_rejecting_if(test), {"x"})

    def test_selected_files_deduplicates_symlinks_on_default_scan(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "real").mkdir()
            target = root / "real" / "mod.py"
            target.write_text("x = 1\n")
            (root / "alias.py").symlink_to(target)
            files = ipj._selected_files(root, [], ())
            self.assertEqual(len(files), 1, files)

    def test_containment_guard_does_not_validate_the_trusted_root(self):
        # `is_within(p, name)` checks `name`, not `p`. Marking `p` validated hid the
        # earlier unchecked join of `rel` when `p` itself reached a sink.
        src = (
            "def f(path, name, rel):\n"
            "    p = path / rel\n"
            "    if not is_within(p, name):\n"
            "        raise ValueError\n"
            "    return p.read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(src))
        src_ok = (
            "def f(root, name):\n"
            "    if not is_within(root, name):\n"
            "        raise ValueError\n"
            "    return (root / name).read_text()\n"
        )
        self.assertEqual(ipj.analyze_source(src_ok), [])

    def test_retaint_inside_if_is_not_undone_by_sanitized_restore(self):
        src = (
            "def f(root, name, rel, cond):\n"
            "    name = safe_name(name)\n"
            "    if cond:\n"
            "        name = rel\n"
            "    return (root / name).read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(src))

    def test_aliases_inside_compound_bodies_are_tracked(self):
        for body in (
            "    if cond:\n        q = p\n    open(q)\n",
            "    for _ in xs:\n        q = p\n    open(q)\n",
            "    with ctx():\n        q = p\n    open(q)\n",
        ):
            src = f"def helper(p, cond, xs, ctx):\n{body}\ndef caller(root, name):\n    helper(root / name, True, [1], None)\n"
            with self.subTest(body=body):
                self.assertTrue(ipj.analyze_source(src))

    def test_resolved_state_after_if_else_intersects_else_branch(self):
        src = (
            "from pathlib import Path\n"
            "def helper(p, raw, cond, base):\n"
            "    p = p.resolve()\n"
            "    if cond:\n"
            "        p = p.resolve()\n"
            "    else:\n"
            "        p = Path(raw)\n"
            "    p.relative_to(base)\n"
            "    open(p)\n"
            "def caller(root, name):\n"
            "    helper(root / name, name, False, root)\n"
        )
        self.assertTrue(ipj.analyze_source(src))

    def test_all_caps_data_names_are_not_trusted_dirs(self):
        for name in ("DATA_FILE", "INPUT_PATH", "TARGET_FILE"):
            with self.subTest(name=name):
                self.assertFalse(ipj._is_trusted_dir(ipj.ast.parse(name, mode="eval").body, set()))
        self.assertTrue(ipj._is_trusted_dir(ipj.ast.parse("ROOT_DIR", mode="eval").body, set()))

    def test_allowlist_container_rejects_dynamic_values(self):
        for expr in ("[user_input]", "(request.args['file'],)", "{'a': user_input}", "[]"):
            with self.subTest(expr=expr):
                self.assertFalse(ipj._is_allowlist_expr(ipj.ast.parse(expr, mode="eval").body))
        for expr in ("['a', 'b']", "('a', ALLOWED)", "{'a': 1}"):
            with self.subTest(expr=expr):
                self.assertTrue(ipj._is_allowlist_expr(ipj.ast.parse(expr, mode="eval").body))

    def test_allowlist_dir_listing_rejects_dynamic_args_and_dotdot_glob(self):
        for expr in ("os.listdir(user_input)", "user_input.iterdir()", "ROOT.glob('../*')", "ROOT.glob(pat)"):
            with self.subTest(expr=expr):
                self.assertFalse(ipj._is_allowlist_expr(ipj.ast.parse(expr, mode="eval").body))
        for expr in ("os.listdir(ROOT)", "ROOT.iterdir()", "ROOT.glob('*.json')"):
            with self.subTest(expr=expr):
                self.assertTrue(ipj._is_allowlist_expr(ipj.ast.parse(expr, mode="eval").body))

    def test_constant_json_loads_is_not_tainted(self):
        self.assertEqual(
            ipj._expr_tainted(ipj.ast.parse("json.loads('{}')", mode="eval").body, set(), set(), {}, set()),
            set(),
        )
        self.assertTrue(
            ipj._expr_tainted(ipj.ast.parse("json.loads(raw)", mode="eval").body, set(), set(), {}, set())
        )
        src = (
            "import json\n"
            "from pathlib import Path\n"
            "def f(root):\n"
            "    cfg = json.loads('{\"k\": \"ok.txt\"}')\n"
            "    return (Path(root) / cfg['k']).read_text()\n"
        )
        self.assertEqual(ipj.analyze_source(src), [])

    def test_record_deduplicates_by_line_function_and_detail_not_line_only(self):
        src = (
            "from pathlib import Path\n"
            "def f(root, name, rel): return (Path(root) / name).read_text() + (Path(root) / rel).read_text()\n"
        )
        found = ipj.analyze_source(src)
        self.assertEqual(len(found), 2, found)


    def test_tuple_unpacking_assignment_propagates_taint(self):
        src = (
            "import json\n"
            "from pathlib import Path\n"
            "def f(root, raw):\n"
            "    data = json.loads(raw)\n"
            "    dst, _ = (Path(root) / data['name'], 'ok')\n"
            "    return dst.read_text()\n"
        )
        found = ipj.analyze_source(src)
        self.assertTrue(found, "expected tuple-unpacked join taint to be detected")

    def test_is_relative_to_requires_trusted_root(self):
        untrusted = ipj.ast.parse("not p.resolve().is_relative_to(target)", mode="eval").body
        self.assertNotIn("p", ipj._vars_validated_by_rejecting_if(untrusted, set()))
        fs_root = ipj.ast.parse("not p.resolve().is_relative_to('/')", mode="eval").body
        self.assertNotIn("p", ipj._vars_validated_by_rejecting_if(fs_root, set()))
        pos_untrusted = ipj.ast.parse("p.resolve().is_relative_to(target)", mode="eval").body
        self.assertNotIn("p", ipj._vars_validated_by_positive_cond(pos_untrusted, set()))
        trusted = ipj.ast.parse("not p.resolve().is_relative_to(ROOT)", mode="eval").body
        self.assertIn("p", ipj._vars_validated_by_rejecting_if(trusted, set()))

    def test_bare_fullmatch_validates_second_arg(self):
        bare = ipj.ast.parse("not fullmatch(PAT, name)", mode="eval").body
        got = ipj._vars_validated_by_rejecting_if(bare, set())
        self.assertIn("name", got)
        self.assertNotIn("PAT", got)
        comp = ipj.ast.parse("fullmatch(PAT, name)", mode="eval").body
        got_comp = ipj._vars_validated_by_comp_if(comp, set())
        self.assertIn("name", got_comp)
        self.assertNotIn("PAT", got_comp)
        bound = ipj.ast.parse("not fullmatch(name)", mode="eval").body  # fullmatch = PAT.fullmatch
        self.assertIn("name", ipj._vars_validated_by_rejecting_if(bound, set()))
        method = ipj.ast.parse("not PAT.fullmatch(name)", mode="eval").body
        self.assertIn("name", ipj._vars_validated_by_rejecting_if(method, set()))

    def test_dictcomp_propagates_taint_in_expr_tainted(self):
        expr = ipj.ast.parse("{k: v for k, v in tainted.items()}", mode="eval").body
        self.assertTrue(ipj._expr_tainted(expr, {"tainted"}, set(), {}, set()))

    def test_try_else_uses_try_body_validation(self):
        src = (
            "def sink(p):\n"
            "    try:\n"
            "        p.resolve().relative_to(ROOT)\n"
            "    except ValueError:\n"
            "        log('bad')\n"
            "    else:\n"
            "        p.read_text()\n"
        )
        fn = next(n for n in ipj.ast.parse(src).body if isinstance(n, ipj.ast.FunctionDef))
        self.assertNotIn("p", ipj._sunk_params(fn, {}))

    def test_for_with_match_shadow_clears_guard(self):
        cases = [
            "def f(p, items):\n    p = safe_name(p)\n    for p in items:\n        pass\n    return p\n",
            "def f(p, ctx):\n    p = safe_name(p)\n    with ctx() as p:\n        pass\n    return p\n",
            "def f(p, val):\n    p = safe_name(p)\n    match val:\n        case p:\n            pass\n    return p\n",
            "def f(p, val):\n    p = safe_name(p)\n    match val:\n        case {'a': 1, **p}:\n            pass\n    return p\n",
            # nested in a block whose state is taken from a scan of its statements
            "def f(p, a):\n    p = safe_name(p)\n    while a:\n        for p, _ in a:\n            pass\n    return p\n",
            "def f(p, a):\n    p = safe_name(p)\n    try:\n        with a as p:\n            b()\n    except E:\n        pass\n    return p\n",
        ]
        for src in cases:
            with self.subTest(src=src):
                fn = next(n for n in ipj.ast.parse(src).body if isinstance(n, ipj.ast.FunctionDef))
                self.assertIn("p", ipj._fn_passthru_vars(fn))
        kept = "def f(p, d):\n    p = safe_name(p)\n    for d[p] in d:\n        pass\n    return p\n"  # reads p
        self.assertNotIn("p", ipj._fn_passthru_vars(ipj.ast.parse(kept).body[0]))

    def test_slash_in_path_parts_not_full_sep_check(self):
        cond = ipj.ast.parse("'/' in Path(x).parts or x.startswith('.')", mode="eval").body
        self.assertNotIn("x", ipj._vars_validated_by_rejecting_if(cond, set()))
        cond_full = ipj.ast.parse("'/' in x or x.startswith('.')", mode="eval").body
        self.assertIn("x", ipj._vars_validated_by_rejecting_if(cond_full, set()))

    def test_get_on_tainted_receiver_preserves_taint(self):
        expr = ipj.ast.parse("payload.get('custom_key')", mode="eval").body
        self.assertIn("payload", ipj._expr_tainted(expr, {"payload"}, set(), {}, set()))
        expr_default = ipj.ast.parse("safe.get('custom_key', tainted)", mode="eval").body
        self.assertIn("tainted", ipj._expr_tainted(expr_default, {"tainted"}, set(), {}, set()))

    def test_starred_and_container_expressions_preserve_taint(self):
        starred = ipj.ast.parse("Path(root, *parts)", mode="eval").body
        self.assertIn("parts", ipj._expr_tainted(starred, {"parts"}, set(), {}, set()))
        raw_starred = ipj.ast.parse("f(*parts)", mode="eval").body.args[0]
        self.assertIn("parts", ipj._expr_tainted(raw_starred, {"parts"}, set(), {}, set()))
        container = ipj.ast.parse("[safe, name]", mode="eval").body
        self.assertIn("name", ipj._expr_tainted(container, {"name"}, set(), {}, set()))

    def test_try_except_and_finally_use_pre_try_validation(self):
        src_except = (
            "def sink(p):\n"
            "    try:\n"
            "        p.resolve().relative_to(ROOT)\n"
            "    except ValueError:\n"
            "        p.unlink()\n"
            "        raise\n"
        )
        fn_e = next(n for n in ipj.ast.parse(src_except).body if isinstance(n, ipj.ast.FunctionDef))
        self.assertIn("p", ipj._sunk_params(fn_e, {}))

        src_finally = (
            "def sink(p):\n"
            "    try:\n"
            "        p.resolve().relative_to(ROOT)\n"
            "    finally:\n"
            "        p.unlink()\n"
        )
        fn_f = next(n for n in ipj.ast.parse(src_finally).body if isinstance(n, ipj.ast.FunctionDef))
        self.assertIn("p", ipj._sunk_params(fn_f, {}))

    def test_rebinding_param_by_unpack_augassign_or_walrus_clears_guard(self):
        cases = [
            "def f(p, raw):\n    p = safe_name(p)\n    p, _ = raw, ''\n    return p\n",
            "def f(p, raw):\n    p = safe_name(p)\n    p += '/../x'\n    return p\n",
            "def f(p, raw):\n    p = safe_name(p)\n    if (p := raw):\n        return p\n",
        ]
        for body in ("while a:\n        p, _ = a, ''", "for q in a:\n        p += a", "while (p := a):\n        pass",
                     "with ctx(p := a):\n        pass", "match a:\n        case _ if (p := a):\n            return p"):
            cases.append(f"def f(p, a):\n    p = safe_name(p)\n    {body}\n    return p\n")
        for src in cases:
            with self.subTest(src=src):
                self.assertIn("p", ipj._fn_passthru_vars(ipj.ast.parse(src).body[0]))
        for body in ("p += '.json'", "if (p := safe_name(p)):\n        pass", "while a:\n        p += '_x'"):
            with self.subTest(kept=body):
                src = f"def f(p, a):\n    p = safe_name(p)\n    {body}\n    return p\n"
                self.assertNotIn("p", ipj._fn_passthru_vars(ipj.ast.parse(src).body[0]))

    def test_a_comprehension_filter_checks_what_it_keeps(self):
        for src, hits in (("{k: 1 for k in t if RE.fullmatch(k)}", False), ("[k for k in t if RE.fullmatch(k)]", False),
                          ("{k: v for k, v in t.items() if RE.fullmatch(k)}", True), ("{k: 1 for k in t if k}", True)):
            with self.subTest(src):
                expr = ipj.ast.parse(src, mode="eval").body
                self.assertEqual(bool(ipj._expr_tainted(expr, {"t"}, set(), {}, set())), hits)

    def test_get_by_data_key_or_class(self):
        for src, hits in (("get('filename')", True), ("get('colour')", False), ("db.get(Pack, t)", False),
                          ("db.get(models.Pack, t)", False), ("d.get(KEY, t)", True), ("t.get(KEY)", True)):
            with self.subTest(src):
                expr = ipj.ast.parse(src, mode="eval").body
                self.assertEqual(bool(ipj._expr_tainted(expr, {"t"}, set(), {}, set())), hits)

    def _flags(self, body: str, args: str = "root, name, flag, files") -> bool:
        lines = "".join(f"    {line}\n" for line in body.splitlines())
        return bool(ipj.analyze_source(f"def f({args}):\n{lines}"))

    def test_a_check_counts_only_on_the_paths_it_runs_on(self):
        use = "\nopen(root / name)"
        unchecked = {
            "one branch": "if flag:\n    safe_name(name)",
            "a while body": "while flag():\n    name = safe_name(name)",
            "a break before it": "while True:\n    if flag:\n        break\n    safe_name(name)",
            "a continue before it": "for _ in flag:\n    if flag:\n        continue\n    safe_name(name)",
            "one case": "match flag:\n    case 1:\n        safe_name(name)",
            "a handler that goes on": "try:\n    safe_name(name)\nexcept ValueError:\n    flag()",
            "suppress": "with suppress(ValueError):\n    safe_name(name)",
            "contextlib.suppress": "with contextlib.suppress(ValueError):\n    safe_name(name)",
            "a second lap after a reassignment": "safe_name(name)\nfor x in flag:\n    open(root / name)\n    name = files",
            "a guard joined by and": "if name not in ALLOWED and flag:\n    raise ValueError",
        }
        for case, body in unchecked.items():
            with self.subTest(case):
                self.assertTrue(self._flags(body + use))
        checked = {
            "both branches": "if flag:\n    safe_name(name)\nelse:\n    name = 'a'",
            "every case": "match flag:\n    case 1:\n        safe_name(name)\n    case _:\n        return",
            "the loop leaves only after it": "while True:\n    safe_name(name)\n    break",
            "the other branch exits": "if flag:\n    safe_name(name)\nelse:\n    sys.exit('no')",
            "handlers leave": "try:\n    safe_name(name)\nexcept ValueError:\n    return",
            "a with that swallows nothing": "with flag:\n    safe_name(name)",
            "a literal case": "match name:\n    case 'a' | 'b':\n        pass\n    case _:\n        raise ValueError",
            "a match compared with None": "if RE.fullmatch(name) is None:\n    raise ValueError",
            "a conditional value": "name = name if name in ALLOWED else 'a'",
        }
        for case, body in checked.items():
            with self.subTest(case):
                self.assertFalse(self._flags(body + use))

    def test_a_check_guards_the_rest_of_its_expression(self):
        for expr, flagged in (
            ("open(root / name) if name in ALLOWED else None", False),
            ("None if name in ALLOWED else open(root / name)", True),
            ("name in ALLOWED and open(root / name)", False),
            ("name in ALLOWED or open(root / name)", True),
            ("name not in ALLOWED or open(root / name)", False),
            ("[open(root / x) for x in files if x in ALLOWED]", False),
            ("[open(root / x) for x in files if x not in ALLOWED]", True),
        ):
            with self.subTest(expr):
                self.assertEqual(self._flags(expr), flagged)

    def test_a_comprehension_filter_checks_the_path_not_its_base(self):
        self.assertTrue(self._flags("[open(root / name) for p in files if is_within(name, p)]"))

    def test_a_loop_target_takes_only_its_own_element(self):
        for loop, flagged in (
            ("for i, x in enumerate(files)", True), ("for x, i in enumerate(files)", False),
            ("for i, x in zip(flag, files)", True), ("for x, i in zip(flag, files)", False),
            ("for x, i in (('a', files), ('b', files))", False), ("for x, i in (('a', 1), (name, 2))", True),
        ):
            with self.subTest(loop):
                self.assertEqual(self._flags(f"{loop}:\n    open(root / x)"), flagged)

    def test_a_collection_of_constants_stays_one_until_something_is_added(self):
        pick = "missing = [x for x in FILES if not x]\n{}for name in missing:\n    open(root / name)"
        self.assertFalse(self._flags(pick.format("")))
        self.assertTrue(self._flags(pick.format("missing.append(flag)\n")))
        self.assertTrue(self._flags("files = []\nflag(files)\nfor name in files:\n    open(root / name)"))

    def test_an_fstring_is_a_join_after_a_separator(self):
        for expr, flagged in (("f'{root}/{name}'", True), ("f'{root}{name}'", False), ("f'{name}.tmp'", False),
                              ("f'{root}/{safe_name(name)}'", False), ("f'{root / name}.tmp'", True)):
            with self.subTest(expr):
                self.assertEqual(self._flags(f"open({expr})"), flagged)
        # Text a function returns is a path only once something opens it.
        url = "def url_path(name):\n    return f'/api/{name}'\n"
        self.assertEqual(ipj.analyze_source(url), [])
        self.assertTrue(ipj.analyze_source(url + "def g(name):\n    open(url_path(name))\n"))

    def test_a_same_file_containment_helper_is_known_by_its_body(self):
        use = "def f(root, name):\n    p = root / name\n    {}\n    return p.read_text()\n"
        refuse, call = "if not ok(p, root):\n        raise ValueError", "ok(p, root)"
        inside = "p.resolve().is_relative_to(root)"
        for body, how, flagged in (
            (f"return {inside}", refuse, False),
            (f"return {inside}", call, True),  # its answer is not read
            (f"return {inside} or flag", refuse, True),
            (f"return not {inside}", refuse, True),
            (f"if {inside}:\n        return True\n    return False", refuse, False),
            (f"if not {inside}:\n        return True\n    return False", refuse, True),
            (f"if not {inside}:\n        raise ValueError", call, False),
            (f"if not {inside}:\n        log(p)", call, True),
            (f"p = clean(p)\n    return {inside}", refuse, True),  # not the caller's value any more
            ("return root.resolve().is_relative_to(ROOT)", refuse, True),  # checks the other argument
            ("return True", refuse, True),
        ):
            with self.subTest(body=body, how=how):
                self.assertEqual(bool(ipj.analyze_source(f"def ok(p, root):\n    {body}\n" + use.format(how))), flagged)
        other = "def ok(p, root):\n    return p.resolve().is_relative_to(root)\n"
        self.assertTrue(ipj.analyze_source(other + use.format(refuse.replace("ok(", "client.ok("))))

    def test_a_helper_sink_is_found_by_keyword_and_through_a_rename(self):
        for helper, call in (("def h(p):\n    p.read_text()\n", "h(p=root / name)"),
                             ("def h(*, p):\n    p.read_text()\n", "h(p=root / name)"),
                             ("def h(p, tmp):\n    tmp.replace(p)\n", "h(root / name, None)"),
                             ("def h(p, tmp):\n    tmp.rename(target=p)\n", "h(root / name, None)")):
            with self.subTest(helper):
                self.assertTrue(ipj.analyze_source(f"{helper}def f(root, name):\n    {call}\n"))

    def test_comprehension_return_follows_joined_aliases_tuples_and_sanitizers(self):
        alias = (
            "def list_paths(root, name, items):\n"
            "    joined = root / name\n"
            "    return [joined for _ in items]\n"
        )
        self.assertTrue(ipj.analyze_source(alias))
        nested_tuple = (
            "def list_paths(root, name, items):\n"
            "    joined = root / name\n"
            "    return [(joined, 'meta') for _ in items]\n"
        )
        self.assertTrue(ipj.analyze_source(nested_tuple))
        dict_comp = (
            "def map_paths(root, name, items):\n"
            "    joined = root / name\n"
            "    return {k: joined for k in items}\n"
        )
        self.assertTrue(ipj.analyze_source(dict_comp))
        sanitized = (
            "def list_paths(root, name, items):\n"
            "    return [safe_join(root, name) for _ in items]\n"
        )
        self.assertEqual(ipj.analyze_source(sanitized), [])

    def test_resolver_helper_drops_resolved_on_reassignment_from_chain(self):
        bad_resolver = (
            "def fake_resolve(p):\n"
            "    r = p.resolve()\n"
            "    r = p\n"
            "    return r\n"
            "def f(root, name):\n"
            "    p = root / name\n"
            "    r = fake_resolve(p)\n"
            "    if not r.is_relative_to(root):\n"
            "        raise ValueError\n"
            "    return p.read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(bad_resolver))
        good_resolver = (
            "def settled(p):\n"
            "    cur = p\n"
            "    for _ in range(3):\n"
            "        nxt = cur.resolve()\n"
            "        if nxt == cur:\n"
            "            return nxt\n"
            "        cur = nxt\n"
            "    return cur.resolve()\n"
            "def f(root, name):\n"
            "    p = root / name\n"
            "    r = settled(p)\n"
            "    if not r.is_relative_to(root):\n"
            "        raise ValueError\n"
            "    return p.read_text()\n"
        )
        self.assertEqual(ipj.analyze_source(good_resolver), [])

    def test_fullmatch_of_a_keyword_string_checks_it(self):
        for check in ("re.fullmatch(PAT, string=name)", "fullmatch(PAT, string=name)", "PAT.fullmatch(string=name)"):
            with self.subTest(check):
                src = f"def f(root, name):\n    if not {check}:\n        raise ValueError\n    (root / name).read_text()\n"
                self.assertEqual(ipj.analyze_source(src), [])

    def test_a_singleton_case_is_a_literal(self):
        for pattern in ("None", "True | False", "'a' | None"):
            with self.subTest(pattern):
                src = f"def f(root, name):\n    match name:\n        case {pattern}:\n            (root / name).read_text()\n"
                self.assertEqual(ipj.analyze_source(src), [])

    def test_inside_root_rejects_and_boolop(self):
        import ast

        and_expr = ast.parse("p == root and root in p.parents", mode="eval").body
        self.assertIsNone(ipj._inside_root(and_expr, {"p"}))
        or_expr = ast.parse("p == root or root in p.parents", mode="eval").body
        self.assertEqual(ipj._inside_root(or_expr, {"p"}), "p")

    def test_return_joined_unwraps_set_dict_and_starred(self):
        for ret in ("{p}", "{'k': p}", "{p: 1}", "[*p]", "(prefix, *p)", "{**p}"):
            with self.subTest(ret=ret):
                src = (
                    "def build_paths(root, name, prefix):\n"
                    "    p = root / name\n"
                    f"    return {ret}\n"
                )
                self.assertTrue(ipj.analyze_source(src))
        safe = (
            "def build_paths(root, name):\n"
            "    p = safe_join(root, name)\n"
            "    return {'k': p}\n"
        )
        self.assertEqual(ipj.analyze_source(safe), [])

    def test_resolver_helper_invalidates_rebound_parameter(self):
        rebound = (
            "def fake_resolver(p):\n"
            "    p = load()\n"
            "    return p.resolve()\n"
            "def f(root, name):\n"
            "    p = root / name\n"
            "    r = fake_resolver(p)\n"
            "    if not r.is_relative_to(root):\n"
            "        raise ValueError\n"
            "    return p.read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(rebound))
        branch_rebound = (
            "def maybe_fake(p, cond):\n"
            "    if cond:\n"
            "        p = load()\n"
            "    return p.resolve()\n"
            "def f(root, name, cond):\n"
            "    p = root / name\n"
            "    r = maybe_fake(p, cond)\n"
            "    if not r.is_relative_to(root):\n"
            "        raise ValueError\n"
            "    return p.read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(branch_rebound))
        deep_chain = (
            "def deep_resolver(p):\n"
            "    a = p\n"
            "    b = a\n"
            "    c = b\n"
            "    d = c\n"
            "    return d.resolve()\n"
            "def f(root, name):\n"
            "    p = root / name\n"
            "    r = deep_resolver(p)\n"
            "    if not r.is_relative_to(root):\n"
            "        raise ValueError\n"
            "    return p.read_text()\n"
        )
        self.assertEqual(ipj.analyze_source(deep_chain), [])

    def test_with_block_swallowed_exception_does_not_preserve_inner_guard(self):
        src = (
            "from contextlib import suppress\n"
            "def maybe_clean(name):\n"
            "    with suppress(Exception):\n"
            "        check()\n"
            "        name = safe_name(name)\n"
            "    return name\n"
        )
        fn = next(n for n in ipj.ast.parse(src).body if isinstance(n, ipj.ast.FunctionDef))
        self.assertIn("name", ipj._fn_passthru_vars(fn))

    def test_resolver_helper_unbinds_match_captures(self):
        src = (
            "def fake_resolver(p, val, cond):\n"
            "    p = p.resolve()\n"
            "    match val:\n"
            "        case p if cond:\n"
            "            raise ValueError\n"
            "    return p\n"
            "def f(root, name, val, cond):\n"
            "    p = root / name\n"
            "    r = fake_resolver(p, val, cond)\n"
            "    if not r.is_relative_to(root):\n"
            "        raise ValueError\n"
            "    return p.read_text()\n"
        )
        self.assertTrue(ipj.analyze_source(src))

    def test_checked_follows_multi_hop_resolve_links(self):
        src = (
            "def f(root, name):\n"
            "    r = root / name\n"
            "    p = r.resolve()\n"
            "    q = p.resolve()\n"
            "    if not q.is_relative_to(root):\n"
            "        raise ValueError\n"
            "    return r.read_text()\n"
        )
        self.assertEqual(ipj.analyze_source(src), [])

    def test_fstring_backslash_separator_is_recognised(self):
        src = (
            "def f(root, name):\n"
            "    p = f'{root}\\\\{name}'\n"
            "    return open(p).read()\n"
        )
        self.assertTrue(ipj.analyze_source(src))

    def test_merge_keeps_join_records_from_both_branches(self):
        src = (
            "def f(root, cond, name, slug):\n"
            "    if cond:\n"
            "        p = root / name\n"
            "    else:\n"
            "        p = root / slug\n"
            "    return p.read_text()\n"
        )
        findings = ipj.analyze_source(src)
        self.assertEqual([f.line for f in findings], [3, 5])
        self.assertIn("name", findings[0].detail)
        self.assertIn("slug", findings[1].detail)

    def test_analyze_source_clears_walk_cache_after_module(self):
        src = (
            "def f(root, name):\n"
            "    p = root / name\n"
            "    return p.read_text()\n"
        )
        ipj.analyze_source(src)
        self.assertEqual(ipj._walk_no_nested_defs.cache_info().currsize, 0)

    def test_fstring_formatted_separator_is_recognised(self):
        for expr in ("f'{root}{os.sep}{name}'", "f'{root}{os.path.sep}{name}'", "f'{root}{\"/\"}{name}'", "f'{root}{sep}{name}'"):
            src = (
                "import os\n"
                "def f(root, name, sep='/'):\n"
                f"    p = {expr}\n"
                "    return open(p).read()\n"
            )
            with self.subTest(expr=expr):
                self.assertTrue(ipj.analyze_source(src))

    def test_sink_parameter_propagation_reaches_fixpoint(self):
        src = (
            "def a(p):\n"
            "    return b(p)\n"
            "def b(p):\n"
            "    return c(p)\n"
            "def c(p):\n"
            "    return open(p).read()\n"
            "def entry(root, name):\n"
            "    return a(root / name)\n"
        )
        self.assertTrue(ipj.analyze_source(src))


if __name__ == "__main__":
    unittest.main()
