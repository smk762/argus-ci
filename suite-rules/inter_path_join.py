"""inter-path-join: data-originating values joined into filesystem paths across functions (ai-code-auditor#791).

``data-path-join`` (semgrep) only tracks taint inside one function, so a path or identifier passed in
as a parameter (``pack_id``, ``file_path``, ``rel``, ``changed``, ``tests``, ``repo``, ``session``)
or joined in one helper and opened in another goes unseen. This stdlib AST checker fills that gap:

* Tracks data-originating parameters, dict/attribute fields, and parsed data in statement order
  through assignments, loops, comprehensions, multi-step joins, and intra-module helpers:
  - taint-passthrough helpers (e.g. ``_rel(root, file_path)`` returning ``file_path``),
  - sink helpers (e.g. ``_defines(path, sym)`` reading ``path``, ``atomic_write_text(path, ...)``),
  - path-builder helpers returning an unchecked joined path (bare, tuple, list, or list comprehension).
* Recognises raising sanitizers (``safe_join``, ``safe_name``, ``safe_basename``, ``tree_file``,
  ``normalize_rel``, ``confine``, ``extract_tar``), strict rejecting guards in statement order
  (``if not RE.fullmatch(x): raise``, ``if x not in ALLOWED: raise``, ``if not is_within(...): return``,
  combined separator + parent-traversal refusal, resolved-parent mismatch), ``ALL_CAPS`` constant
  iterables, and ``os.walk`` entry names. On a path assigned from ``.resolve()``, ``if not p.is_relative_to(root):
  raise``, ``if root not in p.parents: raise`` and ``p.relative_to(root)`` count too.
* Does NOT treat ``Path(x).name`` / ``os.path.basename(x)`` or ``.resolve()`` alone as sanitizers
  (``Path("..").name == ".."``).
* Test files and ``scripts/`` (at any depth, matching ``data-path-join``) are skipped.

Silence one deliberate line with ``# nosemgrep: inter-path-join <reason>``.
"""
from __future__ import annotations

import ast
import copy
import os
import re
import sys
from collections.abc import Set
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_SKIP_DIRS = {"__pycache__", ".git"}

# Functions whose return value is guaranteed confined (or which raise on escape).
RAISING_SANITIZERS = frozenset({
    "safe_join", "safe_name", "safe_basename", "tree_file",
    "normalize_rel", "confine", "extract_tar",
})
# Boolean containment / safety predicates (only effective inside a dominating guard condition).
POSITIVE_SAFE_PREDICATES = frozenset({
    "is_within", "is_safe_name", "_in_repo", "inside", "is_relative_to",
})
POSITIVE_UNSAFE_PREDICATES = frozenset({
    "_has_parent_step", "_escapes",
})
ALL_SANITIZER_NAMES = RAISING_SANITIZERS | POSITIVE_SAFE_PREDICATES | POSITIVE_UNSAFE_PREDICATES

# Note: `is_symlink` and `resolve` alone are intentionally omitted (they are not FS reads/writes).
FS_METHODS = frozenset({
    "read_text", "read_bytes", "write_text", "write_bytes",
    "open", "unlink", "rmdir", "mkdir", "rename", "replace",
    "exists", "is_file", "is_dir", "stat", "lstat",
    "touch", "chmod", "iterdir", "glob", "rglob",
})
# Bare builtins / project write helpers that take a filesystem path.
BARE_FS_FUNCS = frozenset({
    "open", "atomic_write_text", "atomic_write_bytes", "write_atomic",
})
# Module-qualified filesystem functions (os.*, os.path.*, shutil.*) — never matches list.remove()!
MODULE_FS_FUNCS = frozenset({
    "open", "remove", "unlink", "rmdir", "mkdir", "makedirs",
    "rename", "replace", "rmtree", "copy", "copy2", "copyfile", "copytree", "move",
    "stat", "lstat", "exists", "isfile", "isdir", "listdir", "scandir",
})
FS_MODULES = frozenset({"os", "shutil", "path", "posixpath"})

DATA_PARAM_TOKENS = (
    "path", "paths", "file", "files", "rel", "subpath", "filename", "fname",
    "pack_id", "session_id", "task_id", "custom_id", "run_id", "cycle_id", "session",
    "repo", "slug", "member", "target", "test", "tests", "changed", "name",
)
NUMERIC_SUFFIXES = (
    "_count", "_len", "_length", "_size", "_num", "_total", "_bytes",
    "_ms", "_sec", "_secs", "_s", "_ratio", "_rate", "_pct", "_idx", "_index",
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
    "resolve", "absolute", "expanduser", "basename",
})
SAFE_TYPE_ANNOTATIONS = frozenset({"int", "float", "bool", "UUID", "datetime", "date", "timedelta"})
_ALL_CAPS = re.compile(r"^_?[A-Z][A-Z0-9_]+$")


@dataclass(frozen=True)
class Finding:
    line: int
    func: str
    detail: str


def _silence_re(rule_id: str) -> re.Pattern[str]:
    """Require explicitly naming *rule_id* (matches entrypoints.py / codeowners_stubs.py)."""
    return re.compile(rf"#\s*(?:nosemgrep|noqa):\s*(?:[\w.-]+\s*,\s*)*{re.escape(rule_id)}(?![\w.-])")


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


def _is_fs_method_call(node: ast.Call) -> bool:
    """True for `<path>.read_text()` and the like. `.replace(old, new)` is str.replace: Path.replace takes one argument."""
    return (isinstance(node.func, ast.Attribute) and node.func.attr in FS_METHODS
            and not (node.func.attr == "replace" and len(node.args) >= 2))


def _is_fs_func_call(node: ast.Call) -> bool:
    """True for bare filesystem functions (open, atomic_write_text) or os/os.path/shutil calls."""
    if isinstance(node.func, ast.Name):
        return node.func.id in BARE_FS_FUNCS or node.func.id in {"rmtree", "copytree", "copyfile", "unlink"}
    if isinstance(node.func, ast.Attribute) and node.func.attr in MODULE_FS_FUNCS:
        recv = node.func.value
        if isinstance(recv, ast.Name) and recv.id in FS_MODULES:
            return True
        if isinstance(recv, ast.Attribute) and recv.attr in FS_MODULES:
            return True
    return False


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


def _is_numeric_name(name: str) -> bool:
    low = name.lower().lstrip("_")
    return low in {"count", "total", "size", "length", "num", "n"} or low.endswith(NUMERIC_SUFFIXES)


def _is_data_name(name: str) -> bool:
    low = name.lower().lstrip("_")
    if low in SAFE_NAMES or low.endswith(("_dir", "_root", "_path_root", "_folder")) or _is_numeric_name(low):
        return False
    return any(low == tok or low.endswith("_" + tok) or low.startswith(tok + "_") for tok in DATA_PARAM_TOKENS)


def _is_data_param(arg: ast.arg) -> bool:
    if _annotation_name(arg.annotation) in SAFE_TYPE_ANNOTATIONS:
        return False
    return _is_data_name(arg.arg)


def _is_constant_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_is_constant_expr(el) for el in node.elts)
    if isinstance(node, ast.Dict):
        return all(
            (k is None or _is_constant_expr(k)) and _is_constant_expr(v)
            for k, v in zip(node.keys, node.values)
        )
    return False


def _is_constant_iterable(node: ast.AST, walk_vars: set[str], *, check_values: bool = False) -> bool:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(isinstance(el, ast.Constant) for el in node.elts)
    if isinstance(node, ast.Dict):
        if any(k is None for k in node.keys):
            return False
        if not all(isinstance(k, ast.Constant) for k in node.keys):
            return False
        if check_values and not all(_is_constant_expr(v) for v in node.values):
            return False
        return True
    if isinstance(node, ast.Name):
        return bool(_ALL_CAPS.match(node.id)) or node.id in walk_vars
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"items", "keys", "values"}:
        return _is_constant_iterable(
            node.func.value,
            walk_vars,
            check_values=check_values or node.func.attr in {"items", "values"},
        )
    if isinstance(node, ast.Call) and _call_name(node) in {"sorted", "enumerate", "reversed"} and node.args:
        return _is_constant_iterable(node.args[0], walk_vars, check_values=check_values)
    return False


def _is_direct_raising_sanitizer(node: ast.AST) -> bool:
    """True only when *node* itself is a raising sanitizer call (never walks into compound subexpressions)."""
    return isinstance(node, ast.Call) and _call_name(node) in RAISING_SANITIZERS


def _unwrap_path(node: ast.AST, *, unwrap_str: bool = True) -> ast.AST:
    """Unwrap `.parent`, `.parents[i]`, `.resolve()`, `.absolute()`, `.expanduser()`, `Path(x)`, and optionally `str(x)`."""
    while True:
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            node = node.value
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents":
            node = node.value.value
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"resolve", "absolute", "expanduser"}
            and not node.args
        ):
            node = node.func.value
        elif (
            isinstance(node, ast.Call)
            and _call_name(node) in ({"Path", "PurePath", "PurePosixPath"} | ({"str"} if unwrap_str else set()))
            and len(node.args) == 1
        ):
            node = node.args[0]
        else:
            return node


def _without_own_name(arg: ast.AST, receiver: ast.AST) -> ast.AST:
    """*arg* with *receiver*'s own `.name` / `.stem` / `.suffix` blanked: `p.with_name(p.name + ".tmp")` stays beside `p`."""
    own = ast.dump(receiver)

    class Blank(ast.NodeTransformer):
        def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
            if node.attr in {"name", "stem", "suffix"} and ast.dump(node.value) == own:
                return ast.copy_location(ast.Constant(""), node)
            return self.generic_visit(node)

    return Blank().visit(copy.deepcopy(arg))


