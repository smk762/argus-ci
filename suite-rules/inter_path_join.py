"""inter-path-join: data-originating values joined into filesystem paths across functions (ai-code-auditor#791).

``data-path-join`` (semgrep) only tracks taint inside one function, so a path or identifier passed in
as a parameter (``pack_id``, ``file_path``, ``rel``, ``changed``, ``tests``, ``repo``, ``session``)
or joined in one helper and opened in another goes unseen. This stdlib AST checker fills that gap:

* Follows data-originating parameters (excluding safe types like ``int``/``bool``/``UUID`` and root
  names like ``root``/``base_dir``/``output_dir``), dict/attribute data fields, and parsed data through
  assignments, loops, comprehensions, and intra-module helpers:
  - taint-passthrough helpers (e.g. ``_rel(root, file_path)`` returning ``file_path``),
  - sink helpers (e.g. ``_defines(path, sym)`` reading ``path``, ``atomic_write_text(path, ...)``),
  - path-builder helpers returning an unchecked joined path (bare, tuple, list, or list comprehension).
* Recognises ``argus_cortex.fs`` (``safe_join``, ``safe_name``, ``safe_basename``, ``is_within``),
  repo wrappers (``tree_file``, ``normalize_rel``, ``confine``), basename extraction
  (``Path(x).name``, ``os.path.basename(x)``), rejecting validation guards (``fullmatch``/``match``,
  ``"/" in x``, ``".." in x``, ``basename(x) != x``, ``x not in ALLOWED``, containment checks),
  constant/``ALL_CAPS`` iterables, and ``os.walk`` entry names.
* Test files and ``scripts/`` (at any depth, matching ``data-path-join``) are skipped when walking a repo;
  explicitly named files (such as fixtures) are always checked.

Silence one deliberate line with ``# nosemgrep: inter-path-join <reason>``.
"""
from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_SKIP_DIRS = {"__pycache__", ".git"}

SANITIZER_CALLS = frozenset({
    "safe_join", "safe_name", "safe_basename", "is_within", "is_safe_name",
    "tree_file", "normalize_rel", "confine", "extract_tar",
    "is_relative_to", "commonpath", "_in_repo", "_escapes",
    "_contained_paths", "inside", "_has_parent_step",
})
# Note: `is_symlink` and `resolve` alone are intentionally omitted (they are often part of guards).
FS_METHODS = frozenset({
    "read_text", "read_bytes", "write_text", "write_bytes",
    "open", "unlink", "rmdir", "mkdir", "rename", "replace",
    "exists", "is_file", "is_dir", "stat", "lstat",
    "touch", "chmod", "iterdir", "glob", "rglob",
})
FS_FUNCS = frozenset({
    "open", "remove", "unlink", "rmdir", "mkdir", "makedirs",
    "rename", "replace", "rmtree", "copy", "copy2", "copyfile", "copytree", "move",
    "stat", "lstat", "exists", "isfile", "isdir", "listdir", "scandir",
    "atomic_write_text", "atomic_write_bytes", "write_atomic",
})
DATA_PARAM_TOKENS = (
    "path", "paths", "file", "files", "rel", "subpath", "filename", "fname",
    "pack_id", "session_id", "task_id", "custom_id", "run_id", "cycle_id", "session",
    "repo", "slug", "member", "target", "test", "tests", "changed", "name",
)
SAFE_NAMES = frozenset({
    "root", "base", "base_dir", "output_dir", "out", "out_dir", "dest",
    "repo_path", "repo_root", "checkout", "worktree", "tree", "dir",
    "directory", "cache_dir", "tmp_path", "mirror", "cwd", "parent", "folder",
    "self", "cls", "packs_dir", "eval_dir", "work", "candidate", "cdir",
    "venv_cache", "cfg", "config", "store", "db", "lock", "path_obj",
    "app_dir", "data_dir", "state_dir", "log_dir", "models_dir", "model_dir",
    "notes_dir", "reports_dir", "archive_dir", "stage_dir",
})
PATH_SAFE_ATTRS = frozenset({"name", "stem", "suffix"})
PATH_VAR_HINTS = frozenset({
    "path", "p", "fp", "f", "file", "target", "checkout", "src", "dst", "dest",
    "root", "tree", "mirror", "worktree", "candidate", "manifest", "archive",
    "out", "cache_path", "_cache_path", "script", "module", "yml", "yaml_path",
    "index_path", "log_path", "lock_path", "unit_path", "child", "entry_path",
    "src_path", "dst_path", "file_path", "img_path", "audio_path", "wav_path",
    "tmp", "tmp_path", "subdir", "parent", "base", "dir_path", "d", "py",
})
DATA_ATTRS = frozenset({
    "id", "file_path", "rel_path", "filename", "repo", "custom_id",
    "venv", "new_path", "pack_id", "session_id",
})
DATA_KEYS = frozenset({
    "path", "file", "file_path", "rel", "rel_path", "filename",
    "name", "repo", "id", "custom_id", "pack_id", "set",
})
PASSTHRU_CALLS = frozenset({
    "str", "strip", "lstrip", "rstrip", "lower", "upper", "replace",
    "removeprefix", "removesuffix", "format", "Path", "PurePath", "PurePosixPath",
    "sorted", "list", "set", "tuple", "iter", "reversed", "next", "pop",
})
SAFE_TYPE_ANNOTATIONS = frozenset({"int", "float", "bool", "UUID", "datetime", "date", "timedelta"})
_ALL_CAPS = re.compile(r"^_?[A-Z][A-Z0-9_]+$")


