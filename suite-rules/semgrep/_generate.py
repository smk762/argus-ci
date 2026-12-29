#!/usr/bin/env python3
"""Writes the two taint rules from one shared source definition. Run after editing; commit the output."""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAFE_TYPES = ["int", "float", "bool", "UUID", "uuid.UUID", "datetime", "date"]


def _not_inside(sig: str) -> list[str]:
    out = []
    for kw in ("def", "async def"):
        out.append(f"          - pattern-not-inside: |\n              {kw} $FUNC(..., {sig}, ...):\n                ...")
    return out


def sources() -> str:
    lines = [
        "    pattern-sources:",
        "      # Parameters of a web route handler (FastAPI / Starlette / Flask style decorators),",
        "      # except injected dependencies (Depends) and parameters typed as numbers, bools, UUIDs or dates.",
        "      - patterns:",
        "          - pattern-either:",
        "              - pattern-inside: |",
        "                  @$APP.$METHOD(...)",
        "                  def $FUNC(..., $PARAM, ...):",
        "                    ...",
        "              - pattern-inside: |",
        "                  @$APP.$METHOD(...)",
        "                  async def $FUNC(..., $PARAM, ...):",
        "                    ...",
        "          - metavariable-regex:",
        "              metavariable: $METHOD",
        "              regex: ^(get|post|put|patch|delete|api_route|route|websocket)$",
    ]
    for sig in ("$PARAM = Depends(...)", "$PARAM: $T = Depends(...)", "$PARAM: Annotated[$T, Depends(...)]",
                "$PARAM: Request", "$PARAM: BackgroundTasks", "$PARAM: Response"):
        lines += _not_inside(sig)
    for t in SAFE_TYPES:
        lines += _not_inside(f"$PARAM: {t}") + _not_inside(f"$PARAM: {t} = $D")
    lines += [
        "          - focus-metavariable: $PARAM",
        "      # Request objects (Flask, Starlette)",
        "      - pattern-either:",
        "          - pattern: flask.request.$ATTR",
        "          - pattern: request.args",
        "          - pattern: request.form",
        "          - pattern: request.values",
        "          - pattern: request.files",
        "          - pattern: request.query_params",
        "          - pattern: request.path_params",
        "          - pattern: request.headers",
        "          - pattern: request.cookies",
        "          - pattern: request.url",
        "          - pattern: await request.json()",
        "          - pattern: await request.form()",
        "          - pattern: await request.body()",
        "          - pattern: request.stream()",
        "          - pattern: request.get_json(...)",
        "          - pattern: request.json",
        "          - pattern: request.data",
        "          - pattern: request.get_data(...)",
        "          - pattern: request.base_url",
        "          - pattern: request.full_path",
        "          - pattern: request.host",
        "          - pattern: request.view_args",
    ]
    return "\n".join(lines)


# A rejecting guard: `if <cond>: raise / abort / return`, with the code after it in scope.
REJECTS = ("raise ...", "abort(...)", "flask.abort(...)", "return ...")  # `return ...` also matches a bare return


# The check dominates the reject when it is the whole test or a direct `or` operand: surviving
# means that operand was false. An `and` operand does not (`if flag and bad(x): raise` falls
# through while x is bad), and a further `not` flips the test. `<... c ...>` matches both.
_GUARD_FORMS = (
    "if {c}:",
    "if {c} or ...:",
    "if ... or {c}:",
    "if ... or {c} or ...:",
)


# A statement in the guard's block that assigns $X, at any depth, and the code after it. A compound statement counts
# from its top: a loop runs again with the new value, and the code after an `if` or a `with` sees it.
def _nested(stmt: str) -> tuple[str, ...]:
    """`stmt` and the code after it, where `stmt` is a statement of the block or sits one level down in a compound
    statement of it."""
    body = f"    ...\n    {stmt}\n    ..."
    return (
        f"{stmt}\n...",
        *(f"{head}\n{body}\n..." for head in ("if $COND:", "for $I in $S:", "async for $I in $S:", "while $W:",
                                               "with $W:", "with $W as $A:", "async with $W:", "async with $W as $A:")),
        f"if $COND:\n    ...\nelse:\n{body}\n...",
        *(f"try:\n{body}\n{h}\n    ...\n..." for h in ("except $E:", "except $E as $N:", "except:", "finally:")),
        *(f"try:\n    ...\n{h}\n{body}\n..." for h in ("except $E:", "except $E as $N:", "except:", "finally:")),
    )


_ASSIGNED = _nested("$X = $V")


def _indent(text: str, n: int) -> str:
    return "\n".join(" " * n + line for line in text.splitlines())


def _not_after_assignment(anchors: list[str], extra_assigned: tuple[str, ...] = ()) -> str:
    """A `pattern-not-inside` for the code from an assignment to $X on, where one of `anchors` puts that assignment
    after the check.

    Only from the assignment, not from the check: the reads between keep it. The region starts at the statement in the
    check's block that holds the assignment (an `if`, a loop, ...), so a loop that assigns is cleared from its top: it
    runs again with the new value.
    """
    assigned = (*_ASSIGNED, *(f"{r}\n..." for r in extra_assigned))
    return ("          - pattern-not-inside:\n              patterns:\n                - pattern-either:\n"
            + "\n".join(f"                    - pattern-inside: |\n{_indent(r, 24)}" for r in assigned)
            + "\n                - pattern-either:\n"
            + "\n".join(f"                    - pattern-inside: |\n{_indent(a, 24)}" for a in anchors))


def _guard(conds: list[str], comment: str, where: str = "", rejects: tuple[str, ...] = REJECTS) -> str:
    """A sanitizer for $X after a rejecting guard that one of `conds` dominates.

    Only the code after the `if` is cleared. Its body runs when the check failed
    (`if X not in cache: return FileResponse(root / X)`), so X is still unchecked there; the else
    branch is left out with it. And only until X is assigned again: `X = other` after the guard is
    a value the guard never saw.
    """
    out = [f"      # {comment}", "      - patterns:", "          - pattern-either:"]
    after = []
    anchors = []
    for c in conds:
        for form in _GUARD_FORMS:
            test = form.format(c=c)
            for rej in rejects:
                out.append(f"              - pattern-inside: |\n                  {test}\n"
                           f"                      ...\n                      {rej}\n                  ...")
            after.append(f"          - pattern-not-inside: |\n              {test}\n                  ...")
            anchors.append(f"{test}\n    ...\n...\n$X = $V\n...")
    return "\n".join(out + after + [_not_after_assignment(anchors)]) + where + "\n          - pattern: $X"


def _commonpath(x: str) -> list[str]:
    """`commonpath([..., x, ...])` differing from the root, either way round."""
    return [f"os.path.commonpath([..., {x}, ...]) != $B", f"$B != os.path.commonpath([..., {x}, ...])"]


# `$X = <path>.resolve()` earlier in the block: $X holds a resolved path, so a containment check on it counts.
_RESOLVED = "\n          - pattern-inside: |\n              $X = $R.resolve(...)\n              ..."

# realpath() follows symlinks, so commonpath() over its result means containment. abspath() and normpath() only
# collapse `..` in the text: a symlink under the root still leads out.
_NORMALISED = "\n          - metavariable-regex:\n              metavariable: $NORM\n              regex: ^realpath$"


