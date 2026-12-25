"""entrypoints-on-top: library code does not import cli, server or __main__.

A library package is a directory with ``__init__.py`` under ``src/``, or the package named by
``.importlinter``'s ``root_package`` / ``root_packages`` (``src/<name>/`` or ``<name>/``). The
rule applies when that package has an entry-point module: ``cli``, ``server`` or ``__main__``,
as ``<stem>.py`` or ``<stem>/__init__.py``. A repo with no such package is skipped, so a UI,
docs or workflow repo does not fail.

Two checks, both fail closed:

* A public library module must not import an entry point that exists. The package ``__init__.py``
  is included. A top-level module whose name starts with ``_`` is not, except ``__main__``, which
  is an entry point: that is the same cut as argus-cortex's contract test. Entry points may
  import each other. Direct imports only (absolute, relative, ``from <pkg> import cli``). An
  ``ignore_imports`` line of the contract covers the same direct import import-linter would skip.
* ``.importlinter`` must contain ``[importlinter:contract:entrypoints-on-top]`` and it must match
  the tree, or import-linter errors with "Module does not exist" or skips the pair. Two shapes
  already used in the suite both pass. ``type = forbidden`` (cortex, forge, lens):
  ``forbidden_modules`` is exactly the entry points that exist, and ``source_modules`` lists every
  other public top-level module (a private module may be listed too). The root package is not a
  source: naming it includes the entry points, and import-linter then skips the overlap.
  ``type = layers`` (scout): the entry points are one top layer, a missing name only as
  ``(name)``, and every public top-level module is in a lower layer.

``as_packages = false``, ``allow_indirect_imports = true``, and a wildcard source are refused:
each one stops the contract from covering the library. Silence one import with
``# nosemgrep: entrypoints-on-top <reason>`` on its line, or the same marker on the contract
line the hit reports.
"""
from __future__ import annotations

import ast
import configparser
import os
import posixpath
import re
from pathlib import Path, PurePosixPath

ENTRY_NAMES = ("cli", "server", "__main__")
CONTRACT = "importlinter:contract:entrypoints-on-top"
_SKIP = {"__pycache__", ".git"}


def _silence(rule_id: str) -> re.Pattern[str]:
    return re.compile(rf"#\s*(?:nosemgrep|noqa):\s*{re.escape(rule_id)}(?![\w.-])")


def _silenced(lines: list[str], rule_id: str, *numbers: int) -> bool:
    rx = _silence(rule_id)
    return any(isinstance(n, int) and 1 <= n <= len(lines) and rx.search(lines[n - 1]) for n in numbers)


def _selected(rel: str, paths: list[str]) -> bool:
    if not paths or all(p.strip() in ("", ".") for p in paths):
        return True
    rel = PurePosixPath(rel).as_posix()
    for raw in paths:
        wanted = posixpath.normpath(raw.strip().replace("\\", "/").removeprefix("./"))
        if wanted in ("", "."):
            return True
        if wanted == ".." or wanted.startswith("../"):
            continue
        if rel == wanted or rel.startswith(wanted.rstrip("/") + "/"):
            return True
    return False


def _excluded(rel: str, exclude: tuple[str, ...]) -> bool:
    return any(part in exclude or part in _SKIP for part in PurePosixPath(rel).parts)


def _items(value: str) -> list[str]:
    out = []
    for line in value.splitlines():
        line = line.split("#", 1)[0].strip().strip(",")
        if line:
            out.append(line)
    return out


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None