@dataclass(frozen=True)
class Finding:
    line: int
    func: str
    detail: str


def _silence_re(rule_id: str) -> re.Pattern[str]:
    return re.compile(rf"#\s*(?:nosemgrep|nosem|noqa)(?:\s*:\s*(?:[\w.-]+\s*,\s*)*{re.escape(rule_id)}\b|\s*$)")


def _silenced(lines: list[str], rule_id: str, lineno: int) -> bool:
    if not (1 <= lineno <= len(lines)):
        return False
    return bool(_silence_re(rule_id).search(lines[lineno - 1]))


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _annotation_name(ann: ast.AST | None) -> str:
    if ann is None:
        return ""
    if isinstance(ann, ast.Name):
        return ann.id
    if isinstance(ann, ast.Attribute):
        return ann.attr
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        return ann.value.strip()
    return ""


def _is_data_name(name: str) -> bool:
    low = name.lower().lstrip("_")
    if low in SAFE_NAMES or low.endswith(("_dir", "_root", "_path_root", "_folder")):
        return False
    return any(low == tok or low.endswith("_" + tok) or low.startswith(tok + "_") for tok in DATA_PARAM_TOKENS)


def _is_data_param(arg: ast.arg) -> bool:
    if _annotation_name(arg.annotation) in SAFE_TYPE_ANNOTATIONS:
        return False
    return _is_data_name(arg.arg)


def _is_constant_iterable(node: ast.AST, walk_vars: set[str]) -> bool:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(isinstance(el, ast.Constant) for el in node.elts)
    if isinstance(node, ast.Dict):
        return all(isinstance(k, ast.Constant) for k in node.keys if k is not None)
    if isinstance(node, ast.Name):
        return bool(_ALL_CAPS.match(node.id)) or node.id in walk_vars
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"items", "keys", "values"}:
        return _is_constant_iterable(node.func.value, walk_vars)
    if isinstance(node, ast.Call) and _call_name(node) in {"sorted", "enumerate", "reversed"} and node.args:
        return _is_constant_iterable(node.args[0], walk_vars)
    return False


def _uses_sanitizer(node: ast.AST) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Call) and _call_name(n) in SANITIZER_CALLS:
            return True
    return False