def _walk_no_nested_defs(node: ast.AST) -> list[ast.AST]:
    """Iterative traversal of *node* that never descends into nested function/class definitions."""
    out: list[ast.AST] = []
    stack = [node]
    while stack:
        cur = stack.pop()
        out.append(cur)
        for child in ast.iter_child_nodes(cur):
            if child is not node and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            stack.append(child)
    return out


def _names_in(node: ast.AST) -> set[str]:
    return {n.id for n in _walk_no_nested_defs(node) if isinstance(n, ast.Name)}


def _body_exits(stmts: list[ast.stmt]) -> bool:
    return bool(stmts) and isinstance(stmts[-1], (ast.Raise, ast.Return, ast.Continue, ast.Break))


def _or_terms(expr: ast.AST) -> list[ast.AST]:
    """Split a top-level `A or B or C` into its disjuncts (every disjunct is guaranteed false after an exiting `if`)."""
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
        out: list[ast.AST] = []
        for v in expr.values:
            out.extend(_or_terms(v))
        return out
    return [expr]


def _and_terms(expr: ast.AST) -> list[ast.AST]:
    """Split a top-level `A and B` into its conjuncts (every conjunct is guaranteed true inside a positive `if`)."""
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.And):
        out: list[ast.AST] = []
        for v in expr.values:
            out.extend(_and_terms(v))
        return out
    return [expr]


def _is_resolved_path(node: ast.AST, resolved: Set[str] = frozenset()) -> str | None:
    """If *node* is `<var>.resolve()`, or a `<var>` in *resolved* (assigned from a `.resolve()`), return `<var>`."""
    if isinstance(node, ast.Name) and node.id in resolved:
        return node.id
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "resolve"
        and isinstance(node.func.value, ast.Name)
    ):
        return node.func.value.id
    return None


def _expr_key(node: ast.AST) -> str:
    return ast.dump(node, include_attributes=False)


_ALLOWLIST_NAME_RE = re.compile(
    r"^(?!(?:(?:DEN(?:Y|IED)|FORBID(?:DEN)?|REJECT(?:ED)?|BAN(?:NED)?|BLOCK(?:ED)?|EXCLUDE[DS]?|"
    r"NOT_(?:ALLOW|PERMITT)ED|DIS(?:ALLOW(?:ED)?|PERMIT(?:TED)?)|"
    r"UN(?:ALLOW(?:ED)?|PERMIT(?:TED)?|SAFE|TRUSTED|KNOWN))(?:LIST)?|BLACKLIST)(?:_|$))"
    r"[A-Z][A-Z0-9_]*$"
)


_UNTRUSTED_ATTR_BASES = frozenset({
    "request", "req", "user", "user_input", "payload", "body", "data",
    "args", "params", "query", "form", "headers", "cookies", "event",
    "msg", "message", "input", "client", "caller",
})


def _is_allowlist_attr(node: ast.Attribute) -> bool:
    if not _ALLOWLIST_NAME_RE.match(node.attr):
        return False
    cur: ast.AST = node.value
    while isinstance(cur, ast.Attribute):
        low = cur.attr.lower().lstrip("_")
        if low in _UNTRUSTED_ATTR_BASES or _is_data_name(cur.attr):
            return False
        cur = cur.value
    if not isinstance(cur, ast.Name):
        return False
    low = cur.id.lower().lstrip("_")
    return low not in _UNTRUSTED_ATTR_BASES and not _is_data_name(cur.id)