class Package:
    def __init__(self, name: str, root: Path) -> None:
        self.name = name
        self.root = root
        self.public: set[str] = set()
        self.private: set[str] = set()
        self.entries: set[str] = set()
        for path in root.iterdir():
            if path.name in {"__pycache__", "py.typed", "__init__.py"} or path.name.startswith("."):
                continue
            if path.suffix == ".py":
                stem = path.stem
            elif path.is_dir() and (path / "__init__.py").is_file():
                stem = path.name
            else:
                continue
            full = f"{name}.{stem}"
            if stem in ENTRY_NAMES:
                self.entries.add(full)
            elif stem.startswith("_"):
                self.private.add(full)
            else:
                self.public.add(full)

    @property
    def entry_stems(self) -> set[str]:
        return {name.split(".", 1)[1] for name in self.entries}

    def entry_file(self) -> Path | None:
        """A stable file to point at when the contract itself is missing."""
        for stem in ENTRY_NAMES:
            if f"{self.name}.{stem}" not in self.entries:
                continue
            file = self.root / f"{stem}.py"
            if file.is_file():
                return file
            init = self.root / stem / "__init__.py"
            if init.is_file():
                return init
        return None


def _packages(root: Path, named: list[str]) -> dict[str, Package]:
    found: dict[str, Package] = {}
    src = root / "src"
    if src.is_dir():
        for child in sorted(src.iterdir()):
            if child.is_dir() and (child / "__init__.py").is_file() and child.name.isidentifier():
                found[child.name] = Package(child.name, child)
    for name in named:
        if name in found or not name.isidentifier():
            continue
        for candidate in (root / "src" / name, root / name):
            if (candidate / "__init__.py").is_file():
                found[name] = Package(name, candidate)
                break
    return found


def _library_file(rel: PurePosixPath, entries: set[str]) -> bool:
    """A file the contract treats as library code, not an entry point or a private module."""
    if not rel.parts or rel.suffix != ".py":
        return False
    if rel.as_posix() == "__init__.py":
        return True
    top = rel.parts[0]
    stem = top[:-3] if top.endswith(".py") else top
    if stem in entries or stem.startswith("_"):
        return False
    return True


def _module_name(pkg: str, rel: PurePosixPath) -> str:
    parts = list(rel.parts)
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    elif parts[-1].endswith(".py"):
        parts[-1] = parts[-1][:-3]
    return pkg if not parts else ".".join((pkg, *parts))


def _relative_parts(rel: PurePosixPath, level: int, module: str) -> list[str] | None:
    """The package-relative parts a relative import names, or None when it escapes the package."""
    if level <= 0:
        return None
    dirs = list(rel.parent.parts)
    up = level - 1
    if up > len(dirs):
        return None
    keep = dirs[: len(dirs) - up]
    rest = [part for part in module.split(".") if part] if module else []
    return keep + rest


def _entry_import(pkg: Package, rel: PurePosixPath, node: ast.AST) -> str | None:
    """The entry-point module this import statement reaches, when it reaches one."""
    stems = pkg.entry_stems
    if isinstance(node, ast.Import):
        for alias in node.names:
            parts = alias.name.split(".")
            if len(parts) >= 2 and parts[0] == pkg.name and parts[1] in stems:
                return ".".join(parts[:2])
        return None
    if not isinstance(node, ast.ImportFrom):
        return None
    if node.level:
        if node.module is None:
            for alias in node.names:
                parts = _relative_parts(rel, node.level, alias.name)
                if parts and parts[0] in stems:
                    return f"{pkg.name}.{parts[0]}"
            return None
        parts = _relative_parts(rel, node.level, node.module)
        if parts and parts[0] in stems:
            return f"{pkg.name}.{parts[0]}"
        return None
    module = node.module or ""
    parts = module.split(".") if module else []
    if len(parts) >= 2 and parts[0] == pkg.name and parts[1] in stems:
        return f"{pkg.name}.{parts[1]}"
    if module == pkg.name:
        for alias in node.names:
            if alias.name in stems:
                return f"{pkg.name}.{alias.name}"
    return None