def _is_path_basename(node: ast.AST) -> bool:
    if isinstance(node, ast.Call) and _call_name(node) == "basename":
        return True
    if isinstance(node, ast.Attribute) and node.attr in PATH_SAFE_ATTRS:
        if isinstance(node.value, ast.Call) and _call_name(node.value) in {"Path", "PurePosixPath", "PurePath"}:
            return True
        if isinstance(node.value, ast.Name) and node.value.id.lower() in PATH_VAR_HINTS:
            return True
        if isinstance(node.value, ast.Attribute) and node.value.attr.lower() in PATH_VAR_HINTS:
            return True
    return False


def _unwrap_parent(node: ast.AST) -> ast.AST:
    while True:
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            node = node.value
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents":
            node = node.value.value
        elif isinstance(node, ast.Call) and _call_name(node) in {"str", "Path", "PurePath", "PurePosixPath"} and len(node.args) == 1:
            node = node.args[0]
        else:
            return node


def _names_in(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _body_exits(stmts: list[ast.stmt]) -> bool:
    return bool(stmts) and isinstance(stmts[-1], (ast.Raise, ast.Return, ast.Continue, ast.Break))


def _vars_validated_by_test(test: ast.AST) -> set[str]:
    out: set[str] = set()
    for n in ast.walk(test):
        if isinstance(n, ast.Call):
            cname = _call_name(n)
            if cname in {"fullmatch", "match"} and n.args:
                out |= _names_in(n.args[0])
            elif cname in SANITIZER_CALLS:
                for a in n.args:
                    out |= _names_in(a)
            elif cname in {"basename", "is_absolute"}:
                if n.args:
                    out |= _names_in(n.args[0])
                elif isinstance(n.func, ast.Attribute):
                    out |= _names_in(n.func.value)
        elif isinstance(n, ast.Compare):
            if any(isinstance(op, (ast.In, ast.NotIn)) for op in n.ops):
                if isinstance(n.left, ast.Constant) and isinstance(n.left.value, str) and n.left.value in {"/", "\\", ".."}:
                    for c in n.comparators:
                        out |= _names_in(c)
                elif isinstance(n.left, ast.Name) and any(isinstance(op, ast.NotIn) for op in n.ops):
                    out.add(n.left.id)
            if any(isinstance(op, (ast.NotEq, ast.Eq)) for op in n.ops):
                for side in (n.left, *n.comparators):
                    if isinstance(side, ast.Attribute) and side.attr == "parent":
                        if isinstance(side.value, ast.Call) and _call_name(side.value) == "resolve":
                            if isinstance(side.value.func, ast.Attribute):
                                out |= _names_in(side.value.func.value)
    return out


def _expr_tainted(
    node: ast.AST,
    tainted: set[str],
    sanitized: set[str],
    passthru_fns: dict[str, set[int]],
    walk_vars: set[str],
) -> set[str]:
    if _uses_sanitizer(node) or _is_path_basename(node):
        return set()
    if isinstance(node, ast.Name):
        return {node.id} if (node.id in tainted and node.id not in sanitized) else set()
    if isinstance(node, ast.Attribute):
        if node.attr == "parent":
            return _expr_tainted(node.value, tainted, sanitized, passthru_fns, walk_vars)
        if node.attr in DATA_ATTRS:
            return {ast.unparse(node)}
        if node.attr == "name":
            if isinstance(node.value, ast.Name) and node.value.id.lower() in {"repo", "entry", "item", "task", "pack", "seed", "r"}:
                return {ast.unparse(node)}
            return set()
        return _expr_tainted(node.value, tainted, sanitized, passthru_fns, walk_vars)
    if isinstance(node, ast.Subscript):
        if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            if node.slice.value.lower() in DATA_KEYS:
                return {ast.unparse(node)}
        return _expr_tainted(node.value, tainted, sanitized, passthru_fns, walk_vars)
    if isinstance(node, ast.JoinedStr):
        hits: set[str] = set()
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                hits |= _expr_tainted(v.value, tainted, sanitized, passthru_fns, walk_vars)
        return hits
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return (_expr_tainted(node.left, tainted, sanitized, passthru_fns, walk_vars)
                | _expr_tainted(node.right, tainted, sanitized, passthru_fns, walk_vars))
    if isinstance(node, ast.IfExp):
        return (_expr_tainted(node.body, tainted, sanitized, passthru_fns, walk_vars)
                | _expr_tainted(node.orelse, tainted, sanitized, passthru_fns, walk_vars))
    if isinstance(node, ast.BoolOp):
        hits = set()
        for v in node.values:
            hits |= _expr_tainted(v, tainted, sanitized, passthru_fns, walk_vars)
        return hits
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        inner_tainted = set(tainted)
        for comp in node.generators:
            if not _is_constant_iterable(comp.iter, walk_vars) and _expr_tainted(
                comp.iter, inner_tainted, sanitized, passthru_fns, walk_vars
            ):
                for n in ast.walk(comp.target):
                    if isinstance(n, ast.Name):
                        inner_tainted.add(n.id)
        return _expr_tainted(node.elt, inner_tainted, sanitized, passthru_fns, walk_vars)
    if isinstance(node, ast.Call):
        cname = _call_name(node)
        if cname in SANITIZER_CALLS:
            return set()
        if cname in passthru_fns:
            hits = set()
            for idx in passthru_fns[cname]:
                if idx < len(node.args):
                    hits |= _expr_tainted(node.args[idx], tainted, sanitized, passthru_fns, walk_vars)
            return hits
        if cname in PASSTHRU_CALLS:
            hits = (
                _expr_tainted(node.func.value, tainted, sanitized, passthru_fns, walk_vars)
                if isinstance(node.func, ast.Attribute)
                else set()
            )
            for a in node.args[:1]:
                hits |= _expr_tainted(a, tainted, sanitized, passthru_fns, walk_vars)
            return hits
        if cname == "get" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            if node.args[0].value.lower() in DATA_KEYS:
                return {ast.unparse(node)}
        if cname in {"loads", "load", "safe_load"}:
            return {f"{cname}(...)"}
    return set()


def _join_tainted_rhs(
    node: ast.AST,
    tainted: set[str],
    sanitized: set[str],
    passthru_fns: dict[str, set[int]],
    walk_vars: set[str],
) -> tuple[int, set[str]] | None:
    node = _unwrap_parent(node)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        rhs = _expr_tainted(node.right, tainted, sanitized, passthru_fns, walk_vars)
        if rhs:
            return node.lineno, rhs
        if isinstance(node.left, ast.BinOp) and isinstance(node.left.op, ast.Div):
            return _join_tainted_rhs(node.left, tainted, sanitized, passthru_fns, walk_vars)
    if isinstance(node, ast.Call):
        cname = _call_name(node)
        if (
            cname == "join"
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Attribute)
            and node.func.value.attr == "path"
        ):
            for arg in node.args[1:]:
                rhs = _expr_tainted(arg, tainted, sanitized, passthru_fns, walk_vars)
                if rhs:
                    return node.lineno, rhs
        elif cname in {"joinpath", "with_name"}:
            for arg in node.args:
                rhs = _expr_tainted(arg, tainted, sanitized, passthru_fns, walk_vars)
                if rhs:
                    return node.lineno, rhs
        elif cname == "Path" and len(node.args) >= 2:
            for arg in node.args[1:]:
                rhs = _expr_tainted(arg, tainted, sanitized, passthru_fns, walk_vars)
                if rhs:
                    return node.lineno, rhs
    return None