# What `C` in `if X in C:` must look like for its body to count as checked: a name that says it is an
# allow-list (`ALLOWED`, `allowed_hosts`, `permitted`, `SAFE_NAMES`), or a literal container. A cache, a
# `seen` set, `KNOWN`, or a list loaded at runtime holds whatever was put in it.
# The deny words count from the start of a word of the name, so `allowed_accounts` (`un`) and `allowed_discs` (`dis`) are
# allow-lists, while `KNOWN_UNSAFE` and `hosts_disallowed` are not.
_DENY_NAME = (r"(?!(?:\w*_)?(?i:den(?:y|ied)|forbid|reject|(?:ban|banned|block|blocked|blocklist)(?:_|$)"
              r"|dis(?:allow|permit)|un(?:allow|permit|safe)))")
# The allow words start a word of the name too (`SHALLOW_CACHE` is no allow-list), and `safe` is a whole one:
# `safetensors_seen` and `SAFETENSORS` name a file format.
_ALLOW_WORD = r"(?:(?i:allow|permit)|SAFE(?:LIST)?(?![A-Z0-9])|[Ss]afe(?:list)?(?![a-z0-9]))"
ALLOWLIST_NAME = (
    r"^(?:(?:.*\.)?" + _DENY_NAME + r"(?:[A-Z0-9_]*_|[a-z0-9_]+_)?" + _ALLOW_WORD + r"\w*"
    r"|[\[\{\(][\s\S]*|(?:frozenset|set|tuple)\([\s\S]*)$"
)

# A local assigned a non-empty literal container (`models = {"a.glb": 1}`) in the same function, not reassigned
# before the check. An empty or module-level container (`cache = {}`) is filled at runtime, so it is no allow-list.
# `(...)` would be any parenthesised expression, so a tuple is `($LE, ...)`. The names are the literal's own: one
# shared with a pattern beside it (`$X = $V`, `except $E:`) would have to be the same code there.
_LITERALS = ("{$LK: $LV, ...}", "{$LE, ...}", "[$LE, ...]", "($LE, ...)")
# What makes a local `$C` something other than the literal it was assigned, besides a plain `$C = other`.
_CONTAINER_CHANGES = ("$C += $V", "$C |= $V", "del $C")
# A plain `$C = other` is also read at any depth, in any statement after the literal: _nested lists neither a `try`
# whose handler names a tuple of exceptions, nor one with an `else`, nor a `match` arm. The region is the rest of
# the literal's block, as before the check was ordered, so a reassignment after the check counts too. The literal's
# names are this form's own, as _LITERALS' are.
_REASSIGNED_AFTER = tuple(f"$C = {lit.replace('$L', '$R')}\n...\n$C = $NEW\n..." for lit in _LITERALS)


def _local_literal_container() -> str:
    """`$C` is a non-empty literal assigned in this function and not rebound since."""
    # The literal is assigned in this function, ahead of the check: the read is in the code that follows `$C = <literal>`.
    # An assignment after the check, or one only in the function at large, says nothing about `$C` at the check.
    local = ["          - pattern-either:"]
    local += [f"              - pattern-inside: |\n                  {d} $FN(...):\n                      ...\n"
              f"                      $C = {lit}\n                      ..."
              for lit in _LITERALS for d in ("def", "async def")]
    local += ["          - pattern-either:"]
    local += [f"              - pattern-inside: |\n                  $C = {lit}\n                  ..." for lit in _LITERALS]
    # And `$C` is still that literal: not past a statement that rebinds it to something else, augments it or deletes
    # it, at the top of a block or one level down (_nested), nor after a reassignment at any depth
    # (_REASSIGNED_AFTER). Another non-empty literal is still an allow-list.
    local += ["          - pattern-not-inside:\n              patterns:\n                - pattern-either:"]
    local += [f"                    - pattern-inside: |\n{_indent(form, 24)}"
              for form in (*_nested("$C = $NEW"), *_REASSIGNED_AFTER)]
    local += ["                - metavariable-pattern:\n                    metavariable: $NEW\n                    patterns:"]
    local += [f"                      - pattern-not: \"{lit.replace('$L', '$N')}\"" for lit in _LITERALS]
    local += ["          - pattern-not-inside:\n              pattern-either:"]
    local += [f"                - pattern-inside: |\n{_indent(form, 20)}" for stmt in _CONTAINER_CHANGES for form in _nested(stmt)]
    return "\n".join(local)


# Rebinding forms inside an allow-list body beyond plain `$X = $V`.
_EXTRA_REBIND_STMTS = (
    "$X += $V",
    "$X, ... = $V",
    "..., $X = $V",
    "for $X in $V:\n    ...",
    "async for $X in $V:\n    ...",
    "if ($X := $V):\n    ...",
    "while ($X := $V):\n    ...",
    "$Y = ($X := $V)",
    "$F(..., ($X := $V), ...)",
)

# `with ... as $X` / `except ... as $X` cannot share `$X` with `if $X in $C:` in Semgrep's
# pattern-inside, so they are matched with `$Z` and compared via metavariable-comparison.
_AS_REBINDS = (
    "with $V as $Z:\n    ...",
    "async with $V as $Z:\n    ...",
    "try:\n    ...\nexcept $E as $Z:\n    ...",
)


def _not_after_as_rebind(forms: tuple[str, ...]) -> str:
    inners = []
    for r in _AS_REBINDS:
        pat = f"{r}\n..."
        inners.append(f"                    - pattern-inside: |\n{_indent(pat, 24)}")
    anchors = []
    for form in forms:
        for r in _AS_REBINDS:
            pat = f"{form}\n    ...\n{_indent(r, 4)}"
            anchors.append(f"                    - pattern-inside: |\n{_indent(pat, 24)}")
    return (
        "          - pattern-not-inside:\n              patterns:\n                - pattern-either:\n"
        + "\n".join(inners) + "\n"
        + "                - pattern-either:\n"
        + "\n".join(anchors) + "\n"
        + "                - metavariable-comparison:\n"
        + "                    comparison: str($X) == str($Z)"
    )


def _in_allowlist_body() -> str:
    """The body of `if X in ALLOWED` when that check dominates and the if has no else, and the container is an
    allow-list (ALLOWLIST_NAME, or a local literal): one block for each kind.

    Inside the body an `and` operand is true; an `or` operand is not (`if X in ALLOWED or flag`),
    and a negated test is the complement. The else branch is the complement too. Only until X is assigned again in
    the body, as after a guard.
    """
    forms = (
        "if $X in $C:",
        "if $X in $C and ...:",
        "if ... and $X in $C:",
        "if ... and $X in $C and ...:",
    )

    def block(comment: str, container: str) -> list[str]:
        lines = [f"      # {comment}", "      - patterns:", "          - pattern-either:"]
        for form in forms:
            lines.append(f"              - pattern-inside: |\n                  {form}\n                      ...")
        for form in forms:
            lines.append("          - pattern-not-inside: |\n"
                         f"              {form}\n                  ...\n              else:\n                  ...")
        # Any rebinding of `X` in the body is a value the check never saw.
        anchors = []
        for form in forms:
            for r in ("$X = $V", *_EXTRA_REBIND_STMTS):
                tail = "" if r.endswith("...") else "\n    ..."
                anchors.append(f"{form}\n    ...\n{_indent(r, 4)}{tail}")
        lines.append(_not_after_assignment(anchors, extra_assigned=_EXTRA_REBIND_STMTS))
        lines.append(_not_after_as_rebind(forms))
        return [*lines, container, "          - pattern: $X"]

    named = ("          - metavariable-regex:\n              metavariable: $C\n"
             f"              regex: '{ALLOWLIST_NAME}'")
    return "\n".join([
        *block("The body of `if X in ALLOWED`, when that check dominates and the if has no else, and the container\n"
               "      # is an allow-list: an allow-named name or a literal. `if url in cache:` is not one.",
               named),
        *block("The same, when the container is a function's own non-empty literal, not reassigned since.",
               _local_literal_container()),
    ])