def _imports(pkg: Package, rel: PurePosixPath, node: ast.Import | ast.ImportFrom) -> list[str]:
    """Every entry-point module the statement imports, named as import-linter names it.

    ``from widget.cli import sub`` imports ``widget.cli.sub`` when that is a module, else ``widget.cli``.
    """
    if isinstance(node, ast.Import):
        names = [alias.name.split(".") for alias in node.names]
    else:
        if node.level:
            inner = _relative_parts(rel, node.level, node.module or "")
            base = None if inner is None else [pkg.name, *inner]
        else:
            base = (node.module or "").split(".")
        if base is None or base[0] != pkg.name:
            return []
        names = []
        for alias in node.names:
            path = pkg.root.joinpath(*base[1:], alias.name)
            is_module = path.with_name(alias.name + ".py").is_file() or path.is_dir()
            names.append([*base, alias.name] if is_module else base)
    return [".".join(n) for n in names if len(n) >= 2 and n[0] == pkg.name and n[1] in pkg.entry_stems]


def _ignored(importer: str, imported: str, ignores: list[tuple[str, str]]) -> bool:
    """An ``ignore_imports`` line covers this direct import, the way a contract baseline does.

    ``left -> right`` ignores an import in ``left`` or under it of ``right`` or under it.
    """
    for left, right in ignores:
        importer_hit = importer == left or importer.startswith(left + ".")
        imported_hit = imported == right or imported.startswith(right + ".")
        if importer_hit and imported_hit:
            return True
    return False


def _ignores(parser: configparser.ConfigParser) -> list[tuple[str, str]]:
    if not parser.has_section(CONTRACT) or not parser.has_option(CONTRACT, "ignore_imports"):
        return []
    found = []
    for line in _items(parser.get(CONTRACT, "ignore_imports")):
        if "->" not in line:
            continue
        left, right = line.split("->", 1)
        left, right = left.strip(), right.strip()
        if left and right:
            found.append((left, right))
    return found


def _layer_modules(line: str) -> tuple[bool, list[tuple[str, bool]]] | str:
    """``(independent, [(name, optional)])`` or an error string. ``|`` and ``:`` cannot mix."""
    if "|" in line and ":" in line:
        return f"layer mixes '|' and ':': {line.strip()}"
    separator = "|" if "|" in line else ":"
    items: list[tuple[str, bool]] = []
    for raw in line.split(separator):
        token = raw.strip()
        if not token:
            continue
        optional = len(token) > 2 and token[0] == "(" and token[-1] == ")"
        name = token[1:-1].strip() if optional else token
        if not name:
            return f"empty layer name in {line.strip()!r}"
        items.append((name, optional))
    if not items:
        return f"empty layer {line.strip()!r}"
    return separator == "|", items


def _resolve(container: str, name: str) -> str:
    if container and name != container and not name.startswith(container + "."):
        return f"{container}.{name}"
    return name


def _contract_problems(pkg: Package, parser: configparser.ConfigParser) -> list[str]:
    if not parser.has_section(CONTRACT):
        have = ", ".join(sorted(pkg.entries)) or "(none)"
        return [f"no [{CONTRACT}]; forbidden_modules must be exactly the entry points that exist ({have}) "
                "and source_modules every other public top-level module"]
    section = CONTRACT
    kind = parser.get(section, "type", fallback="").strip()
    if parser.has_option(section, "as_packages") and parser.get(section, "as_packages").strip().lower() in {"false", "0", "no", "off"}:
        return ["as_packages is false, so descendants of a listed module are not checked"]
    if _flag(parser.get(section, "allow_indirect_imports", fallback=None)):
        return ["allow_indirect_imports is true, so an import that reaches an entry point through another module passes"]
    if kind == "forbidden":
        return _forbidden_problems(pkg, parser)
    if kind == "layers":
        return _layers_problems(pkg, parser)
    return [f"type is {kind!r}; it must be forbidden or layers"]


