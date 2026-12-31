"""inter-path-join: data-originating values joined into filesystem paths across functions (ai-code-auditor#791).

``data-path-join`` (semgrep) only tracks taint inside one function, so a path or identifier passed in
as a parameter (``pack_id``, ``file_path``, ``rel``, ``changed``, ``tests``, ``repo``, ``session``)
or joined in one helper and opened in another goes unseen. This stdlib AST checker fills that gap:

* Tracks data-originating parameters, dict/attribute fields, and parsed data in statement order
  through assignments, loops, comprehensions, multi-step joins, and intra-module helpers:
  - taint-passthrough helpers (e.g. ``_rel(root, file_path)`` returning ``file_path``),
  - sink helpers (e.g. ``_defines(path, sym)`` reading ``path``, ``atomic_write_text(path, ...)``),
  - path-builder helpers returning an unchecked joined path (bare, tuple, list, or list comprehension).
* Keeps one state per path (`if`, `match`, `try`, loops, `with suppress`): a value is safe after a branch only when
  every path that falls through it checked it.
* Recognises raising sanitizers (``safe_join``, ``safe_name``, ``safe_basename``, ``tree_file``,
  ``normalize_rel``, ``confine``, ``extract_tar``), strict rejecting guards in statement order
  (``if not RE.fullmatch(x): raise``, ``if x not in ALLOWED: raise``, ``if not is_within(...): return``,
  combined separator + parent-traversal refusal, resolved-parent mismatch), ``ALL_CAPS`` constant
  iterables, and ``os.walk`` entry names. On a path assigned from ``.resolve()``, ``if not p.is_relative_to(root):
  raise``, ``if root not in p.parents: raise`` and ``p.relative_to(root)`` count too. The same checks count the other
  way up (``if name in ALLOWED:``, ``p.read_text() if is_within(root, p) else ""``), and so does a same-file helper
  whose body resolves its parameter and answers, or raises, by containment.
* Does NOT treat ``Path(x).name`` / ``os.path.basename(x)`` or ``.resolve()`` alone as sanitizers
  (``Path("..").name == ".."``).
* Test files and ``scripts/`` (at any depth, matching ``data-path-join``) are skipped.

Silence one deliberate line with ``# nosemgrep: inter-path-join <reason>``.
"""
from __future__ import annotations

import ast
import copy
import functools
import os
import re
import sys
from collections.abc import Callable, Set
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
    "resolve", "absolute", "expanduser", "basename", "with_suffix", "enumerate",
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


def _is_fixed_collection(node: ast.AST, fixed: set[str]) -> bool:
    """A collection of constants, or one picked from such: `[n for n in MODEL_FILES if not (d / n).is_file()]`."""
    if isinstance(node, (ast.ListComp, ast.SetComp)) and len(node.generators) == 1:
        comp = node.generators[0]
        return (isinstance(node.elt, ast.Name) and isinstance(comp.target, ast.Name) and node.elt.id == comp.target.id
                and _is_fixed_collection(comp.iter, fixed))
    if isinstance(node, ast.Call) and _call_name(node) in {"sorted", "list", "tuple", "set"} and len(node.args) == 1:
        return _is_fixed_collection(node.args[0], fixed)
    # An empty one is there to be filled, and a dict's values can be read as well as its keys.
    empty = not (getattr(node, "elts", True) and getattr(node, "keys", True))
    return not empty and _is_constant_iterable(node, fixed, check_values=True)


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


@functools.lru_cache(maxsize=16384)  # each function is walked once per question asked of it
def _walk_no_nested_defs(node: ast.AST) -> tuple[ast.AST, ...]:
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
    return tuple(out)


def _names_in(node: ast.AST) -> set[str]:
    return {n.id for n in _walk_no_nested_defs(node) if isinstance(n, ast.Name)}


def _stored_names(target: ast.AST) -> set[str]:
    """The names an assignment to *target* rebinds: not `d` or `k` in `d[k] = ...`."""
    return {n.id for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}


def _is_process_exit(node: ast.AST) -> bool:
    """`sys.exit(...)` or `os._exit(...)`: nothing after it runs."""
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"exit", "_exit"}
            and isinstance(node.func.value, ast.Name) and node.func.value.id in {"sys", "os"})


def _body_exits(stmts: list[ast.stmt]) -> bool:
    return bool(stmts) and isinstance(stmts[-1], (ast.Raise, ast.Return, ast.Continue, ast.Break))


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
    `fullmatch(pat, x)`, else the first (`RE.fullmatch(x)`, or a bare `fullmatch(x)` bound from a compiled pattern).
    `string=x` names it in any of these."""
    func = call.func
    from_re = isinstance(func, ast.Name) or (
        isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "re")
    arg = next((kw.value for kw in call.keywords if kw.arg == "string"), None)
    if arg is None:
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


@dataclass(frozen=True)
class _Check:
    """A same-file helper that holds one of its parameters under a root: a `bool` one answers whether it is inside (it
    counts where the answer is known to be true), a raising one returns only when it is."""
    index: int | None  # None for a keyword-only parameter
    name: str
    boolean: bool


class _Helpers(dict[str, set[int | str]]):
    """What a module's own helpers do: name -> the parameters it returns unsanitized (positions and keyword names),
    plus its containment checks and the helpers that only resolve their argument, both recognised by body."""

    def __init__(self) -> None:
        super().__init__()
        self.checks: dict[str, _Check] = {}
        self.resolvers: set[str] = set()


def _own_check(call: ast.Call, checks: dict[str, _Check] | None) -> _Check | None:
    """The same-file containment helper *call* runs, if any: `other.check(p)` is some other object's method."""
    if isinstance(call.func, ast.Attribute) and not (
            isinstance(call.func.value, ast.Name) and call.func.value.id in {"self", "cls"}):
        return None
    return (checks or {}).get(_call_name(call))


def _checks_of(helpers: dict[str, set[int | str]] | None) -> dict[str, _Check]:
    return helpers.checks if isinstance(helpers, _Helpers) else {}


def _resolve_source(node: ast.AST, helpers: dict[str, set[int | str]] | None = None) -> tuple[bool, str | None]:
    """Whether *node* is `<x>.resolve()` or a call to a same-file resolver, and `<x>` when that is a plain variable."""
    if not isinstance(node, ast.Call):
        return False, None
    if isinstance(node.func, ast.Attribute) and node.func.attr == "resolve":
        src = _unwrap_path(node.func.value)
    elif isinstance(helpers, _Helpers) and _call_name(node) in helpers.resolvers and node.args:
        src = _unwrap_path(node.args[0])
    else:
        return False, None
    return True, src.id if isinstance(src, ast.Name) else None


def _helper_checked_arg(call: ast.Call, check: _Check) -> set[str]:
    """The variable a call to a same-file containment helper checks."""
    arg = next((kw.value for kw in call.keywords if kw.arg == check.name), None)
    if arg is None and check.index is not None and check.index < len(call.args):
        arg = call.args[check.index]
    return {arg.id} if isinstance(arg, ast.Name) else set()