# request-url-outbound's validators: callee names, anchored on the function's own name (the last dotted part).
# Validators that raise on a bad value clear it by side effect; predicates only count inside a rejecting guard.
# `_or_404` counts for a lookup only (`get_or_404`, `get_object_or_404`, `first_or_404`): the value named a stored
# record or the call raised. `fetch_or_404(url)` and `load_or_404(url)` say nothing about the URL, and may fetch it.
# The path rules don't trust names: they take argus_cortex.fs's functions only (_CORTEX_VALIDATORS).
_PREDICATE_DENY = (
    r"(?!(?:\w*_)?(?i:not_|den(?:y|ied)|forbid|reject|(?:ban|banned|block|blocked|blocklist)(?:_|$)"
    r"|dis(?:allow|permit)|invalid|un(?:allow|permit|safe)))"
)
RAISING_VALIDATOR = r"^(.*\.)?(validate_\w+|ensure_(safe|valid|allowed|within|under)\w*|require_(safe|valid|allowed|within|under)\w*|resolve_under\w*|(get|find|lookup)(_\w+)?_or_404|(first|one)_or_404)$"
PREDICATE = (
    r"^(.*\.)?" + _PREDICATE_DENY
    + r"(is_(?:\w*_)?(safe|valid|allowed|permitted|within|under_root)\w*"
    + r"|\w+_is_(safe|valid|allowed)|allowed_\w+|\w+_(allowed|permitted))$"
)

# Werkzeug's safe_join (and Flask's re-export) returns None for a path that leaves the root; it never raises.
WERKZEUG_SAFE_JOIN = ("werkzeug.utils.safe_join", "werkzeug.security.safe_join", "flask.safe_join",
                      "flask.helpers.safe_join")

_FS = "argus_cortex.fs"

# The URL rule's validators, by name: by-side-effect clearing only applies to calls whose return value
# is not captured or branched on (an expression statement or direct argument, not `ok = validate_url(url)`
# or `if validate_url(url):`).
_NAMED_VALIDATORS = """      # A validator call that raises on a bad value clears its argument from then on.
      # Excluded when captured (`ok = validate_url(url)`), branched on (`if validate_url(url):`), or returned.
      - by-side-effect: true
        patterns:
          - pattern: $F(..., $X, ...)
          - pattern-not-inside: $Y = $F(..., $X, ...)
          - pattern-not-inside: '$Y: $T = $F(..., $X, ...)'
          - pattern-not-inside: |
              if $F(..., $X, ...):
                  ...
          - pattern-not-inside: |
              if not $F(..., $X, ...):
                  ...
          - pattern-not-inside: return $F(..., $X, ...)
          - metavariable-regex:
              metavariable: $F
              regex: """ + RAISING_VALIDATOR + "\n" + "\n".join(
    f"          - pattern-not: {c}(...)" for c in WERKZEUG_SAFE_JOIN) + """
          - focus-metavariable: $X
      # What a captured call returns is checked too: `target = validate_url(url)`, `node = get_or_404(id)`. Without
      # taint_assume_safe_functions the argument's taint would reach it. Not when an argument makes a call other than
      # str(): a sink there (`body = validate_response(requests.get(url))`) runs before the check, and would be cleared too.
      - patterns:
          - pattern: $F($...ARGS)
          - pattern-either:
              - pattern-inside: $Y = $F(...)
              - pattern-inside: '$Y: $T = $F(...)'
          - metavariable-regex:
              metavariable: $...ARGS
              regex: '^(?![\\s\\S]*(?<!\\w)(?!str\\()\\w+\\s*\\()'
          - metavariable-regex:
              metavariable: $F
              regex: """ + RAISING_VALIDATOR + "\n" + "\n".join(
    f"          - pattern-not: {c}(...)" for c in WERKZEUG_SAFE_JOIN)

# The path rules' validators: argus_cortex.fs's own functions, resolved through the imports (`from argus_cortex.fs
# import safe_join`, `from argus_cortex import fs`, an alias). They raise PathRefused on a value outside the root, so it
# is clean from then on. A local function named safe_join, or another package's, is not one of them (ai-code-auditor
# #771): a name says nothing about what the function checks.
_CORTEX_VALIDATORS = f"""      # argus_cortex.fs's own functions, import-aware; a function of the same name from anywhere else clears nothing.
      - by-side-effect: true
        patterns:
          - pattern-either:
              - pattern: {_FS}.safe_join($R, ..., $X, ...)
              - pattern: {_FS}.safe_name($X, ...)
              - pattern: {_FS}.safe_basename($X, ...)
          - focus-metavariable: $X"""


# Ways an except handler leaves, so the code after the try runs only when nothing was caught.
_LEAVES = ("raise", "raise ...", "raise $EXC from $CAUSE", "abort(...)", "flask.abort(...)", "return ...", "continue", "break",
           "sys.exit(...)")


def _not_swallowed() -> str:
    """Keeps a raising call from counting as a check for the code after a `try` that catches its ValueError and goes on.

    A handler that leaves is fine, and so is a try with an `else`: that runs only when nothing was raised. One block per
    way to write the handler, so a second handler that leaves (`except KeyError: raise`) does not excuse this one.
    """
    catches = "^(ValueError|Exception|BaseException)$"
    named = ("              - metavariable-regex:\n                  metavariable: $E\n"
             f"                  regex: {catches}")
    heads = [("except $E:", named), ("except $E as $N:", named), ("except:", "")]
    for e in ("ValueError", "Exception"):
        heads += [(f"except (..., {e}, ...):", ""), (f"except (..., {e}, ...) as $N:", "")]
    out = []
    for head, where in heads:
        body = f"try:\n    ...\n{head}\n    ..."
        out.append("          - pattern-not-inside:\n              patterns:\n                - pattern: |\n" + _indent(body, 24))
        out += ["                - pattern-not: |\n" + _indent(f"{body}{tail}", 24)
                for tail in (*(f"\n    {leave}" for leave in _LEAVES), "\nelse:\n    ...")]
        if where:
            out.append(_indent(where, 2))
    return "\n".join(out)


def _checked_in_try(call: str, where: str = "") -> str:
    """The rest of the block after a raising *call*: reached only when it did not raise, whatever a handler does."""
    anchors = [call, f"$OUT = {call}"]
    return ("      - patterns:\n          - pattern-either:\n"
            + "\n".join(f"              - pattern-inside: |\n                  {a}\n                  ..." for a in anchors)
            + "\n" + _not_after_assignment([f"{a}\n...\n$X = $V\n..." for a in anchors]) + where
            + "\n          - pattern: $X")