def _is_allowlist_elem(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return bool(_ALLOWLIST_NAME_RE.match(node.id))
    if isinstance(node, ast.Attribute):
        return _is_allowlist_attr(node)
    return False


def _is_allowlist_dir_ref(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if _is_trusted_dir(node, frozenset()):
        return True
    if isinstance(node, ast.Call) and _call_name(node) in {"Path", "PurePath", "PurePosixPath"} and len(node.args) == 1:
        return _is_allowlist_dir_ref(node.args[0])
    return False


def _is_allowlist_expr(node: ast.AST) -> bool:
    """True when *node* is an UPPER_CASE constant, static literal container, or static dir listing."""
    if isinstance(node, (ast.Set, ast.Tuple, ast.List)):
        return bool(node.elts) and all(_is_allowlist_elem(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return bool(node.keys) and all(
            k is not None and _is_allowlist_elem(k) and _is_allowlist_elem(v)
            for k, v in zip(node.keys, node.values, strict=True)
        )
    if isinstance(node, ast.Name):
        return bool(_ALLOWLIST_NAME_RE.match(node.id))
    if isinstance(node, ast.Attribute):
        return _is_allowlist_attr(node)
    if isinstance(node, ast.Call):
        cname = _call_name(node)
        if cname in {"frozenset", "set", "tuple"} and len(node.args) == 1:
            return _is_allowlist_expr(node.args[0])
        if cname == "listdir":
            return len(node.args) == 1 and _is_allowlist_dir_ref(node.args[0])
        if cname == "iterdir" and isinstance(node.func, ast.Attribute):
            return _is_allowlist_dir_ref(node.func.value)
        if cname in {"glob", "rglob"} and isinstance(node.func, ast.Attribute) and len(node.args) == 1:
            pat = node.args[0]
            if isinstance(pat, ast.Constant) and isinstance(pat.value, str) and ".." not in pat.value:
                return _is_allowlist_dir_ref(node.func.value)
    return False


def _outside_root(term: ast.AST, resolved: Set[str]) -> str | None:
    """The resolved `<var>` in `root not in <var>.parents`, alone or with `and <var> != root`."""
    parts = [(t.ops[0], t.left, t.comparators[0]) for t in _and_terms(term)
             if isinstance(t, ast.Compare) and len(t.ops) == 1]
    not_in = [
        (_is_resolved_path(right.value, resolved), _expr_key(left))
        for op, left, right in parts
        if isinstance(op, ast.NotIn) and isinstance(right, ast.Attribute) and right.attr == "parents"
    ]
    found = {v for v, _ in not_in if v is not None}
    roots = {r for _, r in not_in}
    if len(found) != 1 or len(roots) != 1:
        return None
    var = found.pop()
    root_key = roots.pop()
    others = [(op, left, right) for op, left, right in parts if not isinstance(op, ast.NotIn)]
    same = all(
        isinstance(op, ast.NotEq) and (
            (_is_resolved_path(left, resolved) == var and _expr_key(right) == root_key)
            or (_is_resolved_path(right, resolved) == var and _expr_key(left) == root_key)
        )
        for op, left, right in others
    )
    return var if same and len(parts) == len(_and_terms(term)) == len(others) + 1 else None


def _checked_arg(call: ast.Call) -> set[str]:
    """The variable a predicate call checks: the first argument of `is_safe_name(x, PATTERN)`, the last positional one
    of the others (`is_within(root, p)`, `_escapes(root, p)`), whose base says what `p` is held to, not that the base
    itself is safe."""
    arg = None
    if call.args:
        arg = call.args[0] if _call_name(call) == "is_safe_name" else call.args[-1]
    return {arg.id} if isinstance(arg, ast.Name) else set()


def _fullmatch_arg(call: ast.Call) -> set[str]:
    """The variable a `fullmatch` call checks: the second argument of `re.fullmatch(pat, x)` and of a bare
    `fullmatch(pat, x)`, else the first (`RE.fullmatch(x)`, or a bare `fullmatch(x)` bound from a compiled pattern)."""
    func = call.func
    from_re = isinstance(func, ast.Name) or (
        isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "re")
    arg = call.args[1] if from_re and len(call.args) >= 2 else call.args[0] if call.args else None
    return {arg.id} if isinstance(arg, ast.Name) else set()


def _is_trusted_dir(node: ast.AST, resolved: Set[str]) -> bool:
    """Whether *node* can be the root that `p.resolve().parent != <node>` holds `p` to: a directory by this rule's own
    naming (`root`, `jobs_dir`, `self.root`, `ROOT`), a local assigned from a `.resolve()`, `Path.cwd()`, or a constant
    subdirectory of one. A name that says it is data (`target`, `file_path`) is not, resolved or not."""
    node = _unwrap_path(node)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        fixed = isinstance(node.right, ast.Constant) or (
            isinstance(node.right, ast.Name) and bool(_ALL_CAPS.match(node.right.id)))
        return fixed and _is_trusted_dir(node.left, resolved)
    if isinstance(node, ast.Call):
        return _call_name(node) in {"cwd", "home"} and not node.args
    if not isinstance(node, (ast.Name, ast.Attribute)):
        return False
    name = node.id if isinstance(node, ast.Name) else node.attr
    low = name.lower().lstrip("_")
    if name != "__file__" and _is_data_name(name):
        return False
    if _ALL_CAPS.match(name) or name == "__file__" or low in SAFE_NAMES or low.endswith(("_dir", "_root", "_folder")):
        return True
    return isinstance(node, ast.Name) and name in resolved


def _vars_validated_by_positive_cond(test: ast.AST, resolved: Set[str] = frozenset()) -> set[str]:
    """Variables guaranteed safe inside the `if <test>:` body (e.g., `if is_within(root, p): ...`)."""
    out: set[str] = set()
    for term in _and_terms(test):
        if isinstance(term, ast.Call):
            cname = _call_name(term)
            if cname in {"is_within", "is_safe_name", "_in_repo", "inside"}:
                out |= _checked_arg(term)
            elif cname == "is_relative_to" and isinstance(term.func, ast.Attribute):
                v = _is_resolved_path(term.func.value, resolved)
                if v and term.args and _is_trusted_dir(term.args[0], resolved):
                    out.add(v)
    return out


def _vars_validated_by_rejecting_if(test: ast.AST, resolved: Set[str] = frozenset()) -> set[str]:
    """Variables guaranteed safe AFTER `if <test>: raise/return/continue/break`.

    Strictly inspects top-level `or` disjuncts so `if A and B: raise` never counts, polarity is respected,
    and checking only one of `'/'` or `'..'` is not enough by itself.
    """
    out: set[str] = set()
    full_sep_checked: set[str] = set()
    abs_checked: set[str] = set()
    dotdot_checked: set[str] = set()
    dot_prefix_checked: set[str] = set()

    for term in _or_terms(test):
        outside = _outside_root(term, resolved)
        if outside:
            out.add(outside)
            continue
        # 1. Negated safe check: `not RE.fullmatch(x)`, `not is_within(root, x)`, `not p.resolve().is_relative_to(root)`
        if isinstance(term, ast.UnaryOp) and isinstance(term.op, ast.Not) and isinstance(term.operand, ast.Call):
            call = term.operand
            cname = _call_name(call)
            if cname == "fullmatch":
                out |= _fullmatch_arg(call)
            elif cname in {"is_within", "is_safe_name", "_in_repo", "inside"}:
                out |= _checked_arg(call)
            elif cname == "is_relative_to" and isinstance(call.func, ast.Attribute):
                v = _is_resolved_path(call.func.value, resolved)
                if v and call.args and _is_trusted_dir(call.args[0], resolved):
                    out.add(v)
            continue

        # 2. Positive unsafe predicate: `_has_parent_step(x)`, `_escapes(root, x)`, `x.is_absolute()`
        if isinstance(term, ast.Call):
            cname = _call_name(term)
            if cname in POSITIVE_UNSAFE_PREDICATES:
                out |= _checked_arg(term)
            elif cname == "is_absolute" and isinstance(term.func, ast.Attribute):
                u = _unwrap_path(term.func.value)
                if isinstance(u, ast.Name):
                    abs_checked.add(u.id)
            continue

        # 3. Comparisons
        if isinstance(term, ast.Compare) and len(term.ops) == 1 and len(term.comparators) == 1:
            op = term.ops[0]
            left, right = term.left, term.comparators[0]
            # Allow-list: `x not in ALLOWED`
            if isinstance(op, ast.NotIn) and isinstance(left, ast.Name) and _is_allowlist_expr(right):
                out.add(left.id)
            # Separator / parent checks: `"/" in x`, `".." in x` (or `".." in Path(x).parts`)
            elif isinstance(op, ast.In) and isinstance(left, ast.Constant) and isinstance(left.value, str):
                is_parts = isinstance(right, ast.Attribute) and right.attr == "parts"
                target = _unwrap_path(right.value if is_parts else right)
                if isinstance(target, ast.Name):
                    if left.value == "/":  # in `.parts` only an absolute path has a "/" part; "a/b" has none
                        (abs_checked if is_parts else full_sep_checked).add(target.id)
                    elif left.value == "..":
                        dotdot_checked.add(target.id)
            # `os.path.basename(x) != x` or `Path(x).name != x` (guards `/` and `..` when combined with dotdot/startswith('.'))
            elif isinstance(op, ast.NotEq):
                for a, b in ((left, right), (right, left)):
                    if isinstance(a, ast.Call) and _call_name(a) == "basename" and a.args and isinstance(a.args[0], ast.Name) and isinstance(b, ast.Name) and a.args[0].id == b.id:
                        full_sep_checked.add(b.id)
                    if isinstance(a, ast.Attribute) and a.attr == "name" and isinstance(b, ast.Name):
                        u = _unwrap_path(a.value)
                        if isinstance(u, ast.Name) and u.id == b.id:
                            full_sep_checked.add(b.id)
                    # `p.resolve().parent != root`; held to another caller-supplied path, `p` is not confined
                    if isinstance(a, ast.Attribute) and a.attr == "parent" and _is_trusted_dir(b, resolved):
                        v = _is_resolved_path(a.value, resolved)
                        if v:
                            out.add(v)
            # `x.startswith(".")` combined with basename/slash check refuses `.` and `..`
            if isinstance(term, ast.Call):
                pass
        elif isinstance(term, ast.Call) and isinstance(term.func, ast.Attribute) and term.func.attr == "startswith":
            pass

    # Also detect `x.startswith(".")` in the `or` terms; it only counts when paired with a full separator check.
    for term in _or_terms(test):
        if (
            isinstance(term, ast.Call)
            and isinstance(term.func, ast.Attribute)
            and term.func.attr == "startswith"
            and isinstance(term.func.value, ast.Name)
            and term.args
            and isinstance(term.args[0], ast.Constant)
            and term.args[0].value == "."
        ):
            dot_prefix_checked.add(term.func.value.id)

    # Only clear variables where BOTH separator/absolute AND `..` traversal were rejected;
    # `startswith(".")` requires a full separator check (not `is_absolute()` alone).
    out |= (full_sep_checked | abs_checked) & dotdot_checked
    out |= full_sep_checked & dot_prefix_checked
    return out


def _expr_tainted(
    node: ast.AST,
    tainted: set[str],
    sanitized: set[str],
    passthru_fns: dict[str, set[int | str]],
    walk_vars: set[str],
) -> set[str]:
    if _is_direct_raising_sanitizer(node):
        return set()
    if isinstance(node, ast.Name):
        return {node.id} if (node.id in tainted and node.id not in sanitized) else set()
    if isinstance(node, ast.Attribute):
        if node.attr in {"parent", "name", "stem", "suffix"}:
            return _expr_tainted(node.value, tainted, sanitized, passthru_fns, walk_vars)
        if node.attr in DATA_ATTRS:
            return {ast.unparse(node)}
        return _expr_tainted(node.value, tainted, sanitized, passthru_fns, walk_vars)
    if isinstance(node, ast.Subscript):
        if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            if node.slice.value.lower() in DATA_KEYS:
                return {ast.unparse(node)}
        return _expr_tainted(node.value, tainted, sanitized, passthru_fns, walk_vars)
    if isinstance(node, ast.Starred):
        return _expr_tainted(node.value, tainted, sanitized, passthru_fns, walk_vars)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return {h for elt in node.elts for h in _expr_tainted(elt, tainted, sanitized, passthru_fns, walk_vars)}
    if isinstance(node, ast.Dict):
        hits: set[str] = set()
        for k, v in zip(node.keys, node.values):
            if k is not None:
                hits |= _expr_tainted(k, tainted, sanitized, passthru_fns, walk_vars)
            hits |= _expr_tainted(v, tainted, sanitized, passthru_fns, walk_vars)
        return hits
    if isinstance(node, ast.JoinedStr):
        hits = set()
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                hits |= _expr_tainted(v.value, tainted, sanitized, passthru_fns, walk_vars)
        return hits
    if isinstance(node, ast.BinOp) and (
        isinstance(node.op, (ast.Add, ast.Mod))
        or (isinstance(node.op, ast.Div) and not _looks_numeric_div(node))
    ):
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
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        inner_tainted = set(tainted)
        inner_sanitized = set(sanitized)
        for comp in node.generators:
            targets_here = {n.id for n in _walk_no_nested_defs(comp.target) if isinstance(n, ast.Name)}
            if not _is_constant_iterable(comp.iter, walk_vars) and _expr_tainted(
                comp.iter, inner_tainted, inner_sanitized, passthru_fns, walk_vars
            ):
                inner_tainted |= targets_here
                inner_sanitized -= targets_here
            else:
                inner_tainted -= targets_here
            for cond in comp.ifs:  # `{k: v for k in names if RE.fullmatch(k)}` keeps only checked names
                inner_sanitized |= _vars_validated_by_comp_if(cond)
        if isinstance(node, ast.DictComp):
            return (
                _expr_tainted(node.key, inner_tainted, inner_sanitized, passthru_fns, walk_vars)
                | _expr_tainted(node.value, inner_tainted, inner_sanitized, passthru_fns, walk_vars)
            )
        return _expr_tainted(node.elt, inner_tainted, inner_sanitized, passthru_fns, walk_vars)
    if isinstance(node, ast.Call):
        cname = _call_name(node)
        if cname in RAISING_SANITIZERS:
            return set()
        if isinstance(node.func, ast.Attribute) and cname in {"keys", "values", "items"} and not node.args:
            recv = node.func.value
            if isinstance(recv, ast.Dict):
                hits = set()
                for k, v in zip(recv.keys, recv.values):
                    if cname == "keys":
                        if k is not None:
                            hits |= _expr_tainted(k, tainted, sanitized, passthru_fns, walk_vars)
                        else:
                            hits |= _expr_tainted(v, tainted, sanitized, passthru_fns, walk_vars)
                    elif cname == "values":
                        hits |= _expr_tainted(v, tainted, sanitized, passthru_fns, walk_vars)
                    else:
                        if k is not None:
                            hits |= _expr_tainted(k, tainted, sanitized, passthru_fns, walk_vars)
                        hits |= _expr_tainted(v, tainted, sanitized, passthru_fns, walk_vars)
                return hits
            return _expr_tainted(recv, tainted, sanitized, passthru_fns, walk_vars)
        if cname in passthru_fns:
            hits = set()
            params = passthru_fns[cname]
            for idx in params:
                if isinstance(idx, int) and idx < len(node.args):
                    hits |= _expr_tainted(node.args[idx], tainted, sanitized, passthru_fns, walk_vars)
            for kw in node.keywords:
                if kw.arg is not None and kw.arg in params:
                    hits |= _expr_tainted(kw.value, tainted, sanitized, passthru_fns, walk_vars)
            return hits
        if cname in PASSTHRU_CALLS:
            hits = (
                _expr_tainted(node.func.value, tainted, sanitized, passthru_fns, walk_vars)
                if isinstance(node.func, ast.Attribute)
                else set()
            )
            for a in node.args:
                hits |= _expr_tainted(a, tainted, sanitized, passthru_fns, walk_vars)
            for kw in node.keywords:
                hits |= _expr_tainted(kw.value, tainted, sanitized, passthru_fns, walk_vars)
            return hits
        if cname == "get":
            key = node.args[0] if node.args else None
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and key.value.lower() in DATA_KEYS:
                return {ast.unparse(node)}  # also `get = d.get; get("filename")`
            if not isinstance(node.func, ast.Attribute) or _is_class_ref(key):
                return set()  # `session.get(Pack, pack_id)` looks a row up: the id is not what comes back
            # `d.get(key, default)` gives a value of `d` or the default; the key only picks which.
            sources = [node.func.value, *node.args[1:2], *(kw.value for kw in node.keywords if kw.arg == "default")]
            return {h for src in sources for h in _expr_tainted(src, tainted, sanitized, passthru_fns, walk_vars)}
        if cname in {"loads", "load", "safe_load"}:
            if node.args and all(isinstance(a, ast.Constant) for a in node.args) and not node.keywords:
                return set()
            return {f"{cname}(...)"}
    return set()


def _is_class_ref(node: ast.AST | None) -> bool:
    """Whether *node* is named like a class (`Pack`, `models.Pack`), not a constant or a variable."""
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""
    return name[:1].isupper() and not name.isupper()


def _looks_numeric_div(node: ast.BinOp) -> bool:
    if isinstance(node.left, ast.Constant) and isinstance(node.left.value, (int, float)):
        return True
    if isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float)):
        return True
    if isinstance(node.right, ast.Name) and _is_numeric_name(node.right.id):
        return True
    if isinstance(node.left, ast.Name) and _is_numeric_name(node.left.id):
        return True
    return False


def _join_tainted_rhs(
    node: ast.AST,
    tainted: set[str],
    sanitized: set[str],
    joined_vars: dict[str, tuple[int, set[str]]],
    passthru_fns: dict[str, set[int | str]],
    walk_vars: set[str],
) -> tuple[int, set[str]] | None:
    node = _unwrap_path(node)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if _looks_numeric_div(node):
            return None
        rhs = _expr_tainted(node.right, tainted, sanitized, passthru_fns, walk_vars)
        if rhs:
            return node.lineno, rhs
        # Multi-step join on an existing unchecked joined variable: `(repo_dir / "INDEX.json")`
        left_u = _unwrap_path(node.left)
        if isinstance(left_u, ast.Name) and left_u.id in joined_vars and left_u.id not in sanitized:
            return joined_vars[left_u.id]
        if isinstance(left_u, (ast.BinOp, ast.Call)):
            inner = _join_tainted_rhs(left_u, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
            if inner:
                return inner
    if isinstance(node, ast.Call):
        cname = _call_name(node)
        is_path_join = (
            cname == "join"
            and (
                (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "path")
                or (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in {"posixpath", "ntpath"})
            )
        )
        if is_path_join:
            for arg in node.args[1:]:
                rhs = _expr_tainted(arg, tainted, sanitized, passthru_fns, walk_vars)
                if rhs:
                    return node.lineno, rhs
            if node.args:
                a0 = _unwrap_path(node.args[0])
                if isinstance(a0, ast.Name) and a0.id in joined_vars and a0.id not in sanitized:
                    return joined_vars[a0.id]
                inner = _join_tainted_rhs(node.args[0], tainted, sanitized, joined_vars, passthru_fns, walk_vars)
                if inner:
                    return inner
        elif cname in {"joinpath", "with_name"}:
            for arg in node.args:
                if cname == "with_name" and isinstance(node.func, ast.Attribute):
                    arg = _without_own_name(arg, node.func.value)
                rhs = _expr_tainted(arg, tainted, sanitized, passthru_fns, walk_vars)
                if rhs:
                    return node.lineno, rhs
            if isinstance(node.func, ast.Attribute):
                ru = _unwrap_path(node.func.value)
                if isinstance(ru, ast.Name) and ru.id in joined_vars and ru.id not in sanitized:
                    return joined_vars[ru.id]
                inner = _join_tainted_rhs(node.func.value, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
                if inner:
                    return inner
        elif cname == "Path" and len(node.args) >= 2:
            for arg in node.args[1:]:
                rhs = _expr_tainted(arg, tainted, sanitized, passthru_fns, walk_vars)
                if rhs:
                    return node.lineno, rhs
            a0 = _unwrap_path(node.args[0])
            if isinstance(a0, ast.Name) and a0.id in joined_vars and a0.id not in sanitized:
                return joined_vars[a0.id]
            inner = _join_tainted_rhs(node.args[0], tainted, sanitized, joined_vars, passthru_fns, walk_vars)
            if inner:
                return inner
    return None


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


def _vars_validated_by_comp_if(cond: ast.AST, resolved: Set[str] = frozenset()) -> set[str]:
    """Variables guaranteed safe by a comprehension `if <cond>` filter (respecting polarity & conjunctions)."""
    out = _vars_validated_by_positive_cond(cond, resolved)
    for term in _and_terms(cond):
        if isinstance(term, ast.Call):
            cname = _call_name(term)
            if cname == "fullmatch":
                out |= _fullmatch_arg(term)
            elif cname in RAISING_SANITIZERS or (cname in POSITIVE_SAFE_PREDICATES and cname != "is_relative_to"):
                for a in term.args:
                    if isinstance(a, ast.Name):
                        out.add(a.id)
        elif isinstance(term, ast.UnaryOp) and isinstance(term.op, ast.Not) and isinstance(term.operand, ast.Call):
            call = term.operand
            if _call_name(call) in POSITIVE_UNSAFE_PREDICATES:
                for a in call.args:
                    if isinstance(a, ast.Name):
                        out.add(a.id)
    return out


_TRY_TYPES = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)


def _fn_uses_param_as_fs_sink(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, param_name: str, sink_fns: dict[str, set[int]]
) -> bool:
    def _expr_uses_sink(expr: ast.AST, aliases: set[str]) -> bool:
        for node in _walk_no_nested_defs(expr):
            if not isinstance(node, ast.Call):
                continue
            cname = _call_name(node)
            if cname in ALL_SANITIZER_NAMES:
                continue
            if _is_fs_method_call(node):
                recv = _unwrap_path(node.func.value, unwrap_str=False)
                if isinstance(recv, ast.Name) and recv.id in aliases:
                    return True
            if _is_fs_func_call(node):
                check_args = list(node.args[:2]) + [
                    kw.value for kw in node.keywords if kw.arg in {"file", "path", "src", "dst"}
                ]
                for a in check_args:
                    u = _unwrap_path(a)
                    if isinstance(u, ast.Name) and u.id in aliases:
                        return True
            elif cname in sink_fns:
                for idx in sink_fns[cname]:
                    if idx < len(node.args):
                        u = _unwrap_path(node.args[idx])
                        if isinstance(u, ast.Name) and u.id in aliases:
                            return True
        return False

    def _is_relative_to_check(expr: ast.AST, resolved: set[str]) -> str | None:
        if isinstance(expr, ast.Call) and _call_name(expr) == "relative_to" and isinstance(expr.func, ast.Attribute):
            if not any(kw.arg == "walk_up" for kw in expr.keywords):
                return _is_resolved_path(expr.func.value, resolved)
        return None

    def _scan_block(
        stmts: list[ast.stmt], validated: bool, aliases: set[str], resolved: set[str]
    ) -> tuple[bool, bool, set[str], set[str]]:
        """Return (found_sink, validated_after, aliases_after, resolved_after)."""
        aliases = set(aliases)
        resolved = set(resolved)
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                val = stmt.value
                if val is not None:
                    if not validated and _expr_uses_sink(val, aliases):
                        return True, validated, aliases, resolved
                    targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                    tnames = [t.id for t in targets if isinstance(t, ast.Name)]
                    if isinstance(val, ast.Call) and isinstance(val.func, ast.Attribute) and val.func.attr == "resolve":
                        resolved.update(tnames)
                    else:
                        resolved.difference_update(tnames)
                    if _is_direct_raising_sanitizer(val):
                        if any(isinstance(a, ast.Name) and a.id in aliases for a in val.args):
                            if any(n in aliases for n in tnames):
                                validated = True
                        aliases.difference_update(tnames)
                    else:
                        unwrapped = _unwrap_path(val)
                        if isinstance(unwrapped, ast.Name) and unwrapped.id in aliases:
                            aliases.update(tnames)
                        else:
                            aliases.difference_update(tnames)
                        if not validated and _is_relative_to_check(val, resolved) in aliases:
                            validated = True
                continue
            if isinstance(stmt, ast.AugAssign):
                if not validated and _expr_uses_sink(stmt.value, aliases):
                    return True, validated, aliases, resolved
                continue
            if isinstance(stmt, ast.Expr):
                val = stmt.value
                if isinstance(val, ast.Call) and _call_name(val) in RAISING_SANITIZERS:
                    if any(isinstance(a, ast.Name) and a.id in aliases for a in val.args):
                        validated = True
                        continue
                if not validated and _is_relative_to_check(val, resolved) in aliases:
                    validated = True
                    continue
                if not validated and _expr_uses_sink(val, aliases):
                    return True, validated, aliases, resolved
                continue
            if isinstance(stmt, ast.If):
                pos_guarded = _vars_validated_by_positive_cond(stmt.test, resolved)
                test_validated = validated or bool(pos_guarded & aliases)
                if not test_validated and _expr_uses_sink(stmt.test, aliases):
                    return True, validated, aliases, resolved
                found, _, b_aliases, b_res = _scan_block(stmt.body, test_validated, aliases, resolved)
                if found:
                    return True, validated, aliases, resolved
                body_exits = _body_exits(stmt.body)
                if stmt.orelse:
                    found, _, e_aliases, e_res = _scan_block(stmt.orelse, validated, aliases, resolved)
                    if found:
                        return True, validated, aliases, resolved
                    else_exits = _body_exits(stmt.orelse)
                    if not body_exits:
                        aliases |= b_aliases
                    if not else_exits:
                        aliases |= e_aliases
                    if body_exits and not else_exits:
                        resolved &= e_res
                    elif else_exits and not body_exits:
                        resolved &= b_res
                    elif not body_exits and not else_exits:
                        resolved &= b_res & e_res
                else:
                    if not body_exits:
                        aliases |= b_aliases
                        resolved &= b_res
                if body_exits and (_vars_validated_by_rejecting_if(stmt.test, resolved) & aliases):
                    validated = True
                continue
            if isinstance(stmt, _TRY_TYPES):
                found, body_val, body_aliases, body_resolved = _scan_block(stmt.body, validated, aliases, resolved)
                if found:
                    return True, validated, aliases, resolved
                aliases = aliases | body_aliases
                resolved &= body_resolved
                # The body's check may be what raised, so a handler and `finally` have only what held before the
                # `try`. `else` runs once the whole body has passed.
                for block, block_val, block_res in (
                    *((h.body, validated, resolved) for h in stmt.handlers),
                    (stmt.orelse, body_val, body_resolved),
                    (stmt.finalbody, validated, resolved),
                ):
                    found, _, _, _ = _scan_block(block, block_val, aliases, block_res)
                    if found:
                        return True, validated, aliases, resolved
                validated = validated or (body_val and all(_body_exits(h.body) for h in stmt.handlers))
                continue
            if hasattr(ast, "Match") and isinstance(stmt, ast.Match):
                if not validated and _expr_uses_sink(stmt.subject, aliases):
                    return True, validated, aliases, resolved
                for case in stmt.cases:
                    if case.guard is not None and not validated and _expr_uses_sink(case.guard, aliases):
                        return True, validated, aliases, resolved
                    found, _, c_aliases, _ = _scan_block(case.body, validated, aliases, resolved)
                    if found:
                        return True, validated, aliases, resolved
                    aliases |= c_aliases
                continue
            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                if not validated and _expr_uses_sink(stmt.iter, aliases):
                    return True, validated, aliases, resolved
                found, _, b_aliases, _ = _scan_block(stmt.body, validated, aliases, resolved)
                if found:
                    return True, validated, aliases, resolved
                aliases |= b_aliases
                found, _, e_aliases, _ = _scan_block(stmt.orelse, validated, aliases, resolved)
                if found:
                    return True, validated, aliases, resolved
                aliases |= e_aliases
                continue
            if isinstance(stmt, ast.While):
                if not validated and _expr_uses_sink(stmt.test, aliases):
                    return True, validated, aliases, resolved
                found, _, b_aliases, _ = _scan_block(stmt.body, validated, aliases, resolved)
                if found:
                    return True, validated, aliases, resolved
                aliases |= b_aliases
                found, _, e_aliases, _ = _scan_block(stmt.orelse, validated, aliases, resolved)
                if found:
                    return True, validated, aliases, resolved
                aliases |= e_aliases
                continue
            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    if not validated and _expr_uses_sink(item.context_expr, aliases):
                        return True, validated, aliases, resolved
                found, _, b_aliases, _ = _scan_block(stmt.body, validated, aliases, resolved)
                if found:
                    return True, validated, aliases, resolved
                aliases |= b_aliases
                continue
            if not validated:
                for child in ast.iter_child_nodes(stmt):
                    if isinstance(child, ast.expr) and _expr_uses_sink(child, aliases):
                        return True, validated, aliases, resolved
        return False, validated, aliases, resolved

    found, _, _, _ = _scan_block(fn.body, False, {param_name}, set())
    return found


def _fn_passthru_vars(fn: ast.FunctionDef | ast.AsyncFunctionDef,
                      passthru_fns: dict[str, set[int | str]] | None = None) -> set[str]:
    """Parameters *fn* can return unsanitized, as they are or through a helper in *passthru_fns* that returns
    its own (`return other(name)`).

    Guard state flows out of nested blocks: a name counts as guarded after a block only when every path
    that falls through it leaves the name guarded.
    """
    param_names = {a.arg for a in _all_args(fn)}
    out: set[str] = set()
    try_types = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    def _target_names(*targets: ast.AST | None) -> set[str]:
        return {n.id for t in targets if t is not None for n in ast.walk(t)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}

    def _walrus_names(*exprs: ast.AST | None) -> set[str]:
        """Names a `:=` in *exprs* binds to anything but a sanitizer's result."""
        return {n.target.id for e in exprs if e is not None for n in _walk_no_nested_defs(e)
                if isinstance(n, ast.NamedExpr) and not _is_direct_raising_sanitizer(n.value)}

    def _appends_plain_text(stmt: ast.AugAssign) -> bool:
        """`name += ".json"`: a constant with no separator adds no path step to a checked name."""
        text = stmt.value.value if isinstance(stmt.value, ast.Constant) else None
        return (isinstance(stmt.op, ast.Add) and isinstance(text, str)
                and not set(text) & set("/\\\0") and bool(text.strip(". ")))

    def _block_names(node: ast.AST) -> set[str]:
        """Names a `for` target, a `with ... as` target or a `case` pattern binds."""
        if isinstance(node, (ast.For, ast.AsyncFor)):
            return _target_names(node.target)
        if isinstance(node, (ast.With, ast.AsyncWith)):
            return _target_names(*(item.optional_vars for item in node.items))
        if isinstance(node, ast.match_case):
            found = {getattr(n, "name", None) or getattr(n, "rest", None) for n in ast.walk(node.pattern)}
            return {name for name in found if name}
        return set()

    def _split_targets(targets: list[ast.expr]) -> tuple[set[str], set[str]]:
        """Names bound to the whole value, and names an unpacking (`p, q = ...`) binds to a part of it."""
        whole = {t.id for t in targets if isinstance(t, ast.Name)}
        return whole, _target_names(*targets) - whole

    def _reassigned(stmts: list[ast.stmt]) -> tuple[set[str], set[str]]:
        """Names an assignment or a block's own binding anywhere in *stmts* leaves unguarded, and names one leaves unresolved."""
        unguarded: set[str] = set()
        unresolved: set[str] = set()
        for stmt in stmts:
            if isinstance(stmt, defs):
                continue
            for n in _walk_no_nested_defs(stmt):
                bound = _block_names(n)
                unguarded |= bound
                unresolved |= bound
                if isinstance(n, ast.NamedExpr):
                    unresolved.add(n.target.id)
                    unguarded |= set() if _is_direct_raising_sanitizer(n.value) else {n.target.id}
                    continue
                if isinstance(n, ast.AugAssign):
                    unresolved |= _target_names(n.target)
                    unguarded |= set() if _appends_plain_text(n) else _target_names(n.target)
                    continue
                if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
                    continue
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                tnames, unpacked = _split_targets(targets)
                unguarded |= unpacked
                unresolved |= unpacked
                val = n.value
                if not (isinstance(val, ast.Call) and isinstance(val.func, ast.Attribute) and val.func.attr == "resolve"):
                    unresolved.update(tnames)
                if not _is_direct_raising_sanitizer(val):
                    unguarded.update(tnames)
        return unguarded, unresolved

    def _merge(*states: tuple[set[str], set[str]] | None) -> tuple[set[str], set[str]] | None:
        """What holds on every path that falls through; None when none does."""
        live = [s for s in states if s is not None]
        if not live:
            return None
        return set.intersection(*(s[0] for s in live)), set.intersection(*(s[1] for s in live))

    def _walk(stmts: list[ast.stmt], guarded: set[str], resolved: set[str]) -> tuple[set[str], set[str]] | None:
        """Walk *stmts*; return the (guarded, resolved) state after them, or None when they return or raise."""
        guarded = set(guarded)
        resolved = set(resolved)
        for stmt in stmts:
            if isinstance(stmt, defs):
                continue
            walrus = _walrus_names(*(getattr(stmt, f, None) for f in ("value", "test", "subject")))
            guarded -= walrus
            resolved -= walrus
            if isinstance(stmt, ast.Return):
                val = stmt.value
                if val is not None and not _is_direct_raising_sanitizer(val):
                    forwarded = [val]
                    if isinstance(val, ast.Call) and (via := (passthru_fns or {}).get(_call_name(val))):
                        forwarded = [val.args[i] for i in via if isinstance(i, int) and i < len(val.args)]
                        forwarded += [kw.value for kw in val.keywords if kw.arg is not None and kw.arg in via]
                    out.update(a.id for a in forwarded
                               if isinstance(a, ast.Name) and a.id in param_names and a.id not in guarded)
                return None
            if isinstance(stmt, ast.Raise):
                return None
            if isinstance(stmt, ast.AugAssign):
                resolved -= _target_names(stmt.target)
                if not _appends_plain_text(stmt):
                    guarded -= _target_names(stmt.target)
                continue
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                val = stmt.value
                if val is not None:
                    tnames, unpacked = _split_targets(stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target])
                    guarded -= unpacked
                    resolved -= unpacked
                    if isinstance(val, ast.Call) and isinstance(val.func, ast.Attribute) and val.func.attr == "resolve":
                        resolved.update(tnames)
                    else:
                        resolved.difference_update(tnames)
                    if _is_direct_raising_sanitizer(val):
                        guarded.update(tnames)
                    else:
                        guarded.difference_update(tnames)
                continue
            if isinstance(stmt, ast.Expr):
                if isinstance(stmt.value, ast.Call) and _call_name(stmt.value) in {"safe_name", "safe_basename"}:
                    for a in stmt.value.args[:1]:
                        if isinstance(a, ast.Name):
                            guarded.add(a.id)
                continue
            if isinstance(stmt, ast.If):
                pos = _vars_validated_by_positive_cond(stmt.test, resolved)
                body_end = _walk(stmt.body, guarded | pos, resolved)
                rejected: set[str] = set()
                if _body_exits(stmt.body):
                    # `continue`/`break` leave the body too: the loop's own merge covers where they land.
                    body_end = None
                    rejected = _vars_validated_by_rejecting_if(stmt.test, resolved)
                merged = _merge(body_end, _walk(stmt.orelse, guarded | rejected, resolved))
                if merged is None:
                    return None
                guarded, resolved = merged
                continue
            if isinstance(stmt, try_types):
                handler_bodies = [s for h in stmt.handlers for s in h.body]
                # The body can raise after any statement, so a handler sees only what holds throughout it.
                unguarded, unresolved = _reassigned(stmt.body)
                body_end = _walk(stmt.body, guarded, resolved)
                ends = [_walk(stmt.orelse, *body_end) if body_end is not None else None]
                for h in stmt.handlers:
                    ends.append(_walk(h.body, guarded - unguarded, resolved - unresolved))
                # `finally` also runs on the way out of a return or a raise: check its returns for that path.
                unguarded, unresolved = _reassigned(stmt.body + handler_bodies + stmt.orelse)
                _walk(stmt.finalbody, guarded - unguarded, resolved - unresolved)
                merged = _merge(*ends)
                if merged is None:
                    return None
                merged = _walk(stmt.finalbody, *merged)
                if merged is None:
                    return None
                guarded, resolved = merged
                continue
            if hasattr(ast, "Match") and isinstance(stmt, ast.Match):
                # No case may match, so the state before the match is one of the paths.
                case_ends = []
                for case in stmt.cases:
                    bound = _block_names(case) | _walrus_names(case.guard)
                    case_ends.append(_walk(case.body, guarded - bound, resolved - bound))
                merged = _merge((guarded, resolved), *case_ends)
                assert merged is not None
                guarded, resolved = merged
                continue
            if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                # The body may run zero times, or again after a `continue`, and a `break` leaves it midway:
                # a guard added inside does not outlive the loop, and an unguarded reassignment anywhere
                # inside holds from its first statement on.
                unguarded, unresolved = _reassigned([stmt])
                guarded -= unguarded
                resolved -= unresolved
                _walk(stmt.body, guarded, resolved)
                merged = _merge((guarded, resolved), _walk(stmt.orelse, guarded, resolved))
                assert merged is not None
                guarded, resolved = merged
                continue
            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                unguarded, unresolved = _reassigned([stmt])
                bound = _block_names(stmt) | _walrus_names(*(item.context_expr for item in stmt.items))
                body_end = _walk(stmt.body, guarded - bound, resolved - bound)
                # A context manager may swallow the body's raise, so the code after it stays reachable.
                guarded, resolved = body_end if body_end is not None else (guarded - unguarded, resolved - unresolved)
        return guarded, resolved

    _walk(fn.body, set(), set())
    return out


def _fn_passthru_params(fn: ast.FunctionDef | ast.AsyncFunctionDef,
                        passthru_fns: dict[str, set[int | str]] | None = None) -> set[int]:
    pvars = _fn_passthru_vars(fn, passthru_fns)
    return {i for i, a in enumerate(_positional_args(fn)) if a.arg in pvars}


def _fn_passthru_kw_names(fn: ast.FunctionDef | ast.AsyncFunctionDef,
                          passthru_fns: dict[str, set[int | str]] | None = None) -> set[str]:
    pvars = _fn_passthru_vars(fn, passthru_fns)
    args = fn.args.args
    if args and not fn.args.posonlyargs and args[0].arg in {"self", "cls"}:
        args = args[1:]
    kw_args = args + fn.args.kwonlyargs
    return {a.arg for a in kw_args if a.arg in pvars}


def _return_joined(
    val: ast.AST,
    tainted: set[str],
    sanitized: set[str],
    joined_vars: dict[str, tuple[int, set[str]]],
    passthru_fns: dict[str, set[int | str]],
    walk_vars: set[str],
) -> tuple[int, set[str]] | None:
    if _is_direct_raising_sanitizer(val):
        return None
    jt = _join_tainted_rhs(val, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
    if jt:
        return jt
    if isinstance(val, ast.Name) and val.id in joined_vars and val.id not in sanitized:
        return joined_vars[val.id]
    if isinstance(val, (ast.Tuple, ast.List)):
        for el in val.elts:
            sub = _return_joined(el, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
            if sub:
                return sub
    if isinstance(val, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        inner_tainted = set(tainted)
        inner_sanitized = set(sanitized)
        inner_joined = dict(joined_vars)
        for comp in val.generators:
            targets_here = {n.id for n in _walk_no_nested_defs(comp.target) if isinstance(n, ast.Name)}
            if not _is_constant_iterable(comp.iter, walk_vars) and _expr_tainted(
                comp.iter, inner_tainted, inner_sanitized, passthru_fns, walk_vars
            ):
                inner_tainted |= targets_here
                inner_sanitized -= targets_here
            else:
                inner_tainted -= targets_here
            for name in targets_here:  # the target is a loop element now, not the outer join of that name
                inner_joined.pop(name, None)
            for cond in comp.ifs:
                validated = _vars_validated_by_comp_if(cond)
                if validated:
                    inner_tainted -= validated
                    inner_sanitized |= validated
        if isinstance(val, ast.DictComp):
            return (
                _join_tainted_rhs(val.key, inner_tainted, inner_sanitized, inner_joined, passthru_fns, walk_vars)
                or _join_tainted_rhs(val.value, inner_tainted, inner_sanitized, inner_joined, passthru_fns, walk_vars)
            )
        return _join_tainted_rhs(val.elt, inner_tainted, inner_sanitized, inner_joined, passthru_fns, walk_vars)
    return None


def _builder_key(call: ast.Call, current_class: str | None) -> tuple[str | None, str]:
    if isinstance(call.func, ast.Name):
        return (None, call.func.id)
    if isinstance(call.func, ast.Attribute):
        if isinstance(call.func.value, ast.Name):
            if call.func.value.id in {"self", "cls"}:
                return (current_class, call.func.attr)
            if call.func.value.id[:1].isupper():
                return (call.func.value.id, call.func.attr)
        return ("*", call.func.attr)
    return ("*", _call_name(call))


class _FnAnalyzer:
    """Statement-order, single-pass analyzer for one function (never descends into nested defs)."""

    def __init__(
        self,
        fn: ast.FunctionDef | ast.AsyncFunctionDef,
        passthru_fns: dict[str, set[int | str]],
        sink_fns: dict[str, set[int]],
        path_builders: dict[str, list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, int, set[str]]]],
        *,
        emit: bool,
        current_class: str | None = None,
    ) -> None:
        self.fn = fn
        self.passthru_fns = passthru_fns
        self.sink_fns = sink_fns
        self.path_builders = path_builders
        self.emit = emit
        self.current_class = current_class
        self.tainted: set[str] = {a.arg for a in _all_args(fn) if _is_data_param(a)}
        self.sanitized: set[str] = set()
        self.joined_vars: dict[str, tuple[int, set[str]]] = {}
        self.builder_vars: dict[str, tuple[str | None, str]] = {}
        self.walk_vars: set[str] = set()
        self.resolved: set[str] = set()  # names assigned from a `.resolve()`
        self.contained: set[str] = set()  # names a `p.relative_to(root)` held under a root
        self.returned_join: tuple[int, set[str]] | None = None
        self.findings: list[tuple[int, str]] = []
        self.builders_used: set[tuple[str | None, str]] = set()

    def run(self) -> None:
        self._exec_block(self.fn.body)

    def _exec_block(self, stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            self._exec_stmt(stmt)

    def _exec_stmt(self, stmt: ast.stmt) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            val = stmt.value
            if val is not None:
                self._note_relative_to(val)
                self._scan_expr(val)
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                self._handle_assign(targets, val)
            return
        if isinstance(stmt, ast.Expr):
            # Standalone `safe_name(x)` statement
            if isinstance(stmt.value, ast.Call) and _call_name(stmt.value) in {"safe_name", "safe_basename"}:
                for a in stmt.value.args[:1]:
                    if isinstance(a, ast.Name):
                        self.sanitized.add(a.id)
                        self.tainted.discard(a.id)
            self._note_relative_to(stmt.value)
            self._scan_expr(stmt.value)
            return
        if isinstance(stmt, ast.Return):
            if stmt.value is not None:
                self._scan_expr(stmt.value)
                ret = _return_joined(
                    stmt.value, self.tainted, self.sanitized, self.joined_vars, self.passthru_fns, self.walk_vars
                )
                if ret and self.returned_join is None:
                    self.returned_join = ret
            return
        if isinstance(stmt, ast.AugAssign):
            self._scan_expr(stmt.value)
            synth = ast.copy_location(ast.BinOp(left=stmt.target, op=stmt.op, right=stmt.value), stmt)
            self._handle_assign([stmt.target], synth)
            return
        if isinstance(stmt, ast.If):
            # If the condition itself contains both a sink and a positive guard (e.g. `if p.is_file() and inside(p):`),
            # recognise the positive guard before scanning the condition's calls.
            pos_guarded = _vars_validated_by_positive_cond(stmt.test, self.resolved)
            saved_san = set(self.sanitized)
            saved_contained = set(self.contained)
            resolved = set(self.resolved)
            added_by_pos = pos_guarded - saved_san
            if pos_guarded:
                self.sanitized |= pos_guarded
            self._scan_expr(stmt.test)
            self._exec_block(stmt.body)
            body_san = set(self.sanitized) - added_by_pos
            body_exits = _body_exits(stmt.body)
            if stmt.orelse:
                self.sanitized = set(saved_san)
                self.contained = set(saved_contained)
                self._exec_block(stmt.orelse)
                else_san = set(self.sanitized)
                else_exits = _body_exits(stmt.orelse)
                if body_exits and not else_exits:
                    self.sanitized = else_san
                elif else_exits and not body_exits:
                    self.sanitized = body_san
                elif not body_exits and not else_exits:
                    self.sanitized = body_san & else_san
                else:
                    self.sanitized = saved_san
            else:
                self.sanitized = saved_san if body_exits else (saved_san & body_san)
            self.contained &= self.sanitized
            self.resolved &= resolved
            # Dominating rejecting guard: `if <bad>: raise/return/continue/break` (with no falling-through else)
            if body_exits:
                validated = _vars_validated_by_rejecting_if(stmt.test, resolved)
                self.sanitized |= validated
                for v in validated:
                    self.tainted.discard(v)
                    self.joined_vars.pop(v, None)
            return
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            self._scan_expr(stmt.iter)
            # Detect `for dirpath, dirnames, filenames in os.walk(...)`
            if isinstance(stmt.iter, ast.Call) and _call_name(stmt.iter) == "walk":
                if isinstance(stmt.target, ast.Tuple) and len(stmt.target.elts) == 3:
                    for el in stmt.target.elts[1:]:
                        if isinstance(el, ast.Name):
                            self.walk_vars.add(el.id)
            elif not _is_constant_iterable(stmt.iter, self.walk_vars):
                iter_tainted = bool(
                    _expr_tainted(stmt.iter, self.tainted, self.sanitized, self.passthru_fns, self.walk_vars)
                )
                for n in _walk_no_nested_defs(stmt.target):
                    if isinstance(n, ast.Name) and (iter_tainted or _is_data_name(n.id)):
                        self.sanitized.discard(n.id)
                        self.tainted.add(n.id)
            self._exec_block(stmt.body)
            self._exec_block(stmt.orelse)
            return
        if isinstance(stmt, ast.While):
            self._scan_expr(stmt.test)
            self._exec_block(stmt.body)
            self._exec_block(stmt.orelse)
            return
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                self._scan_expr(item.context_expr)
            self._exec_block(stmt.body)
            return
        if isinstance(stmt, _TRY_TYPES):
            pre_sanitized, pre_tainted, pre_joined = set(self.sanitized), set(self.tainted), dict(self.joined_vars)
            self._exec_block(stmt.body)
            self._exec_block(stmt.orelse)  # runs only when the body finished, so it sees the body's checks
            body = (set(self.sanitized), set(self.tainted), dict(self.joined_vars), set(self.contained))
            # A check in the body proves nothing on a path an exception took out of it: `if not inside(p): raise`
            # under `except ValueError: pass` reaches the code after the try unchecked. A handler starts without
            # what the body validated, and one that falls through carries that state past the try.
            gained = body[0] - pre_sanitized
            fell_through = []
            for h in stmt.handlers:
                self.sanitized = body[0] - gained
                self.tainted = body[1] | (pre_tainted & gained)
                self.joined_vars = {**{k: v for k, v in pre_joined.items() if k in gained}, **body[2]}
                self.contained = body[3] - gained
                self._exec_block(h.body)
                if not _body_exits(h.body):
                    fell_through.append((self.sanitized, self.tainted, self.joined_vars, self.contained))
            self.sanitized, self.tainted, self.joined_vars, self.contained = body
            for sanitized, tainted, joined, contained in fell_through:
                self.sanitized &= sanitized
                self.tainted |= tainted
                self.joined_vars = {**joined, **self.joined_vars}
                self.contained &= contained
            self._exec_block(stmt.finalbody)
            return
        if hasattr(ast, "Match") and isinstance(stmt, ast.Match):
            self._scan_expr(stmt.subject)
            for case in stmt.cases:
                if case.guard is not None:
                    self._scan_expr(case.guard)
                self._exec_block(case.body)
            return
        # Other statements (Raise, Assert, AugAssign, etc.)
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.expr):
                self._scan_expr(child)

    def _note_relative_to(self, val: ast.AST) -> None:
        """`p.relative_to(root)` raises for a resolved `p` outside *root*."""
        if isinstance(val, ast.Call) and _call_name(val) == "relative_to" and isinstance(val.func, ast.Attribute):
            var = _is_resolved_path(val.func.value, self.resolved)
            if var and var not in self.sanitized and not any(kw.arg == "walk_up" for kw in val.keywords):
                self.sanitized.add(var)
                self.contained.add(var)

    def _handle_assign(self, targets: list[ast.AST], val: ast.AST) -> None:
        if (
            len(targets) == 1
            and isinstance(targets[0], (ast.Tuple, ast.List))
            and isinstance(val, (ast.Tuple, ast.List))
            and len(targets[0].elts) == len(val.elts)
            and not any(isinstance(e, ast.Starred) for e in (*targets[0].elts, *val.elts))
        ):
            for t_el, v_el in zip(targets[0].elts, val.elts):
                self._handle_assign([t_el], v_el)
            return
        names = [n.id for t in targets for n in _walk_no_nested_defs(t) if isinstance(n, ast.Name)]
        if not names:
            return
        if isinstance(val, ast.Call) and isinstance(val.func, ast.Attribute) and val.func.attr == "resolve":
            self.resolved.update(names)
        else:
            self.resolved.difference_update(names)
        if _is_direct_raising_sanitizer(val):
            for n in names:
                self.sanitized.add(n)
                self.tainted.discard(n)
                self.joined_vars.pop(n, None)
                self.builder_vars.pop(n, None)
            return
        if isinstance(val, ast.Call) and _call_name(val) in self.path_builders:
            key = _builder_key(val, self.current_class)
            for n in names:
                self.sanitized.discard(n)
                self.joined_vars.pop(n, None)
                self.builder_vars[n] = key
            return
        jt = _join_tainted_rhs(val, self.tainted, self.sanitized, self.joined_vars, self.passthru_fns, self.walk_vars)
        if jt:
            for n in names:
                self.sanitized.discard(n)
                self.builder_vars.pop(n, None)
                self.joined_vars[n] = jt
                self.tainted.add(n)
            return
        if _expr_tainted(val, self.tainted, self.sanitized, self.passthru_fns, self.walk_vars):
            for n in names:
                self.sanitized.discard(n)
                self.joined_vars.pop(n, None)
                self.builder_vars.pop(n, None)
                self.tainted.add(n)
            return
        # Named diff/patch containers derived from non-constant runtime sources (`changed = sorted(...)`)
        for n in names:
            if not _is_constant_expr(val) and n in {"changed", "applied", "rel_paths"}:
                self.sanitized.discard(n)
                self.joined_vars.pop(n, None)
                self.builder_vars.pop(n, None)
                self.tainted.add(n)
            else:
                self.tainted.discard(n)
                self.joined_vars.pop(n, None)
                self.builder_vars.pop(n, None)

    def _scan_expr(self, expr: ast.AST) -> None:
        if not self.emit:
            return
        self._visit_expr(expr)

    def _visit_expr(self, node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            saved_t = set(self.tainted)
            saved_s = set(self.sanitized)
            saved_j = dict(self.joined_vars)
            try:
                for comp in node.generators:
                    self._visit_expr(comp.iter)
                    targets_here = {n.id for n in _walk_no_nested_defs(comp.target) if isinstance(n, ast.Name)}
                    if not _is_constant_iterable(comp.iter, self.walk_vars) and _expr_tainted(
                        comp.iter, self.tainted, self.sanitized, self.passthru_fns, self.walk_vars
                    ):
                        self.tainted |= targets_here
                        self.sanitized -= targets_here
                    else:
                        self.tainted -= targets_here
                    for name in targets_here:  # the target is a loop element now, not the outer join of that name
                        self.joined_vars.pop(name, None)
                    for cond in comp.ifs:
                        validated = _vars_validated_by_comp_if(cond, self.resolved)
                        if validated:
                            self.tainted -= validated
                            self.sanitized |= validated
                        self._visit_expr(cond)
                if isinstance(node, ast.DictComp):
                    self._visit_expr(node.key)
                    self._visit_expr(node.value)
                else:
                    self._visit_expr(node.elt)
            finally:
                self.tainted = saved_t
                self.sanitized = saved_s
                self.joined_vars = saved_j
            return

        if isinstance(node, ast.Call):
            self._check_call(node)
        for child in ast.iter_child_nodes(node):
            self._visit_expr(child)

    def _check_call(self, node: ast.Call) -> None:
        cname = _call_name(node)
        if cname in ALL_SANITIZER_NAMES:
            return
        if _is_fs_method_call(node):
            # Do not unwrap `str(...)` here: `str(root / name).replace("\\", "/")` is str.replace, not Path.replace.
            recv = _unwrap_path(node.func.value, unwrap_str=False)
            if isinstance(recv, ast.Call) and _call_name(recv) == "str":
                return
            jt = _join_tainted_rhs(recv, self.tainted, self.sanitized, self.joined_vars, self.passthru_fns, self.walk_vars)
            if jt:
                self.findings.append((jt[0], f"unchecked join({', '.join(sorted(jt[1]))}) reaches .{cname}()"))
            elif isinstance(recv, ast.Name) and recv.id in self.joined_vars and recv.id not in self.sanitized:
                ln, why = self.joined_vars[recv.id]
                self.findings.append((ln, f"{recv.id}({', '.join(sorted(why))}) reaches .{cname}()"))
            elif isinstance(recv, ast.Call) and _call_name(recv) in self.path_builders:
                self.builders_used.add(_builder_key(recv, self.current_class))
            elif isinstance(recv, ast.Name) and recv.id in self.builder_vars:
                self.builders_used.add(self.builder_vars[recv.id])

        # Not `elif`: `os.unlink(p)` has the name of a Path method, but its path is the argument
        if _is_fs_func_call(node):
            args_to_check = list(node.args[:2]) + [
                kw.value for kw in node.keywords if kw.arg in {"file", "path", "src", "dst"}
            ]
            for raw_arg in args_to_check:
                self._check_sink_arg(raw_arg, cname)
        elif cname in self.sink_fns and node.args:
            for idx in self.sink_fns[cname]:
                if idx < len(node.args):
                    self._check_sink_arg(node.args[idx], cname)

    def _check_sink_arg(self, raw_arg: ast.AST, cname: str) -> None:
        arg = _unwrap_path(raw_arg)
        jt = _join_tainted_rhs(arg, self.tainted, self.sanitized, self.joined_vars, self.passthru_fns, self.walk_vars)
        if jt:
            self.findings.append((jt[0], f"unchecked join({', '.join(sorted(jt[1]))}) reaches {cname}()"))
        elif isinstance(arg, ast.Name) and arg.id in self.joined_vars and arg.id not in self.sanitized:
            ln, why = self.joined_vars[arg.id]
            self.findings.append((ln, f"{arg.id}({', '.join(sorted(why))}) reaches {cname}()"))
        elif isinstance(arg, ast.Call) and _call_name(arg) in self.path_builders:
            self.builders_used.add(_builder_key(arg, self.current_class))
        elif isinstance(arg, ast.Name) and arg.id in self.builder_vars:
            self.builders_used.add(self.builder_vars[arg.id])


def _collect_funcs(tree: ast.AST) -> list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, str | None]]:
    out: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, str | None]] = []

    def walk(node: ast.AST, cls: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                walk(child, child.name)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append((child, cls))
                walk(child, cls)
            else:
                walk(child, cls)

    walk(tree, None)
    return out


def analyze_source(src: str, filename: str = "<mem>", *, rule_id: str = "inter-path-join") -> list[Finding]:
    """Return findings for unchecked inter-function/data path joins in Python *src*."""
    try:
        tree = ast.parse(src, filename=filename)
    except (SyntaxError, ValueError):
        return []
    lines = src.splitlines()
    func_entries = _collect_funcs(tree)
    funcs = [fn for fn, _ in func_entries]
    fn_class = {fn: cls for fn, cls in func_entries}

    # Pass 1: taint-passthrough helpers (until no helper gains a parameter: one that returns another's result
    # is a passthrough once that one is, wherever it is defined) & sink-parameter helpers (2 rounds)
    passthru_fns: dict[str, set[int | str]] = {}
    grew = True
    while grew:
        grew = False
        for fn in funcs:
            pts: set[int | str] = {*_fn_passthru_params(fn, passthru_fns), *_fn_passthru_kw_names(fn, passthru_fns)}
            if not pts <= passthru_fns.get(fn.name, set()):
                passthru_fns.setdefault(fn.name, set()).update(pts)
                grew = True

    sink_fns: dict[str, set[int]] = {}
    for _ in range(2):
        for fn in funcs:
            pargs = _positional_args(fn)
            idxs = {i for i, a in enumerate(pargs) if _fn_uses_param_as_fs_sink(fn, a.arg, sink_fns)}
            if idxs:
                sink_fns.setdefault(fn.name, set()).update(idxs)

    # Pass 2: path-builder helpers returning unchecked joins (list per name so methods don't clobber each other)
    path_builders: dict[str, list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, int, set[str]]]] = {}
    for fn in funcs:
        a = _FnAnalyzer(fn, passthru_fns, sink_fns, {}, emit=False, current_class=fn_class.get(fn))
        a.run()
        if a.returned_join is not None:
            ln, why = a.returned_join
            path_builders.setdefault(fn.name, []).append((fn, ln, why))

    # Pass 3: collect all direct sink findings and all path-builder usages across the whole module
    findings: list[Finding] = []
    reported: set[tuple[int, str, str]] = set()
    builders_used_in_sink: set[tuple[str | None, str]] = set()

    def record(lineno: int, fn_name: str, detail: str) -> None:
        key = (lineno, fn_name, detail)
        if key not in reported and not _silenced(lines, rule_id, lineno):
            reported.add(key)
            findings.append(Finding(lineno, fn_name, detail))

    for fn in funcs:
        a = _FnAnalyzer(fn, passthru_fns, sink_fns, path_builders, emit=True, current_class=fn_class.get(fn))
        a.run()
        for ln, detail in a.findings:
            record(ln, fn.name, detail)
        builders_used_in_sink |= a.builders_used

    # Pass 4 (after every caller has been visited): emit findings for path-builder helpers
    for fn_name, entries in path_builders.items():
        name_hints_path = any(k in fn_name.lower() for k in ("path", "file", "dir", "worktree", "trace"))
        for fn, ln, why in entries:
            cls = fn_class.get(fn)
            if (
                name_hints_path
                or (cls, fn_name) in builders_used_in_sink
                or ("*", fn_name) in builders_used_in_sink
            ):
                record(ln, fn_name, f"returns unchecked join({', '.join(sorted(why))})")

    return sorted(findings, key=lambda f: f.line)