_NEGATED = {ast.In: ast.NotIn, ast.Eq: ast.NotEq}


def _inside_root(expr: ast.BoolOp, resolved: Set[str]) -> str | None:
    """The resolved `<var>` in `<var> == root or root in <var>.parents`: the negation of what `_outside_root` reads."""
    if not isinstance(expr.op, ast.Or):
        return None
    values: list[ast.expr] = []
    for v in expr.values:
        if not (isinstance(v, ast.Compare) and len(v.ops) == 1 and type(v.ops[0]) in _NEGATED):
            return None
        values.append(ast.Compare(left=v.left, ops=[_NEGATED[type(v.ops[0])]()], comparators=v.comparators))
    return _outside_root(ast.BoolOp(op=ast.And(), values=values), resolved)


def _validated_when(
    test: ast.AST, truth: bool, resolved: Set[str] = frozenset(), checks: dict[str, _Check] | None = None
) -> set[str]:
    """Variables known safe on the path where *test* came out *truth*.

    `A and B` being true gives what both give, and being false only what either alone would (and the other way round for
    `or`), so `if A and B: raise` proves nothing that `A` alone does not. A separator check needs its `..` half:
    refusing only one of them leaves the other way out.
    """
    out: set[str] = set()
    full_sep: set[str] = set()  # no "/" in it
    not_abs: set[str] = set()
    no_dotdot: set[str] = set()
    no_dot_prefix: set[str] = set()

    def note(expr: ast.AST, truth: bool) -> None:
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            note(expr.operand, not truth)
        elif isinstance(expr, ast.NamedExpr):
            note(expr.value, truth)
        elif isinstance(expr, ast.BoolOp):
            if isinstance(expr.op, ast.And) == truth:
                for v in expr.values:
                    note(v, truth)
                return
            var = _inside_root(expr, resolved) if truth else _outside_root(expr, resolved)
            if var:
                out.add(var)
            else:
                out.update(set.intersection(*(_validated_when(v, truth, resolved, checks) for v in expr.values)))
        elif isinstance(expr, ast.Call):
            note_call(expr, truth)
        elif isinstance(expr, ast.Compare) and len(expr.ops) == 1:
            note_compare(expr.left, expr.ops[0], expr.comparators[0], truth)

    def note_call(call: ast.Call, truth: bool) -> None:
        cname = _call_name(call)
        check = _own_check(call, checks)
        if cname in RAISING_SANITIZERS:  # `tree_file(tree, f)` as a filter
            if truth:
                out.update(a.id for a in call.args if isinstance(a, ast.Name))
        elif check is not None:
            if truth or not check.boolean:
                out.update(_helper_checked_arg(call, check))
        elif cname in POSITIVE_UNSAFE_PREDICATES:
            if not truth:
                out.update(_checked_arg(call))
        elif cname == "is_absolute" and isinstance(call.func, ast.Attribute):
            u = _unwrap_path(call.func.value)
            if not truth and isinstance(u, ast.Name):
                not_abs.add(u.id)
        elif cname == "startswith" and isinstance(call.func, ast.Attribute):
            if (not truth and isinstance(call.func.value, ast.Name) and call.args
                    and isinstance(call.args[0], ast.Constant) and call.args[0].value == "."):
                no_dot_prefix.add(call.func.value.id)
        elif not truth:
            return
        elif cname == "fullmatch":
            out.update(_fullmatch_arg(call))
        elif cname == "is_relative_to" and isinstance(call.func, ast.Attribute):
            v = _is_resolved_path(call.func.value, resolved)
            if v and call.args and _is_trusted_dir(call.args[0], resolved):
                out.add(v)
        elif cname in POSITIVE_SAFE_PREDICATES:
            out.update(_checked_arg(call))

    def note_compare(left: ast.AST, op: ast.cmpop, right: ast.AST, truth: bool) -> None:
        if isinstance(op, (ast.Is, ast.IsNot)):  # `RE.fullmatch(x) is None`
            if isinstance(right, ast.Constant) and right.value is None and isinstance(op, ast.IsNot) == truth:
                note(left, True)
            return
        if isinstance(op, (ast.In, ast.NotIn)):
            member = isinstance(op, ast.In) == truth
            if isinstance(right, ast.Attribute) and right.attr == "parents":
                v = _is_resolved_path(right.value, resolved)
                if member and v:
                    out.add(v)
            elif member:  # allow-list: `x in ALLOWED`
                if isinstance(left, ast.Name) and _is_allowlist_expr(right):
                    out.add(left.id)
            elif isinstance(left, ast.Constant) and isinstance(left.value, str):  # `"/" in x`, `".." in Path(x).parts`
                is_parts = isinstance(right, ast.Attribute) and right.attr == "parts"
                target = _unwrap_path(right.value if is_parts else right)
                if isinstance(target, ast.Name):
                    if left.value == "/":  # in `.parts` only an absolute path has a "/" part; "a/b" has none
                        (not_abs if is_parts else full_sep).add(target.id)
                    elif left.value == "..":
                        no_dotdot.add(target.id)
            return
        if not (isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(op, ast.Eq) == truth):
            return
        for a, b in ((left, right), (right, left)):
            # `os.path.basename(x) != x` or `Path(x).name != x`
            if (isinstance(a, ast.Call) and _call_name(a) == "basename" and a.args and isinstance(a.args[0], ast.Name)
                    and isinstance(b, ast.Name) and a.args[0].id == b.id):
                full_sep.add(b.id)
            if isinstance(a, ast.Attribute) and a.attr == "name" and isinstance(b, ast.Name):
                u = _unwrap_path(a.value)
                if isinstance(u, ast.Name) and u.id == b.id:
                    full_sep.add(b.id)
            # `p.resolve().parent != root`; held to another caller-supplied path, `p` is not confined
            if isinstance(a, ast.Attribute) and a.attr == "parent" and _is_trusted_dir(b, resolved):
                v = _is_resolved_path(a.value, resolved)
                if v:
                    out.add(v)

    note(test, truth)
    return out | ((full_sep | not_abs) & no_dotdot) | (full_sep & no_dot_prefix)


def _vars_validated_by_positive_cond(test: ast.AST, resolved: Set[str] = frozenset()) -> set[str]:
    """Variables guaranteed safe inside the `if <test>:` body (e.g., `if is_within(root, p): ...`)."""
    return _validated_when(test, True, resolved)


def _vars_validated_by_rejecting_if(test: ast.AST, resolved: Set[str] = frozenset()) -> set[str]:
    """Variables guaranteed safe AFTER `if <test>: raise/return/continue/break`."""
    return _validated_when(test, False, resolved)


def _vars_validated_by_comp_if(cond: ast.AST, resolved: Set[str] = frozenset()) -> set[str]:
    """Variables guaranteed safe by a comprehension `if <cond>` filter."""
    return _validated_when(cond, True, resolved)