def _sanitizers(validators: str, predicate_guard: str, rejects: tuple[str, ...] = REJECTS,
                extra: tuple[str, ...] = ()) -> str:
    no_swallow = _not_swallowed()
    return "\n".join([
    """    pattern-sanitizers:
      - pattern: int(...)
      - pattern: float(...)
      # basename('..') and Path('..').name are '..', so neither confines a path.
""" + validators + f"""
      # relative_to raises ValueError when the resolved path is outside the root;
      # a try/except that swallows the error without leaving does not confine the path.
      - by-side-effect: true
        patterns:
          - pattern: $X.resolve(...).relative_to(...)
{no_swallow}
          - focus-metavariable: $X
      # The same on a path that was resolved when it was assigned: `p = (root / X).resolve()`, `p.relative_to(root)`.
      - by-side-effect: true
        patterns:
          - pattern-inside: |
              $X = $R.resolve(...)
              ...
          - pattern: $X.relative_to(...)
{no_swallow}
          - focus-metavariable: $X""",
    "      # The rest of the try body after either call: it runs only when nothing was raised.",
    _checked_in_try("$X.resolve(...).relative_to(...)"),
    _checked_in_try("$X.relative_to(...)", _RESOLVED),
    *extra,
    _guard(["not $X.resolve(...).is_relative_to(...)", "$X.resolve(...).parent != $B", "$B != $X.resolve(...).parent",
            *_commonpath("$X.resolve(...)"), *_commonpath("str($X.resolve(...))")],
           "A containment guard: `if not X.resolve().is_relative_to(root): raise`, or the parent / commonpath form.\n"
           "      # Neither is_relative_to() nor commonpath() collapses `..`, so the path they see must be resolved:\n"
           "      # `if not X.is_relative_to(root)` on an unresolved X passes root / '../../etc/passwd'.", rejects=rejects),
    _guard(["not $X.is_relative_to(...)", "$X.parent != $B", "$B != $X.parent", *_commonpath("$X"), *_commonpath("str($X)")],
           "The same guard on a path resolved when it was assigned: `p = (root / X).resolve()`, then\n"
           "      # `if not p.is_relative_to(root): raise`. resolve() alone confines nothing, so p stays tainted until here.",
           _RESOLVED, rejects=rejects),
    _guard(_commonpath("os.path.$NORM($X)"),
           "commonpath() over the normalised path: `if os.path.commonpath([root, os.path.realpath(X)]) != root`.",
           _NORMALISED, rejects=rejects),
    _guard([f"{c}($BASE, ..., $X, ...) is None" for c in WERKZEUG_SAFE_JOIN],
           "Werkzeug's safe_join returns None for a path outside the root: `if safe_join(root, X) is None: abort(404)`.",
           rejects=rejects),
    predicate_guard,
    _guard(["$X not in $C"], "An allow-list guard: `if X not in ALLOWED: raise`. A membership test that rejects nothing\n"
           "      # (`if url in cache: ...`, `if name not in seen: seen.add(name)`) is not one. `$C` must be an\n"
           "      # allow-list name or a literal, the same constraint as the `if X in ALLOWED` body.",
           "\n          - metavariable-regex:\n              metavariable: $C\n              regex: '" + ALLOWLIST_NAME + "'",
           rejects=rejects),
    _guard(["$X not in $C"], "The same guard when `$C` is a function's own non-empty literal, not reassigned since.",
           "\n" + _local_literal_container(),
           rejects=rejects),
    _in_allowlist_body(),
    ])


# The URL rule keeps its validators by name (they check URLs, not paths).
SANITIZERS = _sanitizers(
    _NAMED_VALIDATORS,
    _guard(["not $F(..., $X, ...)"], "A predicate validator as a rejecting guard: `if not is_safe(X): abort(400)`.",
           "\n          - metavariable-regex:\n              metavariable: $F\n              regex: " + PREDICATE))

# Reading a value back from a containment check: the body of `if is_within(root, p):` with no else, and the rest of a
# condition the check short-circuits (`if not p.resolve().is_relative_to(root) or not p.is_dir(): return`).
_WITHIN_BODY = f"""      # The body of `if is_within(root, p):` or `if is_within(root, p) and ...:`, when the if has no else.
      - patterns:
          - pattern-either:
              - pattern-inside: |
                  if {_FS}.is_within(..., $X):
                      ...
              - pattern-inside: |
                  if {_FS}.is_within(..., $X) and ...:
                      ...
          - pattern-not-inside: |
              if {_FS}.is_within(..., $X):
                  ...
              else:
                  ...
          - pattern-not-inside: |
              if {_FS}.is_within(..., $X) and ...:
                  ...
              else:
                  ...
          - pattern: $X
      # The rest of a condition the containment check short-circuits:
      # `if not p.resolve().is_relative_to(root) or not p.is_dir(): return`.
      - patterns:
          - pattern-either:
              - pattern-inside: not $X.resolve(...).is_relative_to(...) or ...
              - pattern-inside: $X.resolve(...).is_relative_to(...) and ...
              - pattern-inside: not {_FS}.is_within(..., $X) or ...
              - pattern-inside: {_FS}.is_within(..., $X) and ...
              - pattern-inside: $X.resolve(...).parent != $B or ...
              - pattern-inside: $B != $X.resolve(...).parent or ...
              - pattern-inside: $X.resolve(...).parent == $B and ...
              - pattern-inside: $B == $X.resolve(...).parent and ...
          - pattern: $X
      # The same on a path resolved when it was assigned:
      # `p = (root / X).resolve()`, `if not p.is_relative_to(root) or not p.is_file(): raise`.
      - patterns:
          - pattern-either:
              - pattern-inside: not $X.is_relative_to(...) or ...
              - pattern-inside: $X.is_relative_to(...) and ...
              - pattern-inside: $X.parent != $B or ...
              - pattern-inside: $B != $X.parent or ...
              - pattern-inside: $X.parent == $B and ...
              - pattern-inside: $B == $X.parent and ...{_RESOLVED}
          - pattern: $X"""


def _path_sanitizers(rejects: tuple[str, ...]) -> str:
    """The path rules' sanitizers: cortex's fs functions (import-aware), its is_within as a guard, and the hand-written
    containment checks on the resolved path."""
    return _sanitizers(
        _CORTEX_VALIDATORS,
        _guard([f"not {_FS}.is_within(..., $X)"],
               "cortex's is_within as a rejecting guard: `if not is_within(root, p): raise`.", rejects=rejects),
        rejects, (_WITHIN_BODY,))


PATH_SANITIZERS = _path_sanitizers(REJECTS)

# Calls taint_assume_safe_functions would otherwise clear although their result is the value they were given.
# The method names are listed, not a regex: semgrep 1.180 fails the whole file (String.sub) on a
# metavariable-regex inside the propagator's metavariable-pattern.
# A method on the value itself: resolve() follows '..' out of the root, and trimming or re-casing a string
# confines nothing.
_RECEIVER_KEEPS = ("resolve", "absolute", "expanduser", "as_posix", "strip", "lstrip", "rstrip", "lower", "upper",
                   "casefold", "replace", "removeprefix", "removesuffix", "encode", "decode", "joinpath", "with_name",
                   "with_stem", "with_suffix")
# A conversion or constructor that takes the value as an argument.
_CONVERTS = r"^(str|bytes|os\.fspath|os\.fsencode|os\.fsdecode|(.*\.)?(Pure)?(Posix|Windows)?Path)$"
# A method on something else that builds its result from the argument.
_ARGUMENT_KEEPS = ("joinpath", "with_name", "with_stem", "with_suffix", "format", "join")