def _forbidden_problems(pkg: Package, parser: configparser.ConfigParser) -> list[str]:
    source = _items(parser.get(CONTRACT, "source_modules", fallback=""))
    forbidden = _items(parser.get(CONTRACT, "forbidden_modules", fallback=""))
    problems: list[str] = []
    wild = sorted(name for name in (*source, *forbidden) if "*" in name)
    if wild:
        problems.append("names a wildcard (" + ", ".join(wild) + "); list each module, a wildcard can include an entry point and the pair is then skipped")
    if pkg.name in source:
        problems.append(f"source_modules includes {pkg.name}, which also contains the entry points, so import-linter skips the overlap")
    extra_forbidden = sorted(set(forbidden) - pkg.entries)
    missing_forbidden = sorted(pkg.entries - set(forbidden))
    if extra_forbidden:
        problems.append("forbidden_modules names a module that is not an existing entry point: " + ", ".join(extra_forbidden))
    if missing_forbidden:
        problems.append("forbidden_modules omits an existing entry point: " + ", ".join(missing_forbidden))
    known = pkg.public | pkg.private
    missing_source = sorted(pkg.public - set(source))
    extra_source = sorted(set(source) - known - pkg.entries - {pkg.name})
    entry_source = sorted(set(source) & pkg.entries)
    if missing_source:
        problems.append("source_modules omits a public top-level module: " + ", ".join(missing_source))
    if entry_source:
        problems.append("source_modules includes an entry point, so that pair is skipped: " + ", ".join(entry_source))
    if extra_source:
        problems.append("source_modules names a module that does not exist: " + ", ".join(extra_source))
    return problems


def _layers_problems(pkg: Package, parser: configparser.ConfigParser) -> list[str]:
    containers = _items(parser.get(CONTRACT, "containers", fallback=""))
    container = ""
    if containers:
        if pkg.name not in containers:
            return [f"containers ({', '.join(containers)}) does not include {pkg.name}"]
        container = pkg.name
    raw_layers = [line for line in parser.get(CONTRACT, "layers", fallback="").splitlines() if line.strip() and not line.strip().startswith("#")]
    if not raw_layers:
        return ["layers is empty"]
    problems: list[str] = []
    # index -> (independent, [(full name, optional)])
    layers: list[tuple[bool, list[tuple[str, bool]]]] = []
    seen: dict[str, int] = {}
    for line in raw_layers:
        parsed = _layer_modules(line)
        if isinstance(parsed, str):
            problems.append(parsed)
            continue
        independent, items = parsed
        full: list[tuple[str, bool]] = []
        for name, optional in items:
            if "*" in name:
                problems.append(f"layer names a wildcard ({name}); layers cannot")
                continue
            resolved = _resolve(container, name)
            if resolved in seen:
                problems.append(f"{resolved} is listed in more than one layer")
                continue
            seen[resolved] = len(layers)
            full.append((resolved, optional))
        layers.append((independent, full))
    if problems:
        return problems
    known = pkg.public | pkg.private | pkg.entries
    entry_indexes = {seen[name] for name in pkg.entries if name in seen}
    if not entry_indexes:
        return ["no existing entry point is in a layer"]
    if len(entry_indexes) > 1:
        return ["entry points are split across layers, so one of them cannot import the other"]
    top = min(entry_indexes)
    for name in sorted(pkg.entries):
        if name not in seen:
            problems.append(f"{name} exists and is not in the entry-point layer")
    for index, (_independent, items) in enumerate(layers):
        for name, optional in items:
            if name in known or optional:
                continue
            problems.append(f"{name} is in a layer but that module does not exist")
        if index == top:
            libraries = sorted(name for name, _optional in items if name in pkg.public)
            if libraries:
                problems.append("the entry-point layer also contains public modules, which can then import an entry point: " + ", ".join(libraries))
        elif index < top:
            above = sorted(name for name, _optional in items if name in pkg.public)
            if above:
                problems.append("public modules sit above the entry points, so they can import them: " + ", ".join(above))
    for name in sorted(pkg.public):
        index = seen.get(name)
        if index is None:
            problems.append(f"{name} is not in a layer below the entry points")
        elif index <= top:
            pass  # already reported from the layer itself
    missing_optional = [name for name in pkg.entries if name not in seen]
    # existing entries not in seen were reported. Non-existent required names were reported
    # as "module does not exist". An optional missing entry point is fine.
    del missing_optional
    return problems


