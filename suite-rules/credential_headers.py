"""credential-plain-http: a credential header sent to a URL that nothing has judged (argus-ci#164).

A bearer token or API key on an outbound request may go over ``https://``, to this machine, or to a host the operator
listed in ``ARGUS_PLAIN_HTTP_KEY_HOSTS``. ``argus_cortex.net.plaintext_credential_host`` decides, and
``argus_cortex.peers.peer_auth_headers`` builds the header for a peer. This stdlib AST check reports the header's line
when a file writes one by hand (a dict key, ``headers[...] =``, ``add_header``, ``setdefault``) and neither holds:

* **the URL is fixed.** Every request in the file that carries the header goes to a URL starting with a literal
  ``https://`` or a loopback ``http://``, directly, through a local variable or through a module constant. A function that
  returns the header is followed to its callers in the same file. An in-process transport (``ASGITransport``) is no
  network at all;
* **the URL is judged.** The function, or a same-file function it calls, uses ``plaintext_credential_host``'s answer,
  or tells https apart by hand and leaves on it (``if scheme != "https": raise``).

Not seen: which URL a check was given, a check made in another file or in a class's validator, a redirect to
another host, ``auth=``, and a credential in a URL, a body, a command line or a log. A header whose value is a string
literal is left alone (a committed secret is the secret scanners' job). Tests and ``scripts/`` are skipped.

Silence one deliberate line with ``# nosemgrep: credential-plain-http <reason>``.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from inter_path_join import _selected_files, _silenced

# ai-code-auditor's auditor/http_credential.py CREDENTIAL_HEADERS, plus `api-key` (dev.to, Azure).
CREDENTIAL_HEADERS = frozenset({
    "authorization", "proxy-authorization", "x-api-token", "x-api-key", "api-key", "x-goog-api-key", "x-auth-code",
    "private-token", "cookie",
})
CHECK = "plaintext_credential_host"
_SETTERS = frozenset({"add_header", "add_unredirected_header", "setdefault"})
_IN_PROCESS = frozenset({"ASGITransport", "WSGITransport", "MockTransport"})
_URL_FIRST_CALLS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "urlopen", "Request"})
_METHOD_URL_CALLS = frozenset({"request", "build_request", "stream"})
_HTTP_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
_CLIENT_NAMES = frozenset({"http", "client", "session", "conn", "transport", "opener"})
_FIXED = re.compile(r"https://|http://(?:127\.0\.0\.1|localhost|\[::1\])(?:[:/]|$)", re.IGNORECASE)
_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_DEPTH = 4  # header builders and URL variables followed through each other


def _name(node: ast.AST) -> str:
    """`f` of `f`, `x.f`."""
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def _is_credential(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.lower() in CREDENTIAL_HEADERS


class _Module:
    """One parsed file: parents, functions, and what each name is assigned."""

    def __init__(self, tree: ast.Module) -> None:
        self.tree = tree
        self.parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        self.funcs = [n for n in ast.walk(tree) if isinstance(n, _FUNCS)]
        self.checks = {CHECK} | {a.asname for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                                 for a in n.names if a.name == CHECK and a.asname}
        self.judging = self._judging_names()

    def scope(self, node: ast.AST) -> ast.AST:
        """The function *node* sits in, or the module."""
        cur = self.parent.get(node)
        while cur is not None and not isinstance(cur, _FUNCS):
            cur = self.parent.get(cur)
        return cur or self.tree

    # ── is the URL judged ────────────────────────────────────────────────────

    def _judges(self, scope: ast.AST, helpers: set[str]) -> bool:
        for node in ast.walk(scope):
            if isinstance(node, ast.Call):
                name = _name(node.func)
                # The check's answer has to be used: on a line of its own it refuses nothing.
                if name in self.checks and not isinstance(self.parent.get(node), ast.Expr):
                    return True
                if name in helpers and self._is_own(node.func):
                    return True
            elif isinstance(node, ast.If) and self._refuses_plain_http(node):
                return True
        return False

    @staticmethod
    def _is_own(func: ast.AST) -> bool:
        """`helper(...)` or `self.helper(...)`: a function of this file, not another object's method of that name."""
        return isinstance(func, ast.Name) or (isinstance(func, ast.Attribute) and _name(func.value) in {"self", "cls"})

    def _judging_names(self) -> set[str]:
        """Functions of this file that judge a URL, themselves or through one another."""
        found: set[str] = set()
        while True:
            more = {f.name for f in self.funcs if f.name not in found and self._judges(f, found)}
            if not more:
                return found
            found |= more

    @staticmethod
    def _refuses_plain_http(node: ast.If) -> bool:
        """`if scheme != "https": raise`, `if not url.startswith("https://"): return`, or the other way round:
        `if scheme in {"https", "wss"}: return` ahead of what happens to the rest."""
        raises = any(isinstance(n, ast.Raise) for s in node.body for n in ast.walk(s))
        returns = any(isinstance(n, ast.Return) for s in node.body for n in ast.walk(s))
        if not (raises or returns):
            return False

        def check_test(expr: ast.AST, negated: bool) -> bool:
            if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
                return check_test(expr.operand, not negated)
            if isinstance(expr, ast.BoolOp):
                return any(check_test(v, negated) for v in expr.values)
            if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
                sides = {n.value for n in ast.walk(expr) if isinstance(n, ast.Constant)}
                if "https" in sides and "http" not in sides:
                    op = expr.ops[0]
                    if isinstance(op, (ast.NotEq, ast.NotIn)):
                        is_non_https_branch = not negated
                    elif isinstance(op, (ast.Eq, ast.In)):
                        is_non_https_branch = negated
                    else:
                        return False
                    # Non-https branch may raise or return; an https branch only counts when it returns (not raises).
                    return (raises or returns) if is_non_https_branch else (returns and not raises)
            elif isinstance(expr, ast.Call) and _name(expr.func) == "startswith" and len(expr.args) == 1:
                if isinstance(expr.args[0], ast.Constant) and expr.args[0].value == "https://":
                    return (raises or returns) if negated else (returns and not raises)
            return False

        return check_test(node.test, False)

    # ── is the URL fixed ─────────────────────────────────────────────────────

    def _assigned(self, name: str, scope: ast.AST) -> list[ast.AST | None]:
        """Every value *scope* itself gives *name*; None for one that can't be read (a parameter, a loop)."""
        out: list[ast.AST | None] = []
        if isinstance(scope, _FUNCS):
            a = scope.args
            every = [*a.posonlyargs, *a.args, *a.kwonlyargs, *filter(None, (a.vararg, a.kwarg))]
            out += [None for arg in every if arg.arg == name]
        for n in ast.walk(scope):
            if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store) and self.scope(n) is scope:
                up = self.parent[n]
                plain = (isinstance(up, ast.Assign) and n in up.targets) or \
                    (isinstance(up, (ast.AnnAssign, ast.NamedExpr)) and n is up.target)
                if isinstance(up, ast.AnnAssign) and up.value is None:
                    continue
                if isinstance(up, ast.AugAssign) and isinstance(up.op, ast.Add):
                    continue  # `url += "/x"` keeps the start
                if isinstance(up, ast.Tuple) and isinstance(self.parent[up], ast.Assign):  # `url, extra = _target(model)`
                    out += self._returned(self.parent[up].value, up.elts.index(n))
                else:
                    out.append(up.value if plain else None)
        return out

    def _returned(self, call: ast.AST, index: int | None = None) -> list[ast.AST | None]:
        """What this file's function *call* names returns (element *index* of a tuple it returns), or [None]."""
        own = [f for f in self.funcs if isinstance(call, ast.Call) and self._is_own(call.func) and f.name == _name(call.func)]
        out: list[ast.AST | None] = []
        for r in (n for f in own for n in ast.walk(f) if isinstance(n, ast.Return) and self.scope(n) is f):
            value = r.value
            if index is not None:
                value = value.elts[index] if isinstance(value, ast.Tuple) and index < len(value.elts) else None
            out.append(value)
        return out or [None]

    @staticmethod
    def _starts_fixed(first: ast.AST | None) -> bool:
        """A literal with more text after it: `f"http://localhost{suffix}"` has not finished its host."""
        text = first.value if isinstance(first, ast.Constant) else None
        return isinstance(text, str) and _FIXED.match(text) is not None and not text.endswith(("localhost", "127.0.0.1", "[::1]"))

    def fixed(self, node: ast.AST | None, scope: ast.AST, depth: int = _DEPTH) -> bool:
        """Whether *node* is a URL that starts with a literal https:// or loopback http://."""
        if node is None or depth < 0:
            return False
        if isinstance(node, ast.Constant):
            return isinstance(node.value, str) and _FIXED.match(node.value) is not None
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):  # `ENDPOINTS[provider]`
            if scope is not self.tree and self._assigned(node.value.id, scope):
                return False
            tables = self._assigned(node.value.id, self.tree)
            urls = [v for t in tables if isinstance(t, ast.Dict) for v in t.values]
            return bool(urls) and all(isinstance(t, ast.Dict) for t in tables) and \
                all(self.fixed(v, self.tree, depth - 1) for v in urls)
        if isinstance(node, ast.JoinedStr):
            first = node.values[0] if node.values else None
            if isinstance(first, ast.FormattedValue):
                return self.fixed(first.value, scope, depth)
            return self._starts_fixed(first) if len(node.values) > 1 else self.fixed(first, scope, depth)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            return self._starts_fixed(node.left) if isinstance(node.left, ast.Constant) else self.fixed(node.left, scope, depth)
        if isinstance(node, ast.IfExp):
            return self.fixed(node.body, scope, depth) and self.fixed(node.orelse, scope, depth)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"format", "rstrip"}:
            return self.fixed(node.func.value, scope, depth)
        if isinstance(node, ast.Call):  # `_url(path)`: read in the function it returns from
            return all(v is not None and self.fixed(v, self.scope(v), depth - 1) for v in self._returned(node))
        if isinstance(node, ast.Name):
            cur: ast.AST | None = scope
            while cur is not None:
                values = self._assigned(node.id, cur)
                if values:
                    return all(v is not None and self.fixed(v, self.scope(v), depth - 1) for v in values)
                cur = None if cur is self.tree else self.scope(cur)
        return False

    # ── where the header goes ────────────────────────────────────────────────

    def _call_is_safe(self, call: ast.Call, scope: ast.AST) -> bool:
        kwargs = {kw.arg: kw.value for kw in call.keywords if kw.arg}
        transport = kwargs.get("transport")
        if isinstance(transport, ast.Call) and _name(transport.func) in _IN_PROCESS:
            return True
        if "url" in kwargs:
            return self.fixed(kwargs["url"], scope)
        if "base_url" in kwargs:
            return self.fixed(kwargs["base_url"], scope)
        fn = _name(call.func)
        if fn in _URL_FIRST_CALLS:
            return bool(call.args) and self.fixed(call.args[0], scope)
        if fn in _METHOD_URL_CALLS:
            return len(call.args) >= 2 and self.fixed(call.args[1], scope)
        # Unknown helper: check every candidate URL positional arg in the first three slots rather than accepting
        # any single fixed literal as proof that another unjudged URL argument is safe.
        candidates: list[ast.AST] = []
        for idx, arg in enumerate(call.args[:3]):
            if idx == 0 and len(call.args) >= 2 and _name(arg) in _CLIENT_NAMES and not self.fixed(arg, scope):
                continue
            if isinstance(arg, (ast.Dict, ast.List, ast.Tuple, ast.Set)):
                continue
            if isinstance(arg, ast.Constant):
                if not isinstance(arg.value, str) or arg.value.upper() in _HTTP_METHODS:
                    continue
            candidates.append(arg)
        return bool(candidates) and all(self.fixed(u, scope) for u in candidates)

    def _carried(self, node: ast.AST, scope: ast.AST, seen: set[ast.AST], depth: int) -> list[bool]:
        """For each request that carries the header expression *node*: whether its URL is safe. A header that ends
        somewhere this can't follow (an attribute, a value nothing here reads) counts as one that isn't."""
        if depth < 0 or node in seen:
            return []
        seen.add(node)
        cur, up = node, self.parent.get(node)
        while up is not None:
            if isinstance(up, ast.Tuple) and any(self.fixed(e, scope) for e in up.elts if e is not cur):
                return [True]  # a table of (url, headers)
            if isinstance(up, ast.Call) and cur is not up.func and _name(up.func) not in {"dict", "update"}:
                return [self._call_is_safe(up, scope)]
            if isinstance(up, ast.Call) and _name(up.func) == "update" and isinstance(up.func, ast.Attribute):
                return self._used(up.func.value, scope, seen, depth)
            if isinstance(up, (ast.Assign, ast.AnnAssign)):
                targets = up.targets if isinstance(up, ast.Assign) else [up.target]
                return [ok for t in targets for ok in self._used(t, scope, seen, depth)] or [False]
            if isinstance(up, ast.Return) and isinstance(scope, _FUNCS):
                uses = self._built_by(scope, seen, depth)
                return uses or [False]
            if isinstance(up, ast.Compare) or cur is getattr(up, "test", None):
                return []  # `if headers:` only looks at it
            if isinstance(up, ast.stmt):
                return [False]
            cur, up = up, self.parent.get(up)
        return [False]

    def _built_by(self, fn: ast.AST, seen: set[ast.AST], depth: int) -> list[bool]:
        """The requests that carry what header builder *fn* returns: its calls, or its reads when it is a property."""
        is_property = any(_name(d) in {"property", "cached_property"} for d in fn.decorator_list)
        out: list[bool] = []
        for n in ast.walk(self.tree):
            called = n.func if isinstance(n, ast.Call) else n if is_property and isinstance(n, ast.Attribute) else None
            if called is not None and _name(called) == fn.name:
                user = self.scope(n)
                out += [True] if self._judges(user, self.judging) else self._carried(n, user, seen, depth - 1)
        return out

    def _used(self, target: ast.AST, scope: ast.AST, seen: set[ast.AST], depth: int) -> list[bool]:
        """The requests in *scope* that carry the variable *target*."""
        if not isinstance(target, ast.Name):
            return [False]
        out: list[bool] = []
        for n in ast.walk(scope):
            if isinstance(n, ast.Name) and n.id == target.id and isinstance(n.ctx, ast.Load):
                up = self.parent.get(n)
                if isinstance(up, (ast.Subscript, ast.Attribute)):
                    continue  # `headers["Accept"] = ...`, `headers.get(...)`: not a request
                out += self._carried(n, self.scope(n), seen, depth - 1)
        return out

    def safe(self, write: ast.AST, holder: ast.AST) -> bool:
        """Whether the header written at *write*, into *holder* (a dict, a variable, a request), goes nowhere unjudged."""
        scope = self.scope(write)
        cur: ast.AST | None = scope
        while cur is not None and cur is not self.tree:  # a nested function is judged by the one around it too
            if self._judges(cur, self.judging):
                return True
            cur = self.scope(cur)
        if isinstance(holder, ast.Name):
            made = [v for v in self._assigned(holder.id, scope) if isinstance(v, ast.Call) and _name(v.func) != "dict"]
            if made and isinstance(write, ast.Call):  # `req = Request(url)`, then `req.add_header(...)`
                return all(self._call_is_safe(c, scope) for c in made)
            uses = self._used(holder, scope, set(), _DEPTH)
        elif isinstance(holder, (ast.Dict, ast.Call)):
            uses = self._carried(holder, scope, set(), _DEPTH)
        else:
            uses = [False]
        return bool(uses) and all(uses)