# taint_assume_safe_functions would swallow these calls. They pass '..' through (resolve() follows
# it out of the root), so the argument's taint has to reach the result. by-side-effect is false so
# the function itself is not tainted for a later call with a safe argument.
PROPAGATORS = r"""    pattern-propagators:
      - by-side-effect: false
        patterns:
          - pattern: $F($X)
          - focus-metavariable: $F
          - metavariable-regex:
              metavariable: $F
              regex: ^(.*\.)?basename$
        from: $X
        to: $F
      - by-side-effect: false
        patterns:
          - pattern: $F($X).name
          - focus-metavariable: $F
          - metavariable-regex:
              metavariable: $F
              regex: ^(.*\.)?(Pure)?(Posix|Windows)?Path$
        from: $X
        to: $F
      - by-side-effect: false
        patterns:
          - pattern: $F(...)
          - metavariable-pattern:
              metavariable: $F
              pattern-either:
""" + "".join(f"                - pattern: $X.{m}\n" for m in _RECEIVER_KEEPS) + r"""          - focus-metavariable: $F
        from: $X
        to: $F
      # Converting keeps the value: str(root / X), os.fspath(p), Path(X), Path(root, X).
      - by-side-effect: false
        patterns:
          - pattern: $F(..., $X, ...)
          - focus-metavariable: $F
          - metavariable-regex:
              metavariable: $F
              regex: """ + _CONVERTS + r"""
        from: $X
        to: $F
      # Building from an argument keeps it: root.joinpath(X), p.with_name(X), "/srv/{}".format(X), "/".join(parts).
      - by-side-effect: false
        patterns:
          - pattern: $F(..., $X, ...)
          - metavariable-pattern:
              metavariable: $F
              pattern-either:
""" + "".join(f"                - pattern: $R.{m}\n" for m in _ARGUMENT_KEEPS) + r"""          - focus-metavariable: $F
        from: $X
        to: $F
      # Joining or normalising keeps what the caller sent: os.path.join(root, "/etc/passwd") drops root, '..'
      # survives normpath and abspath, and urljoin(base, "http://elsewhere/") drops base.
      - by-side-effect: false
        patterns:
          - pattern: $F(..., $X, ...)
          - metavariable-pattern:
              metavariable: $F
              patterns:
                - pattern-either:
""" + "".join(f"                    - pattern: {m}.{f}\n" for m in ("os.path", "posixpath", "ntpath")
              for f in ("join", "normpath", "abspath", "realpath", "expanduser")) + """\
                    - pattern: urllib.parse.urljoin
          - focus-metavariable: $F
        from: $X
        to: $F
"""


# Path methods that touch the filesystem.
_PATH_METHODS = ("open", "read_text", "read_bytes", "write_text", "write_bytes", "unlink", "rmdir", "mkdir", "rename",
                 "touch", "symlink_to", "hardlink_to", "iterdir", "glob", "rglob")


def _path_sinks(requires: str = "", methods: tuple[str, ...] = _PATH_METHODS, extra: tuple[str, ...] = (),
                any_path_method: bool = True) -> str:
    """The filesystem sinks. *requires* puts a taint label on them; *extra* adds call patterns. *any_path_method*
    counts every method of `Path(P)`, `resolve()` included; without it only *methods* do."""
    head = f"      - requires: {requires}\n        patterns:\n" if requires else "      - patterns:\n"
    return ("""    pattern-sinks:
      # Where the path is used, not where it is built: code often builds a path and checks it
      # before touching the filesystem.
""" + head + """          - pattern-either:
              - pattern: open($P, ...)
              - pattern: open(file=$P, ...)
              - pattern: io.open($P, ...)
              - pattern: io.open(file=$P, ...)
              - pattern: open(Path($P), ...)
              - pattern: os.open($P, ...)
              - pattern: os.open(path=$P, ...)
              - pattern: os.remove($P)
              - pattern: os.unlink($P)
              - pattern: os.stat($P, ...)
              - pattern: os.lstat($P, ...)
              - pattern: os.listdir($P, ...)
              - pattern: os.scandir($P, ...)
              - pattern: os.mkdir($P, ...)
              - pattern: os.makedirs($P, ...)
              - pattern: os.rmdir($P, ...)
              - pattern: os.path.exists($P)
              - pattern: os.path.isfile($P)
              - pattern: os.path.isdir($P)
              - pattern: os.path.islink($P)
              - pattern: os.rename($P, ...)
              - pattern: os.rename($A, $P, ...)
              - pattern: os.replace($P, ...)
              - pattern: os.replace($A, $P, ...)
              - pattern: shutil.$FN($P, ...)
              - pattern: shutil.$FN($A, $P, ...)
              - pattern: FileResponse($P, ...)
              - pattern: FileResponse(path=$P, ...)
              - pattern: send_file($P, ...)
              - pattern: send_file(path_or_file=$P, ...)
              - pattern: send_from_directory($D, $P, ...)
              - pattern: send_from_directory(..., path=$P, ...)
""" + ("              - pattern: Path($P).$M(...)\n" if any_path_method else "") + "".join(f"              - pattern: {e}\n" for e in extra) + """              - patterns:
                  - pattern: $P.$M(...)
                  - metavariable-regex:
                      metavariable: $M
                      regex: ^(""" + "|".join(methods) + """)$
              # Path.replace(dst) takes one argument; excluding 2-arg s.replace(old, new) avoids false positives on strings.
              - pattern: $P.replace($DST)
              # Receiver-side link creation (symlink_to / hardlink_to) is in _PATH_METHODS above. Here $P is the
              # destination of a move (src.rename(dst) / replace) or the target of a link (link.symlink_to(target) /
              # hardlink_to), which exposes whatever file $P names. One argument for rename/replace/hardlink_to so
              # `s.replace(old, new)` on a string is not one.
              - patterns:
                  - pattern: $R.$M($P)
                  - metavariable-regex:
                      metavariable: $M
                      regex: ^(rename|replace|hardlink_to)$
              - pattern: $R.symlink_to($P, ...)
          - focus-metavariable: $P""")


# Request-path sinks include probes and listings: `os.stat(request_path)` is an existence oracle.
_PATH_SINK_EXTRA = ("os.path.exists($P)", "os.path.isfile($P)", "os.path.isdir($P)", "os.path.getsize($P)",
                    "os.path.lexists($P)", "os.stat($P, ...)", "os.lstat($P)", "os.listdir($P)", "os.scandir($P)",
                    "os.walk($P)", "os.makedirs($P, ...)", "os.mkdir($P, ...)", "os.chmod($P, ...)")
PATH_SINKS = _path_sinks("", (*_PATH_METHODS, "exists", "is_file", "is_dir", "stat", "lstat"), _PATH_SINK_EXTRA)


_CLIENT = "(?i).*(client|session|http).*"
# Methods whose first positional argument is the URL. `request(method, url)` and `stream(method, url)`
# are not among them: binding `$M` to either would treat the method string as the URL and miss the real one.
_URL_FIRST = "^(get|post|put|patch|delete|head|options)$"
# Calls that take the method first and the URL second. requests has no stream().
_URL_SECOND = ("request", "stream")
_URL_SECOND_CALLS = ("requests.request", "httpx.request", "httpx.stream")