def _contract_line(text: str) -> int:
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip() == f"[{CONTRACT}]":
            return number
    return 1


def _import_hits(pkg: Package, root: Path, exclude: tuple[str, ...], ignores: list[tuple[str, str]],
                 rule_id: str) -> list[tuple[str, int, str]]:
    stems = pkg.entry_stems
    hits: list[tuple[str, int, str]] = []
    for dirpath, dirs, files in os.walk(pkg.root):
        rel_dir = Path(dirpath).relative_to(pkg.root)
        # Entry-stem directories are skipped only at the package root, matching the
        # `rel_dir.parts[0] in stems` check below. A nested library dir named `cli` is still walked.
        prune_stems = stems if not rel_dir.parts else set()
        dirs[:] = [name for name in dirs if name not in exclude and name not in _SKIP and name not in prune_stems
                   and not name.startswith("_")]
        if rel_dir.parts and (rel_dir.parts[0] in stems or rel_dir.parts[0].startswith("_")):
            continue
        for name in files:
            if not name.endswith(".py"):
                continue
            path = Path(dirpath) / name
            rel = path.relative_to(pkg.root).as_posix()
            pure = PurePosixPath(rel)
            if not _library_file(pure, stems):
                continue
            repo_rel = path.relative_to(root).as_posix()
            if _excluded(repo_rel, exclude):
                continue
            text = _read(path)
            if text is None:
                hits.append((repo_rel, 1, "cannot read this library module, so an entry-point import would be missed"))
                continue
            try:
                tree = ast.parse(text)
            except SyntaxError as exc:
                hits.append((repo_rel, exc.lineno or 1, "cannot parse this library module, so an entry-point import would be missed"))
                continue
            lines = text.splitlines()
            importer = _module_name(pkg.name, pure)
            by_line: dict[int, str] = {}
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                found = _entry_import(pkg, pure, node)
                if found is None:
                    continue
                target = found
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        parts = alias.name.split(".")
                        if len(parts) >= 2 and parts[0] == pkg.name and parts[1] in stems:
                            target = alias.name
                            break
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0 and node.module.startswith(pkg.name + "."):
                    target = node.module
                if all(_ignored(importer, name, ignores) for name in _imports(pkg, pure, node) or [target]):
                    continue
                by_line.setdefault(node.lineno, target)
            for line, target in sorted(by_line.items()):
                if _silenced(lines, rule_id, line):
                    continue
                hits.append((repo_rel, line, f"{importer} imports {target}; a library module cannot import an entry point"))
    return hits


def _parser(text: str) -> configparser.ConfigParser | None:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error:
        return None
    return parser


def _root_names(parser: configparser.ConfigParser | None) -> list[str]:
    if parser is None or not parser.has_section("importlinter"):
        return []
    names: list[str] = []
    if parser.has_option("importlinter", "root_package"):
        name = parser.get("importlinter", "root_package").strip()
        if name:
            names.append(name)
    if parser.has_option("importlinter", "root_packages"):
        names.extend(_items(parser.get("importlinter", "root_packages")))
    return names


def _module_exists(pkg: Package, name: str) -> bool:
    return name in pkg.entries or name in pkg.public or name in pkg.private