def _writes(tree: ast.Module) -> list[tuple[int, str, ast.AST, ast.AST]]:
    """Every credential header written by hand: (line, header, node, what holds it)."""
    out: list[tuple[int, str, ast.AST, ast.AST]] = []

    def add(key: ast.AST, value: ast.AST, node: ast.AST, holder: ast.AST) -> None:
        if _is_credential(key) and not isinstance(value, ast.Constant):
            out.append((key.lineno, key.value, node, holder))

    def walk_target(target: ast.AST, value: ast.AST, node: ast.AST) -> None:
        if isinstance(target, ast.Subscript):
            add(target.slice, value, node, target.value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts) and not any(
                isinstance(e, ast.Starred) for e in target.elts
            ):
                for elt, val in zip(target.elts, value.elts, strict=True):
                    walk_target(elt, val, node)
            else:
                for elt in target.elts:
                    walk_target(elt, value, node)
        elif isinstance(target, ast.Starred):
            walk_target(target.value, value, node)

    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values, strict=True):
                if k is not None:
                    add(k, v, n, n)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                walk_target(t, n.value, n)
        elif isinstance(n, ast.AugAssign):
            if isinstance(n.target, ast.Subscript):
                add(n.target.slice, n.value, n, n.target.value)
        elif isinstance(n, ast.AnnAssign):
            if n.value is not None and isinstance(n.target, ast.Subscript):
                add(n.target.slice, n.value, n, n.target.value)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _SETTERS and len(n.args) == 2:
            add(n.args[0], n.args[1], n, n.func.value)
        elif isinstance(n, ast.Call) and _name(n.func) == "dict":
            for kw in n.keywords:
                if kw.arg and kw.arg.lower() in CREDENTIAL_HEADERS and not isinstance(kw.value, ast.Constant):
                    out.append((kw.value.lineno, kw.arg, n, n))
    return out