def _url_calls(arg: str) -> str:
    """`- pattern-either:` over the outbound calls, with `arg` as the URL.

    `get`/`post`/etc take the URL first, and so does `url=`. `request(method, url)`, `stream(method, url)`
    and the same two on a client take it second, and `Client.request(method=..., url=...)` names both.
    `urlopen(url=...)` is the keyword form of both urlopen spellings.
    """
    out = ["          - pattern-either:"]
    for call in ("requests.$M", "httpx.$M"):
        out += [
            "              - patterns:",
            f"                  - pattern: {call}({arg}, ...)",
            "                  - metavariable-regex:",
            "                      metavariable: $M",
            f"                      regex: {_URL_FIRST}",
            f"              - pattern: {call}(url={arg}, ...)",
        ]
    for call in _URL_SECOND_CALLS:
        out.append(f"              - pattern: {call}($METHOD, {arg}, ...)")
        out.append(f"              - pattern: {call}($METHOD, url={arg}, ...)")
    for call in ("urllib.request.urlopen", "urlopen"):
        out.append(f"              - pattern: {call}({arg}, ...)")
        out.append(f"              - pattern: {call}(url={arg}, ...)")
    out += [
        "              - patterns:",
        "                  - pattern-either:",
        f"                      - pattern: $C.$M({arg}, ...)",
        f"                      - pattern: $C.$M(url={arg}, ...)",
        "                  - metavariable-regex:",
        "                      metavariable: $C",
        f"                      regex: {_CLIENT}",
        "                  - metavariable-regex:",
        "                      metavariable: $M",
        f"                      regex: {_URL_FIRST}",
        "              - patterns:",
        "                  - pattern-either:",
        *(f"                      - pattern: $C.{m}({a}, ...)" for m in _URL_SECOND
          # The last is all keywords: a positional $METHOD never binds a `method=` keyword.
          for a in (f"$METHOD, {arg}", f"$METHOD, url={arg}", f"url={arg}")),
        "                  - metavariable-regex:",
        "                      metavariable: $C",
        f"                      regex: {_CLIENT}",
    ]
    return "\n".join(out)


TEMPLATES = ('f"..."', "$A + $B", "$S.format(...)")

# A literal prefix pins the host only when it is scheme, host and a slash. Anything short of that
# (`https://api.internal` + user, `f"https://{host}/x"`, `"http://{}".format(host)`) still chooses it.
# The authority ends at `/`, `?` or `#` (RFC 3986): `"https://api.example.com?next=" + url` pins it too.
_PINNED_PREFIX = r"""^[rRbBuU]*["'][a-zA-Z][a-zA-Z0-9+.-]*://[^/?#"'{]+[/?#]"""
_SLASH_LITERAL = r"""^[rRbBuU]*["']/"""
# Literal text that does not end the authority: anything but `/`, `?` or `#`, or the `://` after the scheme.
_LIT = r"""(?:[^/?#{}"']|://)"""
_AUTH = r"""[^/?#"'{}]"""  # the same after `://`
# A `{}` field takes the next positional argument, as do `{!r}`, `{:>8}`, `{.netloc}` and `{[host]}`; a named
# (`{host}`) or numbered (`{1}`) field does not. Allow one level of nested braces inside format specs (`{0:{w}}`).
_FIELD_TAIL = r"""(?:[^{}]|\{[^{}]*\})*"""
_AUTO_FIELD = rf"""\{{(?:[!:.\[]{_FIELD_TAIL})?\}}"""
_OTHER_FIELD = rf"""\{{[^{{}}!:.\[]{_FIELD_TAIL}\}}"""
# How many holes or placeholders ahead of the tainted one are told apart. Past that the whole template is the
# sink (_OVERFLOW_FSTRING, _OVERFLOW_FORMAT).
_HOLES = 4


def _unpinned_format(i: int) -> str:
    """A format string whose placeholder for positional argument *i* comes before the slash that ends the authority.

    `"{}/users/{}".format(BASE, uid)` pins the host for `uid` but not for `BASE`; `"https://{}/x"`,
    `"{}://{}/x"` and `"https://api.{}/x"` pin nothing. The placeholder is the i-th `{}` or `{i}`.
    """
    lit = f"(?:{_LIT}|{_OTHER_FIELD})*"
    auto = rf"""{lit}(?:{_AUTO_FIELD}{lit}){{{i}}}{_AUTO_FIELD}"""
    numbered = rf"""(?:{_LIT}|\{{{_FIELD_TAIL}\}})*\{{{i}(?:[!:.\[]{_FIELD_TAIL})?\}}"""
    return rf"""^[rRbBuU]*["'](?:{auto}|{numbered})"""


def _unpinned_fstring(k: int) -> str:
    """An f-string hole in the authority, with *k* holes between `://` and it. The hole is bound as $U.

    The hole has to be the one in the authority: `f"https://{HOST}/users/{uid}"` puts `uid` in the path.
    """
    return rf"""://{_AUTH}*(?:\{{[^{{}}]*\}}{_AUTH}*){{{k}}}\{{(?P<U>[^{{}}]+)\}}"""


# One argument's whole value: everything up to the `,` or `)` that ends it (or the `}` that ends a dict literal), with
# brackets nested up to three deep. A string literal is read whole, so a `,` or a bracket inside it ends nothing.
# The whole expression is the sink, not its first name: `host="api." + h` and `host=DEFAULT if not h else h` choose
# the host as much as `host=h`. A value nested deeper isn't read at all rather than read in part, so $U never binds a
# callee or a prefix. Taint still decides: under taint_assume_safe_functions a call's result (`str(h)`, `h.lower()`)
# carries none here, as everywhere in the rule.
_STR = r"""(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')"""
_FLAT = rf"""(?:[^()\[\]{{}}"']|{_STR})*"""


def _nest(inner: str) -> str:
    return rf"""(?:\({inner}\)|\[{inner}\]|\{{{inner}\}})"""


_INNER = _nest(rf"""(?:[^()\[\]{{}}"']|{_STR}|{_nest(_FLAT)})*""")  # kept apart: Python < 3.12 allows no backslash in an f-string's {}
_NESTED = _nest(rf"""(?:[^()\[\]{{}}"']|{_STR}|{_INNER})*""")
_ATOM = rf"""(?:[^,()\[\]{{}}"']|{_STR}|{_NESTED})"""
_VALUE = rf"""(?:[^,()\[\]{{}}"'\s]|{_STR}|{_NESTED}){_ATOM}*?(?=\s*[,)}}])"""
# `.format(` and the top-level arguments ahead of the one wanted, so the search never starts inside an argument: not at
# a same-named keyword in a nested call (`p=enc(host=a)`), a comparison (`id=1 if host == q else 2`) or an exponent
# (`n=2**k`).
_FORMAT_ARGS = rf"""\.format\(\s*(?:{_ATOM}+,\s*)*?"""


def _unpinned_keyword(k: int) -> str:
    """A `.format()` call whose (k+1)-th field is a named one in the authority; $U is the value that fills it.

    `"https://{host}/x/{id}".format(host=h, id=i)` binds `h`, not `i`, and so does `.format(**{"host": h, "id": i})`.
    Semgrep can't compare a keyword's name with text, so the regex reads the call's top-level arguments and finds the
    keyword (`=` not followed by `=`), or the key of a `**{...}` literal, by a backreference to the field's name.
    `(?!\\w)` keeps the whole name: `{host_url}` never backtracks to `host` and binds `host=`.
    """
    return (rf"""^[rRbBuU]*["']{_LIT}*(?:\{{[^{{}}]*\}}{_LIT}*){{{k}}}\{{([A-Za-z_]\w*)(?!\w)[^{{}}]*\}}"""
            rf"""[\s\S]*?{_FORMAT_ARGS}(?:\1\s*=(?!=)|\*\*\{{\s*(?:{_ATOM}+,\s*)*?["']\1["']\s*:)\s*(?P<U>{_VALUE})""")


# `**params` (or `**f(...)`) fills a named field in the authority. A `**{...}` literal is read key by key above.
_UNPINNED_KWARGS = (rf"""^[rRbBuU]*["']{_LIT}*(?:\{{[^{{}}]*\}}{_LIT}*)*?\{{[A-Za-z_]"""
                    rf"""[\s\S]*?{_FORMAT_ARGS}\*\*\s*(?P<U>(?!\{{){_VALUE})""")