def _loop_taint(target: ast.AST, it: ast.AST, hot: Callable[[ast.AST], bool], walk_vars: set[str], *,
                by_name: bool) -> set[str]:
    """The names in a loop's *target* that take tainted values from *it*, element by element where the iterable's shape
    says which is which: `enumerate`'s index is a number, and a literal's items are read as they stand. *by_name* also
    counts a name that says it is data (`for filename in listing()`) when nothing says otherwise."""
    names = {n.id for n in _walk_no_nested_defs(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    if _is_constant_iterable(it, walk_vars):
        return set()
    parts = target.elts if isinstance(target, (ast.Tuple, ast.List)) else []
    if any(isinstance(p, ast.Starred) for p in parts):
        parts = []
    if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.args:
        if it.func.id == "enumerate" and len(parts) == 2:
            return _loop_taint(parts[1], it.args[0], hot, walk_vars, by_name=by_name)
        if it.func.id == "zip" and len(parts) == len(it.args):
            return {n for p, a in zip(parts, it.args) for n in _loop_taint(p, a, hot, walk_vars, by_name=by_name)}
        if it.func.id in {"enumerate", "zip"}:
            return names if any(hot(a) for a in it.args) else set()
        if it.func.id in {"sorted", "reversed", "list", "tuple", "set"} and isinstance(it.args[0], (ast.Tuple, ast.List, ast.Set)):
            return _loop_taint(target, it.args[0], hot, walk_vars, by_name=by_name)
    if isinstance(it, (ast.Tuple, ast.List, ast.Set)):
        out: set[str] = set()
        for el in it.elts:
            if parts and isinstance(el, (ast.Tuple, ast.List)) and len(el.elts) == len(parts):
                for p, v in zip(parts, el.elts):
                    if hot(v):
                        out |= _names_in(p)
            elif hot(el):
                out |= names
        return out
    if hot(it):
        return names
    return {n for n in names if by_name and _is_data_name(n)}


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
        checks = _checks_of(passthru_fns)
        return (_expr_tainted(node.body, tainted, sanitized | _validated_when(node.test, True, checks=checks),
                              passthru_fns, walk_vars)
                | _expr_tainted(node.orelse, tainted, sanitized | _validated_when(node.test, False, checks=checks),
                                passthru_fns, walk_vars))
    if isinstance(node, ast.BoolOp):
        hits = set()
        for v in node.values:
            hits |= _expr_tainted(v, tainted, sanitized, passthru_fns, walk_vars)
        return hits
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        inner_tainted = set(tainted)
        inner_sanitized = set(sanitized)
        for comp in node.generators:
            targets_here = _stored_names(comp.target)
            hot = _loop_taint(
                comp.target, comp.iter,
                lambda n, t=inner_tainted, s=inner_sanitized: bool(_expr_tainted(n, t, s, passthru_fns, walk_vars)),
                walk_vars, by_name=False)
            inner_tainted = (inner_tainted - targets_here) | hot
            inner_sanitized -= targets_here
            for cond in comp.ifs:  # `{k: v for k in names if RE.fullmatch(k)}` keeps only checked names
                inner_sanitized |= _validated_when(cond, True, checks=_checks_of(passthru_fns))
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
    joined_vars: dict[str, dict[int, set[str]]],
    passthru_fns: dict[str, set[int | str]],
    walk_vars: set[str],
) -> dict[int, set[str]] | None:
    node = _unwrap_path(node)
    if isinstance(node, ast.Name):  # another name for a join
        return joined_vars.get(node.id) if node.id not in sanitized else None
    if isinstance(node, ast.JoinedStr):
        return _join_tainted_fstring(node, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if _looks_numeric_div(node):
            return None
        rhs = _expr_tainted(node.right, tainted, sanitized, passthru_fns, walk_vars)
        if rhs:
            return {node.lineno: rhs}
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
                    return {node.lineno: rhs}
            if node.args:
                a0 = _unwrap_path(node.args[0])
                if isinstance(a0, ast.Name) and a0.id in joined_vars and a0.id not in sanitized:
                    return joined_vars[a0.id]
                inner = _join_tainted_rhs(node.args[0], tainted, sanitized, joined_vars, passthru_fns, walk_vars)
                if inner:
                    return inner
        elif cname in {"joinpath", "with_name", "with_stem"}:
            for arg in node.args:
                if cname != "joinpath" and isinstance(node.func, ast.Attribute):
                    arg = _without_own_name(arg, node.func.value)
                rhs = _expr_tainted(arg, tainted, sanitized, passthru_fns, walk_vars)
                if rhs:
                    return {node.lineno: rhs}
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
                    return {node.lineno: rhs}
            a0 = _unwrap_path(node.args[0])
            if isinstance(a0, ast.Name) and a0.id in joined_vars and a0.id not in sanitized:
                return joined_vars[a0.id]
            inner = _join_tainted_rhs(node.args[0], tainted, sanitized, joined_vars, passthru_fns, walk_vars)
            if inner:
                return inner
        elif isinstance(node.func, ast.Attribute) and (
            cname == "with_suffix" or (cname == "replace" and len(node.args) >= 2)  # `str(p).replace("\\", "/")`
        ):
            return _join_tainted_rhs(node.func.value, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
    return None


def _is_separator_expr(expr: ast.AST) -> bool:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return any(sep in expr.value for sep in ("/", "\\"))
    if isinstance(expr, ast.Attribute) and expr.attr in {"sep", "altsep"}:
        return ast.unparse(expr.value) in {"os", "os.path", "posixpath", "ntpath"}
    if isinstance(expr, ast.Name) and expr.id.lower() in {"sep", "altsep", "path_sep", "dir_sep"}:
        return True
    return False


def _join_tainted_fstring(
    node: ast.JoinedStr,
    tainted: set[str],
    sanitized: set[str],
    joined_vars: dict[str, dict[int, set[str]]],
    passthru_fns: dict[str, set[int | str]],
    walk_vars: set[str],
) -> dict[int, set[str]] | None:
    """`f"{root}/{name}"`: a tainted value after a separator, or a string that starts with an unchecked join."""
    past_separator = False
    for i, part in enumerate(node.values):
        if isinstance(part, ast.Constant):
            past_separator = past_separator or any(sep in str(part.value) for sep in ("/", "\\"))
        elif isinstance(part, ast.FormattedValue):
            if past_separator:
                rhs = _expr_tainted(part.value, tainted, sanitized, passthru_fns, walk_vars)
                if rhs:
                    return {node.lineno: rhs}
            elif i == 0:
                inner = _join_tainted_rhs(part.value, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
                if inner:
                    return inner
            if _is_separator_expr(part.value):
                past_separator = True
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


_TRY_TYPES = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)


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
                # A context manager may swallow a raise partway through the body, so guards added
                # inside may not have run even when the body can fall through normally.
                merged = _merge(body_end, (guarded - unguarded, resolved - unresolved))
                assert merged is not None
                guarded, resolved = merged
        return guarded, resolved

    _walk(fn.body, set(), set())
    return {p for p in out if _rebound(fn, p) or _returned_unchecked(fn, p, passthru_fns or {})}


def _rebound(fn: ast.FunctionDef | ast.AsyncFunctionDef, name: str, *, own_value_only: bool = False) -> bool:
    """Whether *fn* stores anything in *name* but its own resolved value, or (without *own_value_only*) a constant or a sanitizer's result."""
    kept: set[int] = set()
    body = _walk_no_nested_defs(fn)[1:]
    for n in body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            src = _unwrap_path(n.value)
            safe = not own_value_only and (_is_constant_expr(n.value) or _is_direct_raising_sanitizer(n.value))
            if safe or (isinstance(src, ast.Name) and src.id == name):
                kept.add(id(n.targets[0]))
    return any(isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store) and id(n) not in kept
               or name in (getattr(n, "name", None), getattr(n, "rest", None)) for n in body)


def _returned_unchecked(fn: ast.FunctionDef | ast.AsyncFunctionDef, name: str,
                        helpers: dict[str, set[int | str]]) -> bool:
    a = _FnAnalyzer(fn, helpers, {}, {}, emit=False, follow=True)
    a.run()
    return any(v is not None and name in _names_in(v) and name in st.joined for v, st in a.returned)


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
    joined_vars: dict[str, dict[int, set[str]]],
    passthru_fns: dict[str, set[int | str]],
    walk_vars: set[str],
) -> dict[int, set[str]] | None:
    if _is_direct_raising_sanitizer(val):
        return None
    jt = _join_tainted_rhs(val, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
    if jt:
        return jt
    if isinstance(val, ast.Name) and val.id in joined_vars and val.id not in sanitized:
        return joined_vars[val.id]
    if isinstance(val, ast.Starred):
        return _return_joined(val.value, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
    if isinstance(val, (ast.Tuple, ast.List, ast.Set)):
        for el in val.elts:
            sub = _return_joined(el, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
            if sub:
                return sub
    if isinstance(val, ast.Dict):
        for k, v in zip(val.keys, val.values):
            for part in (k, v):
                if part is not None:
                    sub = _return_joined(part, tainted, sanitized, joined_vars, passthru_fns, walk_vars)
                    if sub:
                        return sub
    if isinstance(val, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        inner_tainted = set(tainted)
        inner_sanitized = set(sanitized)
        inner_joined = dict(joined_vars)
        for comp in val.generators:
            targets_here = _stored_names(comp.target)
            hot = _loop_taint(
                comp.target, comp.iter,
                lambda n, t=inner_tainted, s=inner_sanitized: bool(_expr_tainted(n, t, s, passthru_fns, walk_vars)),
                walk_vars, by_name=False)
            inner_tainted = (inner_tainted - targets_here) | hot
            inner_sanitized -= targets_here
            for name in targets_here:  # the target is a loop element now, not the outer join of that name
                inner_joined.pop(name, None)
            for cond in comp.ifs:
                inner_sanitized |= _validated_when(cond, True, checks=_checks_of(passthru_fns))
        if isinstance(val, ast.DictComp):
            return (
                _return_joined(val.key, inner_tainted, inner_sanitized, inner_joined, passthru_fns, walk_vars)
                or _return_joined(val.value, inner_tainted, inner_sanitized, inner_joined, passthru_fns, walk_vars)
            )
        return _return_joined(val.elt, inner_tainted, inner_sanitized, inner_joined, passthru_fns, walk_vars)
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


@dataclass
class _State:
    """What holds at one point of a function, on every path that reaches it.

    A path's state is only what is still unchecked, so a check removes a name and a merge is a union: a name is safe
    after a branch only when it is safe at the end of each branch that falls through.
    """
    tainted: set[str]
    joined: dict[str, dict[int, set[str]]]  # unchecked joins: line -> names that make it unsafe
    builders: dict[str, tuple[str | None, str]]  # the result of a path-builder helper
    resolved: set[str]  # assigned from a `.resolve()`
    links: dict[str, str]  # `q = p.resolve()`: q -> p, two spellings of one file
    fixed: set[str]  # collections holding only constants, or the entry names `os.walk` gave

    def copy(self) -> _State:
        return _State(set(self.tainted), {n: {ln: set(why) for ln, why in sites.items()} for n, sites in self.joined.items()},
                      dict(self.builders), set(self.resolved), dict(self.links), set(self.fixed))

    def checked(self, names: set[str]) -> _State:
        """This state once *names* have passed a check. A check on `p.resolve()` is one on `p`, and the reverse."""
        out = self.copy()

        def root_of(name: str) -> str:
            seen: set[str] = set()
            cur = name
            while cur in self.links and cur not in seen:
                seen.add(cur)
                cur = self.links[cur]
            return cur

        roots = {root_of(n) for n in names}
        group = set(names) | roots | {q for q in self.links if root_of(q) in roots}
        for n in group:
            out.tainted.discard(n)
            out.joined.pop(n, None)
            out.builders.pop(n, None)
        return out

    def rebind(self, names: set[str]) -> None:
        """Forget what is known of *names*, which are about to hold something else."""
        for n in names:
            self.tainted.discard(n)
            self.joined.pop(n, None)
            self.builders.pop(n, None)
            self.resolved.discard(n)
            self.fixed.discard(n)
        self.links = {q: p for q, p in self.links.items() if q not in names and p not in names}


def _merge(*states: _State | None) -> _State | None:
    """The state where the paths in *states* meet; None (a path that returned or raised) does not take part."""
    live = [s for s in states if s is not None]
    if not live:
        return None
    out = live[0].copy()
    for s in live[1:]:
        out.tainted |= s.tainted
        for n, sites in s.joined.items():
            cur = out.joined.setdefault(n, {})
            for line, why in sites.items():
                cur[line] = cur.get(line, set()) | why
        out.builders = {**s.builders, **out.builders}
        out.resolved &= s.resolved
        out.fixed &= s.fixed
        out.links = {q: p for q, p in out.links.items() if s.links.get(q) == p}
    return out


def _is_suppress(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and _call_name(node) == "suppress"


def _literal_pattern(pattern: ast.AST) -> bool:
    """A `case` pattern that matches only constants: `"a"`, `"a" | "b"`, `None`, `True`."""
    if isinstance(pattern, ast.MatchOr):
        return all(_literal_pattern(p) for p in pattern.patterns)
    if isinstance(pattern, ast.MatchSingleton):
        return True
    return isinstance(pattern, ast.MatchValue) and _is_constant_expr(pattern.value)


class _FnAnalyzer:
    """Walks one function's statements in order, with one state per path (never descends into nested defs).

    With *follow*, the parameters are what is followed, each as a join its caller did not check: `sunk` then holds the
    ones that reach the filesystem unchecked, and `returned` what is known of them where the function returns.
    """

    def __init__(
        self,
        fn: ast.FunctionDef | ast.AsyncFunctionDef,
        passthru_fns: dict[str, set[int | str]],
        sink_fns: dict[str, set[int | str]],
        path_builders: dict[str, list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, int, set[str], bool]]],
        *,
        emit: bool,
        current_class: str | None = None,
        follow: bool = False,
    ) -> None:
        self.fn = fn
        self.passthru_fns = passthru_fns
        self.checks = _checks_of(passthru_fns)
        self.sink_fns = sink_fns
        self.path_builders = path_builders
        self.emit = emit
        self.current_class = current_class
        self.follow = follow
        start = _State({a.arg for a in _all_args(fn) if _is_data_param(a)}, {}, {}, set(), {}, set())
        if follow:  # `<name>`: no variable is called that
            start = _State(set(), {a.arg: {fn.lineno: {f"<{a.arg}>"}} for a in _all_args(fn)}, {}, set(), {}, set())
        self.st: _State | None = start  # None where no path goes
        self.may_raise: list[list[_State]] = []  # per open `try` body: the state before each statement that could raise
        self.loops: list[tuple[list[_State], list[_State]]] = []  # per open loop: the states at its breaks and continues
        self.returned_join: dict[int, set[str]] | None = None
        self.returned: list[tuple[ast.expr | None, _State]] = []
        self.string_joins: set[int] = set()  # lines whose join is an f-string: a path only once something opens it
        self.findings: list[tuple[int, str]] = []
        self.sunk: set[str] = set()
        self.has_walrus = any(isinstance(n, ast.NamedExpr) for n in _walk_no_nested_defs(fn))
        self.builders_used: set[tuple[str | None, str]] = set()

    def run(self) -> None:
        self._exec_block(self.fn.body)

    # ── expressions against the current state ──

    def _hot(self, node: ast.AST) -> set[str]:
        assert self.st is not None
        return _expr_tainted(node, self.st.tainted, set(), self.passthru_fns, self.st.fixed)

    def _join(self, node: ast.AST) -> dict[int, set[str]] | None:
        assert self.st is not None
        return _join_tainted_rhs(node, self.st.tainted, set(), self.st.joined, self.passthru_fns, self.st.fixed)

    def _known(self, test: ast.AST, truth: bool) -> set[str]:
        assert self.st is not None
        return _validated_when(test, truth, self.st.resolved, self.checks)

    # ── statements ──

    def _exec_block(self, stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if self.st is None:
                return
            for seen in self.may_raise:
                seen.append(self.st.copy())
            self._exec_stmt(stmt)

    def _run_from(self, state: _State | None, stmts: list[ast.stmt]) -> _State | None:
        """The state after *stmts* run from *state*; the current one is left as it was."""
        saved, self.st = self.st, state.copy() if state is not None else None
        self._exec_block(stmts)
        saved, self.st = self.st, saved
        return saved

    def _exec_stmt(self, stmt: ast.stmt) -> None:
        assert self.st is not None
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            if stmt.value is not None:
                self._scan_expr(stmt.value)
                self._note_raising_check(stmt.value)
                self._handle_assign(stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target], stmt.value)
        elif isinstance(stmt, ast.Expr):
            self._scan_expr(stmt.value)
            self._note_raising_check(stmt.value)
            if _is_process_exit(stmt.value):
                self.st = None
        elif isinstance(stmt, ast.Return):
            self._exec_return(stmt)
        elif isinstance(stmt, ast.Raise):
            for child in ast.iter_child_nodes(stmt):
                self._scan_expr(child)
            self.st = None
        elif isinstance(stmt, (ast.Break, ast.Continue)):
            if self.loops:
                self.loops[-1][isinstance(stmt, ast.Continue)].append(self.st)
            self.st = None
        elif isinstance(stmt, ast.AugAssign):
            self._scan_expr(stmt.value)
            synth = ast.copy_location(ast.BinOp(left=stmt.target, op=stmt.op, right=stmt.value), stmt)
            self._handle_assign([stmt.target], synth)
        elif isinstance(stmt, ast.If):
            self._exec_if(stmt)
        elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            self._exec_loop(stmt)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            self._exec_with(stmt)
        elif isinstance(stmt, _TRY_TYPES):
            self._exec_try(stmt)
        elif isinstance(stmt, ast.Match):
            self._exec_match(stmt)
        else:  # Assert, Delete, ...
            for child in ast.iter_child_nodes(stmt):
                if isinstance(child, ast.expr):
                    self._scan_expr(child)

    def _exec_return(self, stmt: ast.Return) -> None:
        assert self.st is not None
        if stmt.value is not None:
            self._scan_expr(stmt.value)
            ret = _return_joined(stmt.value, self.st.tainted, set(), self.st.joined, self.passthru_fns, self.st.fixed)
            if ret and isinstance(stmt.value, ast.JoinedStr):
                self.string_joins.update(ret)
            if ret:
                if self.returned_join is None:
                    self.returned_join = {ln: set(why) for ln, why in ret.items()}
                else:
                    for ln, why in ret.items():
                        self.returned_join[ln] = self.returned_join.get(ln, set()) | why
        self.returned.append((stmt.value, self.st))
        self.st = None

    def _exec_if(self, stmt: ast.If) -> None:
        assert self.st is not None
        # `if p.is_file() and inside(p):` holds the guard and a probe of the same path: read the guard first.
        self._scan_expr(stmt.test, self._known(stmt.test, True))
        body = self._run_from(self.st.checked(self._known(stmt.test, True)), stmt.body)
        orelse = self._run_from(self.st.checked(self._known(stmt.test, False)), stmt.orelse)
        self.st = _merge(body, orelse)

    def _exec_loop(self, stmt: ast.For | ast.AsyncFor | ast.While) -> None:
        assert self.st is not None
        is_while = isinstance(stmt, ast.While)
        if not is_while:
            self._scan_expr(stmt.iter)
        breaks: list[_State] = []
        entry = self.st
        while True:  # until a further turn adds nothing: a state only grows, so this ends
            self.st = entry.copy()
            continues: list[_State] = []
            if is_while:
                self._scan_expr(stmt.test, self._known(stmt.test, True))
                self.st = self.st.checked(self._known(stmt.test, True))
            else:
                self._bind_target(stmt)
            self.loops.append((breaks, continues))
            self._exec_block(stmt.body)
            self.loops.pop()
            again = _merge(entry, self.st, *continues)
            assert again is not None
            if again.tainted == entry.tainted and again.joined == entry.joined \
                    and again.builders.keys() == entry.builders.keys() and again.resolved == entry.resolved \
                    and again.links == entry.links and again.fixed == entry.fixed:
                break
            entry = again
        done: _State | None = entry
        if is_while:
            forever = isinstance(stmt.test, ast.Constant) and bool(stmt.test.value)
            self.st = entry
            done = None if forever else entry.checked(self._known(stmt.test, False))
        self.st = _merge(self._run_from(done, stmt.orelse), *breaks)

    def _bind_target(self, stmt: ast.For | ast.AsyncFor) -> None:
        assert self.st is not None
        if isinstance(stmt.iter, ast.Call) and _call_name(stmt.iter) == "walk":
            # `for dirpath, dirnames, filenames in os.walk(...)`: the entry names come from the disk
            entries: set[str] = set()
            if isinstance(stmt.target, ast.Tuple) and len(stmt.target.elts) == 3:
                entries = {el.id for el in stmt.target.elts[1:] if isinstance(el, ast.Name)}
            self.st.rebind(_stored_names(stmt.target))
            self.st.fixed |= entries
            return
        hot = _loop_taint(stmt.target, stmt.iter, lambda n: bool(self._hot(n) or self._join(n)), self.st.fixed,
                          by_name=not self.follow)
        self.st.rebind(_stored_names(stmt.target))
        self.st.tainted |= hot

    def _exec_with(self, stmt: ast.With | ast.AsyncWith) -> None:
        assert self.st is not None
        for item in stmt.items:
            self._scan_expr(item.context_expr)
            if item.optional_vars is not None:
                self._handle_assign([item.optional_vars], item.context_expr)
        if not any(_is_suppress(item.context_expr) for item in stmt.items):
            self._exec_block(stmt.body)
            return
        seen: list[_State] = []  # `with suppress(ValueError):` goes on from wherever its body raised
        self.may_raise.append(seen)
        self._exec_block(stmt.body)
        self.may_raise.pop()
        self.st = _merge(self.st, *seen)

    def _exec_try(self, stmt: ast.Try) -> None:
        assert self.st is not None
        entry = self.st
        in_body: list[_State] = []
        self.may_raise.append(in_body)
        self._exec_block(stmt.body)
        self.may_raise.pop()
        raised = _merge(entry, *in_body)
        in_rest: list[_State] = []
        self.may_raise.append(in_rest)
        ends = [self._run_from(self.st, stmt.orelse)]  # runs only when the body finished, so it sees the body's checks
        for h in stmt.handlers:
            ends.append(self._run_from(raised, h.body))
        self.may_raise.pop()
        self.st = _merge(*ends)
        if stmt.finalbody:
            # It also runs on the way out of a return or a raise, from anywhere in the blocks above.
            self._run_from(_merge(raised, *in_rest), stmt.finalbody)
            self._exec_block(stmt.finalbody)

    def _exec_match(self, stmt: ast.Match) -> None:
        assert self.st is not None
        self._scan_expr(stmt.subject)
        subject = stmt.subject.id if isinstance(stmt.subject, ast.Name) else None
        entry = self.st
        hot = bool(self._hot(stmt.subject) or self._join(stmt.subject))
        ends: list[_State | None] = []
        exhaustive = False
        for case in stmt.cases:
            self.st = entry.copy()
            if subject and _literal_pattern(case.pattern):
                self.st = self.st.checked({subject})
            bound = {name for n in ast.walk(case.pattern)
                     if (name := getattr(n, "name", None) or getattr(n, "rest", None))}
            self.st.rebind(bound)
            if hot:
                self.st.tainted |= bound
            if case.guard is not None:
                self._scan_expr(case.guard, self._known(case.guard, True))
                self.st = self.st.checked(self._known(case.guard, True))
            elif isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None:
                exhaustive = True
            self._exec_block(case.body)
            ends.append(self.st)
        self.st = _merge(*ends, None if exhaustive else entry)

    def _note_raising_check(self, val: ast.AST) -> None:
        """A call that returns only for a safe value: `safe_name(x)`, `p.relative_to(root)` on a resolved `p`, or a
        same-file helper that raises."""
        assert self.st is not None
        if not isinstance(val, ast.Call):
            return
        cname = _call_name(val)
        check = _own_check(val, self.checks)
        if check is not None and not check.boolean:
            self.st = self.st.checked(_helper_checked_arg(val, check))
        elif cname in {"safe_name", "safe_basename"}:
            self.st = self.st.checked({a.id for a in val.args[:1] if isinstance(a, ast.Name)})
        elif cname == "relative_to" and isinstance(val.func, ast.Attribute):
            var = _is_resolved_path(val.func.value, self.st.resolved)
            if var and not any(kw.arg == "walk_up" for kw in val.keywords):
                self.st = self.st.checked({var})

    def _handle_assign(self, targets: list[ast.expr], val: ast.expr) -> None:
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
        st = self.st
        assert st is not None
        names = {n for t in targets for n in _stored_names(t)}
        is_resolved, source = _resolve_source(val, self.passthru_fns)
        jt = None
        hot = False
        builder = None
        if not _is_direct_raising_sanitizer(val):
            if isinstance(val, ast.Call) and _call_name(val) in self.path_builders:
                builder = _builder_key(val, self.current_class)
            elif isinstance(val, ast.Name) and val.id in st.builders:
                builder = st.builders[val.id]
            else:
                jt = self._join(val)
                # Named diff/patch containers derived from non-constant runtime sources (`changed = sorted(...)`)
                hot = bool(jt or self._hot(val))
        for t in targets:  # `d[k] = tainted` adds to `d`; it does not replace it
            base = t.value if isinstance(t, ast.Subscript) else None
            if isinstance(base, ast.Name):
                st.fixed.discard(base.id)
                if hot:
                    st.tainted.add(base.id)
        fixed = _is_fixed_collection(val, st.fixed)
        st.rebind(names)
        st.fixed |= names if fixed else set()
        if is_resolved:
            st.resolved |= names
            if source is not None and source not in names:
                st.links.update(dict.fromkeys(names, source))
        for n in names:
            if builder is not None:
                st.builders[n] = builder
            elif jt:
                st.joined[n] = {ln: set(why) for ln, why in jt.items()}
                st.tainted.add(n)
                if isinstance(val, ast.JoinedStr):
                    self.string_joins.update(jt)
            elif hot or (not self.follow and n in {"changed", "applied", "rel_paths"} and not _is_constant_expr(val)
                         and not _is_direct_raising_sanitizer(val)):
                st.tainted.add(n)

    # ── sinks ──

    def _scan_expr(self, expr: ast.AST, checked: Set[str] = frozenset()) -> None:
        """Report the sinks in *expr*, reading *checked* as safe throughout, then apply its `:=` bindings."""
        assert self.st is not None
        if self.emit:
            saved = self.st
            self.st = saved.checked(set(checked)) if checked else saved
            self._visit_expr(expr)
            self.st = saved
        if self.st.fixed:  # `files.append(name)`: no longer only constants
            self.st.fixed -= {
                n.func.value.id for n in _walk_no_nested_defs(expr)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                and n.func.attr in {"append", "extend", "insert", "add", "update", "setdefault"}}
        for n in _walk_no_nested_defs(expr) if self.has_walrus else ():
            if isinstance(n, ast.NamedExpr):
                self._handle_assign([n.target], n.value)

    def _visit_checked(self, node: ast.AST, names: set[str]) -> None:
        assert self.st is not None
        saved, self.st = self.st, self.st.checked(names)
        self._visit_expr(node)
        self.st = saved

    def _visit_expr(self, node: ast.AST) -> None:
        assert self.st is not None
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            saved, self.st = self.st, self.st.copy()
            for comp in node.generators:
                self._visit_expr(comp.iter)
                hot = _loop_taint(comp.target, comp.iter, lambda n: bool(self._hot(n)), self.st.fixed, by_name=False)
                self.st.rebind(_stored_names(comp.target))
                self.st.tainted |= hot
                for cond in comp.ifs:
                    self.st = self.st.checked(self._known(cond, True))
                    self._visit_expr(cond)
            for part in (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,):
                self._visit_expr(part)
            self.st = saved
            return
        if isinstance(node, ast.IfExp):
            self._visit_checked(node.test, self._known(node.test, True))
            self._visit_checked(node.body, self._known(node.test, True))
            self._visit_checked(node.orelse, self._known(node.test, False))
            return
        if isinstance(node, ast.BoolOp):  # each operand runs only when the ones before it came out true (`and`) or false
            known: set[str] = set()
            for v in node.values:
                self._visit_checked(v, known)
                known |= self._known(v, isinstance(node.op, ast.And))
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
            self._check_path(recv, f".{cname}()")
            if cname in {"replace", "rename"}:  # `tmp.replace(path)` writes `path`
                for target in [*node.args[:1], *(kw.value for kw in node.keywords if kw.arg == "target")]:
                    self._check_path(_unwrap_path(target), f".{cname}()")

        # Not `elif`: `os.unlink(p)` has the name of a Path method, but its path is the argument
        if _is_fs_func_call(node):
            args = [*node.args[:2], *(kw.value for kw in node.keywords if kw.arg in {"file", "path", "src", "dst"})]
        elif cname in self.sink_fns:
            params = self.sink_fns[cname]
            args = [a for i, a in enumerate(node.args) if i in params]
            args += [kw.value for kw in node.keywords if kw.arg in params]
        else:
            return
        for arg in args:
            self._check_path(_unwrap_path(arg), f"{cname}()")

    def _check_path(self, node: ast.AST, sink: str) -> None:
        """Report *node*, the path a call to *sink* takes, when it is an unchecked join."""
        assert self.st is not None
        jt = self._join(node)
        if jt:
            if self.follow:
                for why in jt.values():
                    self.sunk |= {w[1:-1] for w in why if w.startswith("<")}
                return
            label = node.id if isinstance(node, ast.Name) else "unchecked join"
            for ln, why in sorted(jt.items()):
                self.findings.append((ln, f"{label}({', '.join(sorted(why))}) reaches {sink}"))
        elif isinstance(node, ast.Call) and _call_name(node) in self.path_builders:
            self.builders_used.add(_builder_key(node, self.current_class))
        elif isinstance(node, ast.Name) and node.id in self.st.builders:
            self.builders_used.add(self.st.builders[node.id])


def _calls_in(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.Call]:
    return [n for n in _walk_no_nested_defs(fn) if isinstance(n, ast.Call)]


def _sunk_params(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, sink_fns: dict[str, set[int | str]],
    helpers: dict[str, set[int | str]] | None = None,
) -> set[str]:
    """The parameters *fn* hands to the filesystem, whole or as the start of a path, where it has not checked them."""
    if not any(_is_fs_method_call(c) or _is_fs_func_call(c) or _call_name(c) in sink_fns for c in _calls_in(fn)):
        return set()
    a = _FnAnalyzer(fn, helpers if helpers is not None else {}, sink_fns, {}, emit=True, follow=True)
    a.run()
    return a.sunk


def _is_resolver(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """A helper that only resolves its first parameter (`_settled`, which resolves until nothing changes): each value it
    returns is a `.resolve()` of that parameter, or of a result of an earlier turn, or None."""
    args = _positional_args(fn)
    if not args:
        return False
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    saw_return = False
    all_resolved = True
    loop_exits: list[list[tuple[set[str], set[str]]]] = []

    def _merge_state(*states: tuple[set[str], set[str]] | None) -> tuple[set[str], set[str]] | None:
        live = [s for s in states if s is not None]
        if not live:
            return None
        return set.intersection(*(s[0] for s in live)), set.intersection(*(s[1] for s in live))

    def _bound_in_stmt(stmt: ast.AST) -> set[str]:
        out: set[str] = set()
        for n in _walk_no_nested_defs(stmt):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                out.add(n.id)
            elif isinstance(n, ast.ExceptHandler) and n.name:
                out.add(n.name)
            elif hasattr(ast, "match_case") and isinstance(n, ast.match_case):
                for p in ast.walk(n.pattern):
                    if name := (getattr(p, "name", None) or getattr(p, "rest", None)):
                        out.add(name)
        return out

    def _apply_assign(targets: list[ast.expr], val: ast.expr, chain: set[str], resolved: set[str]) -> None:
        whole = {t.id for t in targets if isinstance(t, ast.Name)}
        unpacked = {x for t in targets for x in _stored_names(t)} - whole
        chain -= unpacked
        resolved -= unpacked
        if not whole:
            return
        ok, rsrc = _resolve_source(val)
        if ok and rsrc in chain:
            chain |= whole
            resolved |= whole
            return
        src = _unwrap_path(val)
        if isinstance(src, ast.Name) and src.id in chain:
            chain |= whole
            if isinstance(val, ast.Name) and val.id in resolved:
                resolved |= whole
            else:
                resolved -= whole
        else:
            chain -= whole
            resolved -= whole

    def _apply_walrus(expr: ast.AST | None, chain: set[str], resolved: set[str]) -> None:
        if expr is None:
            return
        for n in _walk_no_nested_defs(expr):
            if isinstance(n, ast.NamedExpr):
                _apply_assign([n.target], n.value, chain, resolved)

    def _walk(stmts: list[ast.stmt], chain: set[str], resolved: set[str]) -> tuple[set[str], set[str]] | None:
        nonlocal saw_return, all_resolved
        chain, resolved = set(chain), set(resolved)
        for stmt in stmts:
            if isinstance(stmt, defs):
                continue
            for f in ("value", "test", "subject", "iter"):
                _apply_walrus(getattr(stmt, f, None), chain, resolved)
            if isinstance(stmt, ast.Return):
                v = stmt.value
                if v is not None and not (isinstance(v, ast.Constant) and v.value is None):
                    saw_return = True
                    ok, src = _resolve_source(v)
                    if not ((ok and src in chain) or (isinstance(v, ast.Name) and v.id in resolved)):
                        all_resolved = False
                return None
            if isinstance(stmt, ast.Raise):
                return None
            if isinstance(stmt, (ast.Break, ast.Continue)):
                if loop_exits:
                    loop_exits[-1].append((set(chain), set(resolved)))
                return None
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                if stmt.value is not None:
                    targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                    _apply_assign(targets, stmt.value, chain, resolved)
                continue
            if isinstance(stmt, ast.AugAssign):
                bound = _stored_names(stmt.target)
                chain -= bound
                resolved -= bound
                continue
            if isinstance(stmt, ast.If):
                merged = _merge_state(_walk(stmt.body, chain, resolved), _walk(stmt.orelse, chain, resolved))
                if merged is None:
                    return None
                chain, resolved = merged
                continue
            if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                bound = _stored_names(stmt.target) if isinstance(stmt, (ast.For, ast.AsyncFor)) else set()
                while True:
                    exits: list[tuple[set[str], set[str]]] = []
                    loop_exits.append(exits)
                    body_end = _walk(stmt.body, chain - bound, resolved - bound)
                    loop_exits.pop()
                    nxt = _merge_state((chain, resolved), body_end, *exits)
                    assert nxt is not None
                    if nxt == (chain, resolved):
                        break
                    chain, resolved = nxt
                merged = _merge_state((chain, resolved), _walk(stmt.orelse, chain, resolved))
                assert merged is not None
                chain, resolved = merged
                continue
            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    _apply_walrus(item.context_expr, chain, resolved)
                    if item.optional_vars is not None:
                        bound = _stored_names(item.optional_vars)
                        chain -= bound
                        resolved -= bound
                body_end = _walk(stmt.body, chain, resolved)
                if body_end is not None:
                    chain, resolved = body_end
                else:
                    bound = _bound_in_stmt(stmt)
                    chain -= bound
                    resolved -= bound
                continue
            if isinstance(stmt, _TRY_TYPES):
                body_bound = _bound_in_stmt(stmt)
                body_end = _walk(stmt.body, chain, resolved)
                ends = [_walk(stmt.orelse, *body_end) if body_end is not None else None]
                for h in stmt.handlers:
                    hb = {h.name} if h.name else set()
                    ends.append(_walk(h.body, chain - body_bound - hb, resolved - body_bound - hb))
                _walk(stmt.finalbody, chain - body_bound, resolved - body_bound)
                merged = _merge_state(*ends)
                if merged is None:
                    return None
                merged = _walk(stmt.finalbody, *merged)
                if merged is None:
                    return None
                chain, resolved = merged
                continue
            if hasattr(ast, "Match") and isinstance(stmt, ast.Match):
                case_ends = []
                all_bound: set[str] = set()
                for case in stmt.cases:
                    bound = {name for n in ast.walk(case.pattern)
                             if (name := getattr(n, "name", None) or getattr(n, "rest", None))}
                    all_bound |= bound
                    c, r = chain - bound, resolved - bound
                    _apply_walrus(case.guard, c, r)
                    case_ends.append(_walk(case.body, c, r))
                merged = _merge_state((chain - all_bound, resolved - all_bound), *case_ends)
                assert merged is not None
                chain, resolved = merged
                continue
        return chain, resolved

    _walk(fn.body, {args[0].arg}, set())
    return saw_return and all_resolved


def _containment_check(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, helpers: dict[str, set[int | str]]
) -> _Check | None:
    """What *fn* checks, when its body holds a parameter under a root: True (or a containment test) is returned only
    where the parameter was checked, or the function raises everywhere it was not."""
    checks = {"is_relative_to", "relative_to", "fullmatch", *ALL_SANITIZER_NAMES, *_checks_of(helpers)}
    if not any(_call_name(c) in checks for c in _calls_in(fn)) and not any(
            isinstance(n, ast.Compare) for n in _walk_no_nested_defs(fn)):
        return None
    a = _FnAnalyzer(fn, helpers, {}, {}, emit=False, follow=True)
    a.run()
    ends = [*a.returned, *([(None, a.st)] if a.st is not None else [])]
    if not ends:  # it only raises
        return None
    truthy = [(v, st) for v, st in ends if v is not None and not (isinstance(v, ast.Constant) and not v.value)]
    positional = [a.arg for a in _positional_args(fn)]
    for name in (a.arg for a in _all_args(fn)):
        if _rebound(fn, name, own_value_only=True):  # what is checked would no longer be the caller's value
            continue
        index = positional.index(name) if name in positional else None
        if all(name not in st.joined for _, st in ends):
            return _Check(index, name, boolean=False)
        if truthy and all(
            isinstance(v, (ast.Constant, ast.Compare, ast.BoolOp, ast.UnaryOp, ast.Call))
            and name not in st.checked(_validated_when(v, True, st.resolved, a.checks)).joined
            for v, st in truthy
        ):
            return _Check(index, name, boolean=True)
    return None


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
    try:
        return _analyze_tree(tree, src.splitlines(), rule_id)
    finally:
        _walk_no_nested_defs.cache_clear()


def _analyze_tree(tree: ast.Module, lines: list[str], rule_id: str) -> list[Finding]:
    func_entries = _collect_funcs(tree)
    funcs = [fn for fn, _ in func_entries]
    fn_class = {fn: cls for fn, cls in func_entries}

    # Pass 1: what the module's helpers do: which only resolve, which check containment (twice: one may call another),
    # which pass a parameter through (until none gains one: a helper that returns another's result is a passthrough once
    # that one is, wherever it is defined) and which take one to the filesystem.
    by_name: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for fn in funcs:
        by_name.setdefault(fn.name, []).append(fn)
    passthru_fns = _Helpers()
    passthru_fns.resolvers = {name for name, defs in by_name.items() if all(_is_resolver(fn) for fn in defs)}
    for _ in range(2):
        found = {name: {_containment_check(fn, passthru_fns) for fn in defs} for name, defs in by_name.items()}
        passthru_fns.checks = {name: check for name, checks in found.items()  # of several defs, all must agree
                               if len(checks) == 1 and (check := next(iter(checks))) is not None}
    grew = True
    while grew:
        grew = False
        for fn in funcs:
            pts: set[int | str] = {*_fn_passthru_params(fn, passthru_fns), *_fn_passthru_kw_names(fn, passthru_fns)}
            if not pts <= passthru_fns.get(fn.name, set()):
                passthru_fns.setdefault(fn.name, set()).update(pts)
                grew = True

    sink_fns: dict[str, set[int | str]] = {}
    grew = True
    while grew:
        grew = False
        for fn in funcs:
            positional = [a.arg for a in _positional_args(fn)]
            by_position_only = {a.arg for a in fn.args.posonlyargs}
            params: set[int | str] = set()
            for name in _sunk_params(fn, sink_fns, passthru_fns):
                params |= {positional.index(name)} if name in positional else set()
                params |= {name} if name not in by_position_only else set()
            if not params <= sink_fns.get(fn.name, set()):
                sink_fns.setdefault(fn.name, set()).update(params)
                grew = True

    # Pass 2: path-builder helpers returning unchecked joins (list per name so methods don't clobber each other)
    path_builders: dict[str, list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, int, set[str], bool]]] = {}
    for fn in funcs:
        a = _FnAnalyzer(fn, passthru_fns, sink_fns, {}, emit=False, current_class=fn_class.get(fn))
        a.run()
        if a.returned_join:
            for ln, why in sorted(a.returned_join.items()):
                path_builders.setdefault(fn.name, []).append((fn, ln, why, ln in a.string_joins))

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
        for fn, ln, why, is_string in entries:
            cls = fn_class.get(fn)
            if (
                (name_hints_path and not is_string)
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