def analyze_source(src: str, filename: str = "<mem>", *, rule_id: str = "credential-plain-http") -> list[tuple[int, str]]:
    """``(line, detail)`` for every credential header in *src* that goes to a URL nothing here judges."""
    try:
        tree = ast.parse(src, filename=filename)
    except (SyntaxError, ValueError):
        return []
    writes = _writes(tree)
    if not writes:
        return []
    module = _Module(tree)
    lines = src.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return sorted({(line, f"the {header} header is given to a request whose URL may be plain http")
                   for line, header, node, holder in writes
                   if not _silenced(lines, rule_id, line) and not module.safe(node, holder)})


def scan(root: Path, paths: list[str], exclude: tuple[str, ...], rule_id: str) -> list[tuple[str, int, str]]:
    """Hits as ``(relative path, line, detail)``."""
    hits: list[tuple[str, int, str]] = []
    for rel, fp in _selected_files(root, paths, exclude):
        try:
            text = fp.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            hits.append((rel, 1, f"cannot read file ({type(exc).__name__}), so credential headers were not checked"))
            continue
        try:
            hits += [(rel, line, detail) for line, detail in analyze_source(text, rel, rule_id=rule_id)]
        except RecursionError:  # an expression hundreds of terms deep, as in a generated file
            hits.append((rel, 1, "file is nested too deeply to read (RecursionError), so credential headers were not checked"))
    return hits