# More holes in the authority than the blocks above tell apart: the whole template is the sink.
_OVERFLOW_FSTRING = rf"""://{_AUTH}*(?:\{{[^{{}}]*\}}{_AUTH}*){{{_HOLES}}}\{{"""
_OVERFLOW_FORMAT = rf"""^[rRbBuU]*["']{_LIT}*(?:\{{[^{{}}]*\}}{_LIT}*){{{_HOLES + 1}}}"""


def _right_concat() -> str:
    """`$L + $U` is a sink unless `$L` ends the authority, or a `"/..."` literal already closed it."""
    return f"""          - metavariable-pattern:
              metavariable: $ARG
              patterns:
                - pattern: $L + $U
                - pattern-not:
                    patterns:
                      - pattern: $L + $U
                      - metavariable-regex:
                          metavariable: $L
                          regex: {json.dumps(_PINNED_PREFIX)}
                - pattern-not:
                    patterns:
                      - pattern: ($A + $S) + $U
                      - metavariable-regex:
                          metavariable: $S
                          regex: {json.dumps(_SLASH_LITERAL)}
          - focus-metavariable: $U"""


URL_SINKS = "\n".join([
    """    pattern-sinks:
      # The URL itself is a sink. A template is too, unless a constant prefix ends the authority
      # (scheme, host and a slash). `f"https://{host}/x"`, `"http://{}".format(host)` and
      # `BASE + user` still choose the host; `f"https://api.example.com/{id}"` does not.
      - patterns:""",
    _url_calls("$U"),
    *(f"          - pattern-not: $F({kw}{t}, ...)" for t in TEMPLATES for kw in ("", "url=")),
    # request() and stream() hold the template second. Named, so a template body in `post(url, f"...")` is not one.
    *(f"          - pattern-not: $O.{m}($METHOD, {t}, ...)" for t in TEMPLATES for m in _URL_SECOND),
    """          - focus-metavariable: $U
      # A template whose tainted part leads (f"{U}/api", U + "/x").
      - patterns:""",
    _url_calls("$ARG"),
    """          - metavariable-pattern:
              metavariable: $ARG
              pattern-either:
                - pattern: f"{$U}..."
                - pattern: $U + $R
          - focus-metavariable: $U
      # An f-string hole before the authority-ending slash (f"https://{host}/x", f"https://api.{host}/x").
      - patterns:""",
    _url_calls("$ARG"),
    """          - metavariable-pattern:
              metavariable: $ARG
              patterns:
                - pattern: f"..."
                - pattern-either:""",
    *(f"                    - pattern-regex: {json.dumps(_unpinned_fstring(k))}" for k in range(_HOLES)),
    """          - focus-metavariable: $U
      # Appended on the right: a sink unless the left side provably ends the authority.
      - patterns:""",
    _url_calls("$ARG"),
    _right_concat(),
    # format(): the argument whose placeholder is not after a prefix that ends the authority.
    *(part for i in range(_HOLES) for part in (
        "      - patterns:",
        _url_calls(f"$S.format({'$_, ' * i}$U, ...)"),
        f"""          - metavariable-regex:
              metavariable: $S
              regex: {json.dumps(_unpinned_format(i))}
          - focus-metavariable: $U""")),
    # format() with keywords: the keyword that fills a named field in the authority, or `**params`.
    "      - patterns:",
    _url_calls("$ARG"),
    """          - metavariable-pattern:
              metavariable: $ARG
              patterns:
                - pattern: $S.format(...)
                - pattern-either:""",
    *(f"                    - pattern-regex: {json.dumps(_unpinned_keyword(k))}" for k in range(_HOLES)),
    f"                    - pattern-regex: {json.dumps(_UNPINNED_KWARGS)}",
    """          - focus-metavariable: $U
      # Past the holes told apart: the whole template is the sink.
      - patterns:""",
    _url_calls("$ARG"),
    f"""          - metavariable-pattern:
              metavariable: $ARG
              pattern-either:
                - patterns:
                    - pattern: f"..."
                    - pattern-regex: {json.dumps(_OVERFLOW_FSTRING)}
                - patterns:
                    - pattern: $S.format(...)
                    - metavariable-regex:
                        metavariable: $S
                        regex: {json.dumps(_OVERFLOW_FORMAT)}
          - focus-metavariable: $ARG""",
])

# data-path-join: a path joined from a value that came from data, not from a request.
#
# The taint has two labels. DATA is a value read from data in the same function: parsed JSON, YAML or TOML, a CSV
# row, a database row, an HTTP response body, a subprocess's output, or the text of a file. JOINED is a DATA value
# joined under a root (`root / x`, `os.path.join(root, x)`, `Path(root, x)`, `root.joinpath(x)`, `p.with_name(x)`, a
# string with text ahead of it): only the part after the root counts, so a root read from config joined with a
# literal is not one, and neither is a data value used as a whole path. A path is reported when a JOINED value
# reaches a filesystem call.
#
# Only argus_cortex.fs clears it, import-aware: `safe_join` / `safe_name` / `safe_basename` called on the value
# (they raise), `if not is_within(root, p): raise / return / continue`, and the body of `if is_within(root, p):`.
# A local function of the same name does not count. A hand-written containment check on the resolved path
# (`p.resolve().is_relative_to(root)`, `relative_to`, `commonpath`) and an allow-list membership guard still clear
# it, as in request-path-to-fs: they confine the path, and cortex-copy is where local helpers are flagged.

# A reject inside a loop: `continue` skips the value.
DATA_REJECTS = (*REJECTS, "continue")

_DATA_CALLS = (
    "json.load(...)", "json.loads(...)",
    "yaml.safe_load(...)", "yaml.load(...)", "yaml.full_load(...)", "yaml.unsafe_load(...)",
    "yaml.safe_load_all(...)", "yaml.load_all(...)",
    "tomllib.load(...)", "tomllib.loads(...)", "tomli.load(...)", "tomli.loads(...)",
    "toml.load(...)", "toml.loads(...)",
    "csv.reader(...)", "csv.DictReader(...)",
    "subprocess.check_output(...)", "subprocess.getoutput(...)",
    "subprocess.run(...).stdout", "subprocess.run(...).stdout.splitlines()",
    "$C.fetchone()", "$C.fetchall()", "$C.fetchmany(...)",
    "$R.json()", "await $R.json()",
    "$P.read_text(...)", "$F.readlines()",
)

DATA_SOURCES = "\n".join([
    "    pattern-sources:",
    "      # A value read from data in this function.",
    "      - label: DATA",
    "        # exact: the value itself, not its parts (`(root / x).read_text()` labels the text, not `x`).",
    "        exact: true",
    "        pattern-either:",
    *(f"          - pattern: {c}" for c in _DATA_CALLS),
    "          # The output of a process run earlier in the function: `r = subprocess.run(...)`, `r.stdout`.",
    "          - patterns:",
    "              - pattern-either:",
    "                  - pattern-inside: |",
    "                      $PROC = subprocess.run(...)",
    "                      ...",
    "                  - pattern-inside: |",
    "                      $PROC = await asyncio.create_subprocess_exec(...)",
    "                      ...",
    "              - pattern-either:",
    "                  - pattern: $PROC.stdout",
    "                  - pattern: $PROC.communicate(...)",
    "                  - pattern: await $PROC.communicate(...)",
    "      # That value joined under a root, the root being anything ahead of it. Only the joined part is labelled,",
    "      # so a data root with a literal name (`Path(cfg[\"dir\"]) / \"x.json\"`) is not a join of data.",
    "      - label: JOINED",
    "        requires: DATA",
    "        exact: true",
    "        patterns:",
    "          - pattern-either:",
    "              - pattern: $R / $X",
    "              - pattern: os.path.join($R, ..., $X, ...)",
    "              - pattern: posixpath.join($R, ..., $X, ...)",
    "              - patterns:",
    "                  - pattern: $PATH($R, ..., $X, ...)",
    "                  - metavariable-regex:",
    "                      metavariable: $PATH",
    "                      regex: ^(.*\\.)?(Pure)?(Posix|Windows)?Path$",
    "              - pattern: $R.joinpath(..., $X, ...)",
    "              - pattern: $R.with_name($X)",
    "              - pattern: $R.with_stem($X)",
    "              - pattern: $R + $X",
    "              - pattern: f\"...{$X}...\"",
    "          - focus-metavariable: $X",
])