def _ghost_entry_problems(pkg: Package, parser: configparser.ConfigParser) -> list[str]:
    """A contract that names cli/server/__main__ before the file exists. import-linter errors on it.

    Used when the package has no entry point yet, so the full "list every library module" check
    does not apply. A package that already has one entry point goes through ``_contract_problems``.
    """
    if not parser.has_section(CONTRACT):
        return []
    kind = parser.get(CONTRACT, "type", fallback="").strip()
    ghosts: list[str] = []
    parse_errors: list[str] = []
    if kind == "forbidden":
        for name in _items(parser.get(CONTRACT, "forbidden_modules", fallback="")):
            stem = name.split(".")[-1]
            if stem in ENTRY_NAMES and not _module_exists(pkg, name):
                ghosts.append(name)
    elif kind == "layers":
        containers = _items(parser.get(CONTRACT, "containers", fallback=""))
        container = pkg.name if pkg.name in containers else ""
        for line in parser.get(CONTRACT, "layers", fallback="").splitlines():
            if not line.strip() or line.strip().startswith("#"):
                continue
            parsed = _layer_modules(line)
            if isinstance(parsed, str):
                parse_errors.append(parsed)
                continue
            _independent, items = parsed
            for name, optional in items:
                if optional:
                    continue
                resolved = _resolve(container, name)
                stem = resolved.split(".")[-1]
                if stem in ENTRY_NAMES and not _module_exists(pkg, resolved):
                    ghosts.append(resolved)
    problems = list(parse_errors)
    if ghosts:
        problems.append("names an entry point that has no file yet: " + ", ".join(sorted(set(ghosts))))
    return problems


def scan(root: Path, paths: list[str], exclude: tuple[str, ...], rule_id: str) -> list[tuple[str, int, str]]:
    """Hits as ``(relative path, line, detail)`` for a broken entry-point boundary."""
    config_path = root / ".importlinter"
    config_text = _read(config_path) if config_path.is_file() else None
    parser = _parser(config_text) if config_text is not None else None
    broken = config_text is not None and parser is None
    packages = _packages(root, _root_names(parser))
    interesting = {name: pkg for name, pkg in packages.items() if pkg.entries}
    has_contract = parser is not None and parser.has_section(CONTRACT)
    if not broken and not interesting and not has_contract:
        return []
    hits: list[tuple[str, int, str]] = []
    if broken:
        hits.extend(_broken_config(root, paths, rule_id))
        for pkg in interesting.values():
            for rel, line, detail in _import_hits(pkg, root, exclude, [], rule_id):
                if _selected(rel, paths):
                    hits.append((rel, line, detail))
        return hits
    if parser is None:
        # No .importlinter at all. The contract is missing; imports are still checked.
        parser = configparser.ConfigParser()
    ignores = _ignores(parser)
    subjects = list(interesting.values()) or [pkg for pkg in packages.values() if has_contract]
    for pkg in subjects:
        if pkg.entries:
            problems = _contract_problems(pkg, parser)
        else:
            problems = _ghost_entry_problems(pkg, parser)
        if problems:
            _add_contract_hit(hits, root, config_path, config_text or "", pkg, problems, paths, rule_id)
        if pkg.entries:
            for rel, line, detail in _import_hits(pkg, root, exclude, ignores, rule_id):
                if _selected(rel, paths):
                    hits.append((rel, line, detail))
    return hits


def _broken_config(root: Path, paths: list[str], rule_id: str) -> list[tuple[str, int, str]]:
    rel = ".importlinter"
    if not _selected(rel, paths):
        return []
    text = _read(root / rel) or ""
    lines = text.splitlines()
    if _silenced(lines, rule_id, 1):
        return []
    return [(rel, 1, "cannot read .importlinter, so the entry-point contract was not checked")]


def _add_contract_hit(hits: list[tuple[str, int, str]], root: Path, config_path: Path, config_text: str,
                      pkg: Package, problems: list[str], paths: list[str], rule_id: str) -> None:
    detail = f"{pkg.name}: " + "; ".join(problems)
    if config_path.is_file():
        rel = ".importlinter"
        line = _contract_line(config_text)
        lines = config_text.splitlines()
        # A comment on the section line's predecessor silences a contract a repo cannot yet fix.
        if _silenced(lines, rule_id, line) or _silenced(lines, rule_id, line - 1):
            return
    else:
        entry = pkg.entry_file()
        if entry is None:
            return
        rel = entry.relative_to(root).as_posix()
        line = 1
        text = _read(entry) or ""
        if _silenced(text.splitlines(), rule_id, 1):
            return
    if _selected(rel, paths):
        hits.append((rel, line, detail))