def _is_test_or_script(rel: PurePosixPath) -> bool:
    parts = rel.parts[:-1]
    name = rel.name
    if any(p in ("tests", "test", "scripts") for p in parts):
        return True
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


def _is_excluded(rel: PurePosixPath, excl: set[str]) -> bool:
    return any(part in excl for part in rel.parts[:-1]) or _is_test_or_script(rel)


def _selected_files(root: Path, paths: list[str], exclude: tuple[str, ...]) -> list[tuple[str, Path]]:
    root_res = root.resolve()
    excl = set(exclude) | _SKIP_DIRS
    if paths and not all(p.strip() in ("", ".") for p in paths):
        out: list[tuple[str, Path]] = []
        for raw in paths:
            p = (root_res / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
            try:
                rel_p = PurePosixPath(p.relative_to(root_res).as_posix())
            except ValueError:
                continue  # outside root (symlink or ..): never read
            if p.is_file() and p.suffix == ".py":
                if not _is_excluded(rel_p, excl):
                    out.append((rel_p.as_posix(), p))
            elif p.is_dir():
                if any(part in excl for part in rel_p.parts):
                    continue
                for dirpath, dirnames, filenames in os.walk(p):
                    dirnames[:] = [d for d in sorted(dirnames) if d not in excl and d != "scripts"]
                    for fn in sorted(filenames):
                        if not fn.endswith(".py"):
                            continue
                        fp = (Path(dirpath) / fn).resolve()
                        try:
                            frel = PurePosixPath(fp.relative_to(root_res).as_posix())
                        except ValueError:
                            continue
                        if not _is_excluded(frel, excl):
                            out.append((frel.as_posix(), fp))
        return sorted(set(out))

    out = []
    for dirpath, dirnames, filenames in os.walk(root_res):
        dirnames[:] = [d for d in sorted(dirnames) if d not in excl and d != "scripts"]
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            fp = (Path(dirpath) / fn).resolve()
            try:
                frel = PurePosixPath(fp.relative_to(root_res).as_posix())
            except ValueError:
                continue
            if not _is_excluded(frel, excl):
                out.append((frel.as_posix(), fp))
    return sorted(set(out))


def scan(root: Path, paths: list[str], exclude: tuple[str, ...], rule_id: str) -> list[tuple[str, int, str]]:
    """Hits as ``(relative path, line, detail)`` for unchecked cross-function/data path joins."""
    hits: list[tuple[str, int, str]] = []
    for rel, fp in _selected_files(root, paths, exclude):
        try:
            text = fp.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            hits.append((rel, 1, f"cannot read file ({type(exc).__name__}), so path joins were not checked"))
            continue
        try:
            found = analyze_source(text, rel, rule_id=rule_id)
        except RecursionError:  # an expression hundreds of terms deep, as in a generated file
            print(f"::warning::{rule_id}: {rel!r} is nested too deeply to read; this file was not checked", file=sys.stderr)
            continue
        hits.extend((rel, f.line, f"{f.func}: {f.detail}") for f in found)
    return hits