DATA_SANITIZERS = _path_sanitizers(DATA_REJECTS)

# What a value read from data passes through before it is joined: a record's fields, a line of text, a regex match.
# Under taint_assume_safe_functions a call's result carries no taint unless it is listed here.
_DATA_RECEIVER_KEEPS = ("get", "items", "values", "keys", "pop", "setdefault", "split", "rsplit", "splitlines",
                        "partition", "rpartition", "group", "groups", "groupdict", "findall", "finditer", "search",
                        "match")
_DATA_ARGUMENT_KEEPS = (r"^(list|sorted|set|frozenset|tuple|reversed|enumerate|zip|iter|next|dict|filter|"
                        r"re\.(findall|finditer|search|match|split|sub)|shlex\.split|(.*\.)?(findall|finditer|search|match))$")

DATA_PROPAGATORS = PROPAGATORS + """      # A record's field, a line, a regex match of a value from data: d.get("path"), text.splitlines(), m.group(1).
      - by-side-effect: false
        patterns:
          - pattern: $F(...)
          - metavariable-pattern:
              metavariable: $F
              pattern-either:
""" + "".join(f"                - pattern: $X.{m}\n" for m in _DATA_RECEIVER_KEEPS) + """          - focus-metavariable: $F
        from: $X
        to: $F
      # Collecting or matching it keeps it: sorted(names), re.findall(pattern, text), PATTERN.search(text).
      - by-side-effect: false
        patterns:
          - pattern: $F(..., $X, ...)
          - focus-metavariable: $F
          - metavariable-regex:
              metavariable: $F
              regex: """ + _DATA_ARGUMENT_KEEPS + """
        from: $X
        to: $F
"""

_DATA_SINK_EXTRA = ("os.path.exists($P)", "os.path.isfile($P)", "os.path.isdir($P)", "os.path.getsize($P)",
                    "os.stat($P, ...)", "os.listdir($P)", "os.makedirs($P, ...)", "os.rmdir($P)")
# Path(P).resolve() is not a use of P: `blocked.add(Path(p).resolve())` only names it. A probe (exists, is_file, stat)
# is: it tells the caller whether a file outside the root exists.
DATA_SINKS = _path_sinks("JOINED", (*_PATH_METHODS, "exists", "is_file", "is_dir", "stat", "lstat"), _DATA_SINK_EXTRA,
                         any_path_method=False)


EXCLUDE = """    paths:
      exclude:
        - "tests/"
        - "test_*.py"
        - "*_test.py"
        - "conftest.py\""""

# data-path-join also skips scripts/ at any depth (ai-code-auditor#791, decided 2026-12-13 after a run over every
# repo's dev, where scripts/ held half the rule's hits). Path only: the taint logic is the same everywhere else, and a
# module named scripts.py is still checked.
DATA_EXCLUDE = EXCLUDE + """
        - "scripts/\""""

HEADER = "# Generated by _generate.py from one shared source definition; edit that file, not this one.\n"


_RULE_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def _head(rid: str) -> str:
    """The lines down to `mode`. The id goes in as a JSON string too, and only a plain rule id is taken: it is also
    the rule's file name and what a `nosemgrep` comment names."""
    if not _RULE_ID.fullmatch(rid):
        raise ValueError(f"not a rule id (lower-case words joined by hyphens): {rid!r}")
    return f"{HEADER}rules:\n  - id: {json.dumps(rid)}\n    mode: taint\n"


# taint_assume_safe_indexes stays true: it only says that the key does not taint the element. `request.args[k]` is
# still a source, and a tainted container still taints `c[k]`. False would report every lookup in a fixed table,
# `open(PATHS[name])`, where the request picks an entry and cannot name a path (negative_lookup_table.py).
def rule(rid: str, cls: str, message: str, sinks: str, sanitizers: str = SANITIZERS, *,
         assume_safe_functions: bool = True) -> str:
    # message and class go in as JSON strings, which are valid YAML double-quoted scalars: a newline,
    # `: `, `#` or a leading `[`/`&` in them can't break the document or add keys.
    assume = "true" if assume_safe_functions else "false"
    return (_head(rid) +
            f"    options:\n      taint_assume_safe_functions: {assume}\n      taint_assume_safe_indexes: true\n"
            f"    languages: [python]\n    severity: ERROR\n"
            f"    message: {json.dumps(message)}\n    metadata:\n      class: {json.dumps(cls)}\n      catalogue: argus-ci/suite-rules\n"
            f"{EXCLUDE}\n{sources()}\n{sanitizers}\n{PROPAGATORS}\n{sinks}\n")


def data_rule(rid: str, cls: str, message: str) -> str:
    return (_head(rid) +
            "    options:\n      taint_assume_safe_functions: false\n      taint_assume_safe_indexes: true\n"
            f"    languages: [python]\n    severity: ERROR\n"
            f"    message: {json.dumps(message)}\n    metadata:\n      class: {json.dumps(cls)}\n"
            f"      catalogue: argus-ci/suite-rules\n"
            f"{DATA_EXCLUDE}\n{DATA_SOURCES}\n{DATA_SANITIZERS}\n{DATA_PROPAGATORS}{DATA_SINKS}\n")


DATA_PATH_JOIN_MESSAGE = ("A value read from data (JSON, YAML, a database row, a response body, a process's output, a "
                          "file's text) is joined under a root and the path reaches the filesystem unchecked. Join it "
                          "with argus_cortex.fs.safe_join(root, value), or check a single id with safe_name: both "
                          "raise PathRefused for a value that leaves the root.")


def main() -> None:
    (HERE / "request-path-to-fs.yml").write_text(rule(
        "request-path-to-fs", "path_traversal",
        "Request input reaches a filesystem path. Use argus_cortex.fs.safe_join(root, value), or safe_name for a single id, which returns the resolved path under root or raises PathRefused.",
        PATH_SINKS, PATH_SANITIZERS))
    (HERE / "request-url-outbound.yml").write_text(rule(
        "request-url-outbound", "ssrf",
        "Request input becomes the URL of an outbound call (SSRF). Fetch it with argus_cortex.net.fetch / afetch, which checks every resolved address, pins the connection and re-checks redirects; pass allow_hosts for internal services.",
        URL_SINKS, assume_safe_functions=False))
    (HERE / "data-path-join.yml").write_text(data_rule("data-path-join", "path_traversal", DATA_PATH_JOIN_MESSAGE))
    print("wrote request-path-to-fs.yml, request-url-outbound.yml, data-path-join.yml")


if __name__ == "__main__":
    main()