def _is_guarded_in_fn(fn: ast.AST, var: str) -> bool:
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and _call_name(n) in SANITIZER_CALLS:
            if any(isinstance(sub, ast.Name) and sub.id == var for sub in ast.walk(n)):
                return True
        if isinstance(n, ast.If) and _body_exits(n.body) and var in _vars_validated_by_test(n.test):
            return True
    return False


def _all_args(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
    args = fn.args.posonlyargs + fn.args.args
    if args and args[0].arg in {"self", "cls"}:
        return args[1:] + fn.args.kwonlyargs
    return args + fn.args.kwonlyargs


def _positional_args(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
    args = fn.args.posonlyargs + fn.args.args
    if args and args[0].arg in {"self", "cls"}:
        return args[1:]
    return args


def _fn_uses_param_as_fs_sink(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, param_name: str, sink_fns: dict[str, set[int]]
) -> bool:
    if _is_guarded_in_fn(fn, param_name):
        return False
    aliases = {param_name}
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            if _uses_sanitizer(node.value):
                continue
            unwrapped = _unwrap_parent(node.value)
            if isinstance(unwrapped, ast.Name) and unwrapped.id in aliases:
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        aliases.add(t.id)
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        cname = _call_name(node)
        if cname in SANITIZER_CALLS:
            continue
        if cname in FS_METHODS and isinstance(node.func, ast.Attribute):
            recv = _unwrap_parent(node.func.value)
            if isinstance(recv, ast.Name) and recv.id in aliases:
                return True
        elif cname in FS_FUNCS and node.args:
            for a in node.args[:2]:
                u = _unwrap_parent(a)
                if isinstance(u, ast.Name) and u.id in aliases:
                    return True
        elif cname in sink_fns:
            for idx in sink_fns[cname]:
                if idx < len(node.args):
                    u = _unwrap_parent(node.args[idx])
                    if isinstance(u, ast.Name) and u.id in aliases:
                        return True
    return False


def _fn_passthru_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[int]:
    pargs = _positional_args(fn)
    by_name = {a.arg: i for i, a in enumerate(pargs)}
    out: set[int] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Return) and node.value is not None:
            if _uses_sanitizer(node.value):
                continue
            if isinstance(node.value, ast.Name) and node.value.id in by_name:
                if not _is_guarded_in_fn(fn, node.value.id):
                    out.add(by_name[node.value.id])
    return out


def _collect_fn_state(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    passthru_fns: dict[str, set[int]],
    path_builders: dict[str, tuple[int, set[str]]],
) -> tuple[set[str], set[str], dict[str, tuple[int, set[str]]], dict[str, str], set[str]]:
    tainted: set[str] = set()
    sanitized: set[str] = set()
    walk_vars: set[str] = set()

    for arg in _all_args(fn):
        if _is_data_param(arg):
            tainted.add(arg.arg)

    for node in ast.walk(fn):
        if isinstance(node, ast.For) and isinstance(node.iter, ast.Call) and _call_name(node.iter) == "walk":
            if isinstance(node.target, ast.Tuple) and len(node.target.elts) == 3:
                for el in node.target.elts[1:]:
                    if isinstance(el, ast.Name):
                        walk_vars.add(el.id)

    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and _call_name(node) in {"safe_name", "safe_basename"}:
            for a in node.args[:1]:
                if isinstance(a, ast.Name):
                    sanitized.add(a.id)
        elif isinstance(node, ast.If) and _body_exits(node.body):
            sanitized |= _vars_validated_by_test(node.test)

    joined_vars: dict[str, tuple[int, set[str]]] = {}
    builder_vars: dict[str, str] = {}

    for _ in range(2):
        for node in ast.walk(fn):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                val = node.value
                if val is None:
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if _uses_sanitizer(val) or _is_path_basename(val):
                    for t in targets:
                        if isinstance(t, ast.Name):
                            sanitized.add(t.id)
                            tainted.discard(t.id)
                    continue
                if isinstance(val, ast.Call) and _call_name(val) in path_builders:
                    for t in targets:
                        if isinstance(t, ast.Name):
                            builder_vars[t.id] = _call_name(val)
                    continue
                jt = _join_tainted_rhs(val, tainted, sanitized, passthru_fns, walk_vars)
                if jt:
                    for t in targets:
                        if isinstance(t, ast.Name):
                            joined_vars[t.id] = jt
                elif _expr_tainted(val, tainted, sanitized, passthru_fns, walk_vars):
                    for t in targets:
                        if isinstance(t, ast.Name):
                            tainted.add(t.id)
                else:
                    for t in targets:
                        if isinstance(t, ast.Name) and t.id in {"changed", "applied", "rel_paths"}:
                            tainted.add(t.id)
            elif isinstance(node, ast.For):
                if _is_constant_iterable(node.iter, walk_vars):
                    continue
                iter_tainted = bool(_expr_tainted(node.iter, tainted, sanitized, passthru_fns, walk_vars))
                if isinstance(node.target, ast.Name):
                    if (iter_tainted or _is_data_name(node.target.id)) and node.target.id not in sanitized:
                        tainted.add(node.target.id)
                elif isinstance(node.target, ast.Tuple):
                    for el in node.target.elts:
                        if isinstance(el, ast.Name) and (iter_tainted or _is_data_name(el.id)) and el.id not in sanitized:
                            tainted.add(el.id)
    return tainted, sanitized, joined_vars, builder_vars, walk_vars


def _return_joined(
    val: ast.AST,
    fn: ast.AST,
    tainted: set[str],
    sanitized: set[str],
    passthru_fns: dict[str, set[int]],
    joined_vars: dict[str, tuple[int, set[str]]],
    walk_vars: set[str],
) -> tuple[int, set[str]] | None:
    if _uses_sanitizer(val):
        return None
    jt = _join_tainted_rhs(val, tainted, sanitized, passthru_fns, walk_vars)
    if jt:
        return jt
    if isinstance(val, ast.Name) and val.id in joined_vars and not _is_guarded_in_fn(fn, val.id):
        return joined_vars[val.id]
    if isinstance(val, (ast.Tuple, ast.List)):
        for el in val.elts:
            sub = _return_joined(el, fn, tainted, sanitized, passthru_fns, joined_vars, walk_vars)
            if sub:
                return sub
    if isinstance(val, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        for comp in val.generators:
            for cond in comp.ifs:
                if _uses_sanitizer(cond):
                    return None
        inner_tainted = set(tainted)
        for comp in val.generators:
            if not _is_constant_iterable(comp.iter, walk_vars) and _expr_tainted(
                comp.iter, inner_tainted, sanitized, passthru_fns, walk_vars
            ):
                for n in ast.walk(comp.target):
                    if isinstance(n, ast.Name):
                        inner_tainted.add(n.id)
        return _join_tainted_rhs(val.elt, inner_tainted, sanitized, passthru_fns, walk_vars)
    return None


class _SinkVisitor(ast.NodeVisitor):
    """Single-pass O(N) AST visitor for one function body, handling nested comprehensions linearly."""

    def __init__(
        self,
        fn: ast.FunctionDef | ast.AsyncFunctionDef,
        tainted: set[str],
        sanitized: set[str],
        joined_vars: dict[str, tuple[int, set[str]]],
        builder_vars: dict[str, str],
        passthru_fns: dict[str, set[int]],
        sink_fns: dict[str, set[int]],
        path_builders: dict[str, tuple[int, set[str]]],
        walk_vars: set[str],
        record: object,
        builders_used_in_sink: set[str],
    ) -> None:
        self.fn = fn
        self.tainted = tainted
        self.sanitized = sanitized
        self.joined_vars = joined_vars
        self.builder_vars = builder_vars
        self.passthru_fns = passthru_fns
        self.sink_fns = sink_fns
        self.path_builders = path_builders
        self.walk_vars = walk_vars
        self.record = record
        self.builders_used_in_sink = builders_used_in_sink

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if node is self.fn:
            self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        if node is self.fn:
            self.generic_visit(node)

    def _visit_comp(self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp) -> None:
        saved = self.tainted
        comp_tainted = set(saved)
        for comp in node.generators:
            if not _is_constant_iterable(comp.iter, self.walk_vars) and _expr_tainted(
                comp.iter, comp_tainted, self.sanitized, self.passthru_fns, self.walk_vars
            ):
                for n in ast.walk(comp.target):
                    if isinstance(n, ast.Name):
                        comp_tainted.add(n.id)
            for cond in comp.ifs:
                if _uses_sanitizer(cond):
                    return
        self.tainted = comp_tainted
        try:
            self.generic_visit(node)
        finally:
            self.tainted = saved

    visit_ListComp = _visit_comp
    visit_SetComp = _visit_comp
    visit_DictComp = _visit_comp
    visit_GeneratorExp = _visit_comp

    def visit_Call(self, node: ast.Call) -> None:
        cname = _call_name(node)
        if cname not in SANITIZER_CALLS:
            if cname in FS_METHODS and isinstance(node.func, ast.Attribute):
                recv = _unwrap_parent(node.func.value)
                jt = _join_tainted_rhs(recv, self.tainted, self.sanitized, self.passthru_fns, self.walk_vars)
                if jt:
                    self.record(jt[0], f"unchecked join({', '.join(sorted(jt[1]))}) reaches .{cname}()")  # type: ignore[operator]
                elif isinstance(recv, ast.Name) and recv.id in self.joined_vars and not _is_guarded_in_fn(self.fn, recv.id):
                    ln, why = self.joined_vars[recv.id]
                    self.record(ln, f"{recv.id}({', '.join(sorted(why))}) reaches .{cname}()")  # type: ignore[operator]
                elif isinstance(recv, ast.Call) and _call_name(recv) in self.path_builders:
                    self.builders_used_in_sink.add(_call_name(recv))
                elif isinstance(recv, ast.Name) and recv.id in self.builder_vars:
                    self.builders_used_in_sink.add(self.builder_vars[recv.id])
            elif (cname in FS_FUNCS or cname in self.sink_fns) and node.args:
                idxs = (
                    range(min(2, len(node.args)))
                    if cname in FS_FUNCS
                    else [i for i in self.sink_fns[cname] if i < len(node.args)]
                )
                for idx in idxs:
                    arg = _unwrap_parent(node.args[idx])
                    jt = _join_tainted_rhs(arg, self.tainted, self.sanitized, self.passthru_fns, self.walk_vars)
                    if jt:
                        self.record(jt[0], f"unchecked join({', '.join(sorted(jt[1]))}) reaches {cname}()")  # type: ignore[operator]
                    elif isinstance(arg, ast.Name) and arg.id in self.joined_vars and not _is_guarded_in_fn(self.fn, arg.id):
                        ln, why = self.joined_vars[arg.id]
                        self.record(ln, f"{arg.id}({', '.join(sorted(why))}) reaches {cname}()")  # type: ignore[operator]
                    elif isinstance(arg, ast.Call) and _call_name(arg) in self.path_builders:
                        self.builders_used_in_sink.add(_call_name(arg))
                    elif isinstance(arg, ast.Name) and arg.id in self.builder_vars:
                        self.builders_used_in_sink.add(self.builder_vars[arg.id])
        self.generic_visit(node)


def analyze_source(src: str, filename: str = "<mem>", *, rule_id: str = "inter-path-join") -> list[Finding]:
    """Return findings for unchecked inter-function/data path joins in Python *src*."""
    try:
        tree = ast.parse(src, filename=filename)
    except SyntaxError:
        return []
    lines = src.splitlines()
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    passthru_fns: dict[str, set[int]] = {}
    for fn in funcs:
        pts = _fn_passthru_params(fn)
        if pts:
            passthru_fns[fn.name] = pts

    sink_fns: dict[str, set[int]] = {}
    for _ in range(2):
        for fn in funcs:
            pargs = _positional_args(fn)
            idxs = {i for i, a in enumerate(pargs) if _fn_uses_param_as_fs_sink(fn, a.arg, sink_fns)}
            if idxs:
                sink_fns[fn.name] = idxs

    path_builders: dict[str, tuple[int, set[str]]] = {}
    for fn in funcs:
        tainted, sanitized, joined_vars, _, walk_vars = _collect_fn_state(fn, passthru_fns, {})
        for node in ast.walk(fn):
            if isinstance(node, ast.Return) and node.value is not None:
                ret = _return_joined(node.value, fn, tainted, sanitized, passthru_fns, joined_vars, walk_vars)
                if ret:
                    path_builders[fn.name] = ret

    findings: list[Finding] = []
    reported: set[int] = set()
    builders_used_in_sink: set[str] = set()

    for fn in funcs:
        tainted, sanitized, joined_vars, builder_vars, walk_vars = _collect_fn_state(fn, passthru_fns, path_builders)

        def record(lineno: int, detail: str, fn_name: str = fn.name) -> None:
            if lineno not in reported and not _silenced(lines, rule_id, lineno):
                reported.add(lineno)
                findings.append(Finding(lineno, fn_name, detail))

        visitor = _SinkVisitor(
            fn, tainted, sanitized, joined_vars, builder_vars, passthru_fns, sink_fns,
            path_builders, walk_vars, record, builders_used_in_sink,
        )
        visitor.visit(fn)

        if fn.name in path_builders:
            ln, why = path_builders[fn.name]
            if fn.name in builders_used_in_sink or any(
                k in fn.name.lower() for k in ("path", "file", "dir", "worktree", "trace")
            ):
                record(ln, f"returns unchecked join({', '.join(sorted(why))})")

    return sorted(findings, key=lambda f: f.line)


def _is_test_or_script(rel: PurePosixPath) -> bool:
    parts = rel.parts[:-1]
    name = rel.name
    if any(p in ("tests", "test", "scripts") for p in parts):
        return True
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


def _selected_files(root: Path, paths: list[str], exclude: tuple[str, ...]) -> list[tuple[str, Path]]:
    excl = set(exclude) | _SKIP_DIRS
    if paths and not all(p.strip() in ("", ".") for p in paths):
        out: list[tuple[str, Path]] = []
        for raw in paths:
            p = (root / raw).resolve() if not Path(raw).is_absolute() else Path(raw)
            if p.is_file() and p.suffix == ".py":
                rel = os.path.relpath(p, root)
                out.append((PurePosixPath(Path(rel)).as_posix(), p))
            elif p.is_dir():
                for dirpath, dirnames, filenames in os.walk(p):
                    dirnames[:] = [d for d in sorted(dirnames) if d not in excl]
                    for fn in sorted(filenames):
                        if not fn.endswith(".py"):
                            continue
                        fp = Path(dirpath) / fn
                        rel_p = PurePosixPath(Path(os.path.relpath(fp, root)))
                        if not _is_test_or_script(rel_p):
                            out.append((rel_p.as_posix(), fp))
        return sorted(set(out))

    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in excl and d != "scripts"]
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            fp = Path(dirpath) / fn
            rel_p = PurePosixPath(Path(os.path.relpath(fp, root)))
            if not _is_test_or_script(rel_p):
                out.append((rel_p.as_posix(), fp))
    return out


def scan(root: Path, paths: list[str], exclude: tuple[str, ...], rule_id: str) -> list[tuple[str, int, str]]:
    """Hits as ``(relative path, line, detail)`` for unchecked cross-function/data path joins."""
    hits: list[tuple[str, int, str]] = []
    for rel, fp in _selected_files(root, paths, exclude):
        try:
            text = fp.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        for f in analyze_source(text, rel, rule_id=rule_id):
            hits.append((rel, f.line, f"{f.func}: {f.detail}"))
    return hits
