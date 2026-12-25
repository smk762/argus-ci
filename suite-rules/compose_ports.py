"""compose-loopback: read a compose file as YAML and refuse a port published off loopback.

A service fails the rule when it publishes a port on anything other than loopback, uses
``network_mode: host``, or has a ``ports:`` value this check cannot read. An empty ``ports:``
publishes nothing and passes. Docker's ``run -p`` / ``--publish`` are not compose YAML and are
not read here.

The check reads ``*compose*.yml`` and ``*compose*.yaml`` outside ``.github/``. Loopback is any
``127.0.0.0/8`` address, ``::1`` and ``localhost``. Silence one service with
``# nosemgrep: compose-loopback <reason>`` on its line or on the port's line.

PyYAML's default resolver treats a small unquoted pair such as ``3:3`` as a sexagesimal integer
(YAML 1.1; ``3:3`` becomes ``183``). A larger pair such as ``8080:80`` stays a string, because a
sexagesimal field only goes to 59, but the small form would hide the mapping. The loader below
drops that one resolver, so both stay port strings. Compose interpolation is applied as if every
variable were unset: ``${BIND:-127.0.0.1}`` is loopback, and ``${BIND}`` or ``${BIND:-0.0.0.0}``
is not, because the published address has to be visible in the file. ``!reset`` and ``!override``
are read as the value under the tag; any other local tag fails the file.
"""
from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path, PurePosixPath

try:
    import yaml
except ImportError:  # the workflow installs the catalogue pin; a missing install must fail the run
    yaml = None  # type: ignore[assignment]


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_COMPOSE = re.compile(r"compose.*\.ya?ml$", re.IGNORECASE)
_PORT = re.compile(r"\d{1,5}(?:-\d{1,5})?$")
# YAML 1.1 ints, without the sexagesimal alternative (`3:3` == 183) PyYAML would apply.
_INT = re.compile(r"^(?:[-+]?0b[0-1_]+|[-+]?0[0-7_]+|[-+]?(?:0|[1-9][0-9_]*)|[-+]?0x[0-9a-fA-F_]+)$", re.X)
_LONG = {"target", "published", "host_ip", "protocol", "mode", "name", "app_protocol"}
_PROTOCOLS = {"tcp", "udp", "sctp"}


class MarkedStr(str):
    line: int

    def __new__(cls, value: str, line: int) -> MarkedStr:
        self = str.__new__(cls, value)
        self.line = line
        return self

    def __getnewargs__(self) -> tuple[str, int]:  # copy and pickle rebuild with ``__new__``: give it the line too
        return (str(self), self.line)


class MarkedInt(int):
    line: int

    def __new__(cls, value: int, line: int) -> MarkedInt:
        self = int.__new__(cls, value)
        self.line = line
        return self

    def __getnewargs__(self) -> tuple[int, int]:
        return (int(self), self.line)


class MarkedDict(dict):
    line: int


class MarkedList(list):
    line: int


def _loader_type() -> type:
    class Loader(yaml.SafeLoader):
        def __init__(self, stream):
            super().__init__(stream)
            self.lines: dict[int, int] = {}

        def construct_object(self, node, deep=False):  # noqa: ANN001 - PyYAML's signature
            data = super().construct_object(node, deep=deep)
            line = node.start_mark.line + 1
            if isinstance(data, (dict, list)):
                # A builtin dict or list cannot change class. Remember the line and copy after the
                # document is built; the generator fills this same object.
                self.lines[id(data)] = line
                return data
            if data is None or isinstance(data, bool):
                return data
            if isinstance(data, str) and not isinstance(data, MarkedStr):
                marked = MarkedStr(data, line)
                self.constructed_objects[node] = marked
                return marked
            if isinstance(data, int) and not isinstance(data, MarkedInt):
                marked = MarkedInt(data, line)
                self.constructed_objects[node] = marked
                return marked
            return data

    copied: dict = {}
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items():
        copied[key] = [
            (tag, rx) for tag, rx in resolvers
            if not (tag == "tag:yaml.org,2002:int" and ":[0-5]" in rx.pattern)
        ]
    Loader.yaml_implicit_resolvers = copied
    Loader.add_implicit_resolver("tag:yaml.org,2002:int", _INT, list("-+0123456789"))
    # Compose's own tags. ``deploy: !reset {}`` and ``depends_on: !override`` are merge
    # instructions; the value under the tag is what the file says. Any other local tag
    # still fails the file, so an unknown tag cannot hide a port.
    Loader.add_multi_constructor("!", _compose_tag)
    return Loader


def _compose_tag(loader, suffix: str, node):
    if suffix not in ("reset", "override"):
        raise yaml.constructor.ConstructorError(None, None, f"unknown compose tag !{suffix}", node.start_mark)
    if isinstance(node, yaml.ScalarNode):
        node.tag = loader.resolve(type(node), node.value, (node.style is None, node.style is not None))
    else:
        node.tag = loader.resolve(type(node), "", (True, False))
    # This node is already marked in-progress by the caller. Step aside so the value can be
    # built, then put the mark back for the caller to clear.
    loader.recursive_objects.pop(node, None)
    try:
        return loader.construct_object(node, deep=True)
    finally:
        loader.recursive_objects[node] = None


_LOADER: type | None = None


def _loader() -> type:
    global _LOADER
    if yaml is None:
        raise RuntimeError(
            "compose-loopback needs PyYAML (the pyyaml pin in suite-rules/catalogue.toml [tools]). "
            "Install that version before running check.py.")
    if _LOADER is None:
        _LOADER = _loader_type()
    return _LOADER


def _mark(data, lines: dict[int, int], seen: dict[int, object]):
    """Copy the loaded tree into marked containers. Scalars already carry ``.line``."""
    if isinstance(data, (MarkedStr, MarkedInt, MarkedDict, MarkedList)):
        return data
    if id(data) in seen:
        return seen[id(data)]
    line = lines.get(id(data), 1)
    if isinstance(data, dict):
        out = MarkedDict()
        out.line = line
        seen[id(data)] = out
        for key, value in data.items():
            out[_mark(key, lines, seen)] = _mark(value, lines, seen)
        return out
    if isinstance(data, list):
        out = MarkedList()
        out.line = line
        seen[id(data)] = out
        out.extend(_mark(item, lines, seen) for item in data)
        return out
    if isinstance(data, str):
        return MarkedStr(data, line)
    if isinstance(data, int) and not isinstance(data, bool):
        return MarkedInt(int(data), line)
    return data


def load_compose(text: str):
    """One compose document, with ``.line`` (1-based) on strings, ints, lists and dicts."""
    loader = _loader()(text)
    try:
        data = loader.get_single_data()
        return _mark(data, loader.lines, {})
    finally:
        loader.dispose()


def _line_of(obj: object, default: int = 1) -> int:
    line = getattr(obj, "line", None)
    return line if isinstance(line, int) and line > 0 else default


def _item(mapping: dict, name: str):
    for key, value in mapping.items():
        if str(key) == name:
            return key, value
    return None


_MAX_NESTING = 32  # ``${A:-${B:-...}}`` deeper than this is unreadable, not a RecursionError


def interpolate(text: str, _depth: int = 0) -> str | None:
    """The text with every compose variable unset. None when a required variable, or a
    ``${...}`` this can't read, means the published address is not in the file."""
    if _depth > _MAX_NESTING:
        return None
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if text[i] != "$":
            out.append(text[i])
            i += 1
            continue
        if i + 1 < n and text[i + 1] == "$":
            out.append("$")
            i += 2
            continue
        if i + 1 < n and text[i + 1] == "{":
            got = _subst(text, i + 2, _depth)
            if got is None:
                return None
            value, i = got
            out.append(value)
            continue
        name = _NAME.match(text, i + 1)
        if name:
            i = name.end()  # $VAR, unset
            continue
        out.append("$")
        i += 1
    return "".join(out)


def _subst(text: str, i: int, depth: int) -> tuple[str, int] | None:
    name = _NAME.match(text, i)
    if not name:
        return None
    i = name.end()
    if i >= len(text):
        return None
    if text[i] == "}":
        return "", i + 1
    op, i = _operator(text, i)
    if op is None:
        return None
    default, i = _until_brace(text, i)
    if default is None or i >= len(text) or text[i] != "}":
        return None
    i += 1
    if op in (":-", "-"):
        resolved = interpolate(default, depth + 1)
        return None if resolved is None else (resolved, i)
    if op in (":?", "?"):
        return None  # required: the value is not in the file
    if op in (":+", "+"):
        return "", i  # unset, so the replacement is not used
    return None


def _operator(text: str, i: int) -> tuple[str | None, int]:
    for op in (":-", ":?", ":+", "-", "?", "+"):
        if text.startswith(op, i):
            return op, i + len(op)
    return None, i


def _until_brace(text: str, i: int) -> tuple[str | None, int]:
    """The default, nested ``${...}`` included, and the index of the ``}`` that closes it."""
    start, depth = i, 0
    while i < len(text):
        if text[i] == "$" and i + 1 < len(text) and text[i + 1] == "{":
            depth += 1
            i += 2
            continue
        if text[i] == "}":
            if depth == 0:
                return text[start:i], i
            depth -= 1
        i += 1
    return None, i


def _port(text: str) -> bool:
    if not _PORT.fullmatch(text):
        return False
    parts = [int(part) for part in text.split("-")]
    if not all(0 <= part <= 65535 for part in parts):
        return False
    return len(parts) == 1 or parts[0] <= parts[1]


def _loopback(ip: str) -> bool:
    """127.0.0.0/8, ``::1`` and ``localhost``. Docker publishes any other address off this machine."""
    ip = ip.strip()
    if ip.startswith("[") and ip.endswith("]") and len(ip) > 2:
        ip = ip[1:-1]
    if ip.lower() == "localhost" or ip == "::1":
        return True
    # Four dotted decimals, as Docker reads them: int() would also take `01`, `+1`, ` 1`, `1_0` and `٣`.
    try:
        return ipaddress.IPv4Address(ip).is_loopback
    except ValueError:
        return False


def _bind_problem(ip: str | None) -> str | None:
    if not ip:
        return "no host address, so the port is published on every interface"
    if _loopback(ip):
        return None
    return f"host address {ip} is not loopback"


def parse_short(spec: str) -> tuple[str | None, str | None, str] | None:
    """``(host_ip, host_port, container_port)`` for a short-syntax mapping. A missing host
    address or host port is None. None when the text is not a port mapping."""
    spec = spec.strip()
    if not spec or any(ch.isspace() for ch in spec):
        return None
    if spec.count("/") == 1:
        spec, proto = spec.rsplit("/", 1)
        if proto not in _PROTOCOLS:
            return None
    elif "/" in spec:
        return None
    if spec.startswith("::1"):
        # ``::1:8080:80`` has no brackets. Rewrite the loopback address into the bracket form.
        tail = spec[3:]
        if not tail.startswith(":"):
            return None
        return parse_short("[::1]" + tail)
    if spec.startswith("["):
        end = spec.find("]")
        if end <= 1:
            return None
        ip, rest = spec[1:end], spec[end + 1:]
        if not rest.startswith(":"):
            return None
        parts = rest[1:].split(":")
        if len(parts) == 1:
            host, container = None, parts[0]
        elif len(parts) == 2:
            host, container = parts[0] or None, parts[1]
        else:
            return None
        if not _port(container) or (host is not None and not _port(host)):
            return None
        return ip, host, container
    parts = spec.split(":")
    if len(parts) > 3:
        return None
    if len(parts) == 1:
        ip, host, container = None, None, parts[0]
    elif len(parts) == 2:
        ip, host, container = None, parts[0] or None, parts[1]
    else:
        ip, host, container = parts[0] or None, parts[1] or None, parts[2]
    if not container or not _port(container) or (host is not None and not _port(host)):
        return None
    return ip, host, container


def _as_port(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 0 <= value <= 65535
    if isinstance(value, str):
        resolved = interpolate(value)
        return resolved is not None and _port(resolved)
    return False


def _long_problem(entry: dict) -> str | None:
    extra = [str(key) for key in entry if str(key) not in _LONG and not str(key).startswith("x-")]
    if extra:
        return "unreadable port entry"
    for opt in ("name", "app_protocol"):
        if opt in entry and isinstance(entry[opt], (dict, list)):
            return "unreadable port entry"
    if not _as_port(entry.get("target")):
        return "unreadable port entry"
    if "published" in entry and entry["published"] not in (None, "") and not _as_port(entry["published"]):
        return "unreadable published port"
    if "protocol" in entry and entry["protocol"] is not None:
        proto = entry["protocol"]
        resolved = interpolate(proto) if isinstance(proto, str) else None
        if resolved not in _PROTOCOLS:
            return "unreadable protocol"
    if "mode" in entry and entry["mode"] is not None:
        mode = entry["mode"]
        resolved = interpolate(mode.strip()) if isinstance(mode, str) else None
        if resolved is None:
            return "unreadable port mode"
        if resolved == "ingress":
            return "port mode ingress publishes beyond loopback"
        if resolved != "host":
            return "unreadable port mode"
    if "host_ip" not in entry or entry["host_ip"] is None:
        return _bind_problem(None)
    raw = entry["host_ip"]
    if isinstance(raw, bool) or not isinstance(raw, str):
        return "unreadable host_ip"
    ip = interpolate(raw.strip())
    if ip is None:
        return "unreadable host_ip"
    return _bind_problem(ip.strip())


def _port_problem(item: object) -> str | None:
    if isinstance(item, bool) or item is None:
        return "unreadable port entry"
    if isinstance(item, int):
        return f"container port {int(item)} is published on an ephemeral host port on every interface"
    if isinstance(item, str):
        resolved = interpolate(item)
        if resolved is None:
            return "unreadable port entry"
        parsed = parse_short(resolved)
        if parsed is None:
            return "unreadable port entry"
        return _bind_problem(parsed[0])
    if isinstance(item, dict):
        return _long_problem(item)
    return "unreadable port entry"


def _network_mode_problem(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, str):
        return "unreadable network_mode"
    resolved = interpolate(value.strip())
    if resolved is None:
        return "unreadable network_mode"
    resolved = resolved.strip()
    if resolved == "host":
        return "network_mode: host publishes the service on every interface"
    if not resolved or any(ch.isspace() for ch in resolved):
        return "unreadable network_mode"
    return None


def _problems(service: dict) -> list[tuple[int, str, int]]:
    """``(line, reason, ports-key line or 0)`` for one service."""
    out: list[tuple[int, str, int]] = []
    mode = _item(service, "network_mode")
    if mode is not None:
        key, value = mode
        reason = _network_mode_problem(value)
        if reason:
            out.append((_line_of(value, _line_of(key)), reason, 0))
    ports = _item(service, "ports")
    if ports is None:
        return out
    key, value = ports
    key_line = _line_of(key)
    if value is None or isinstance(value, list) and not value:
        return out
    if not isinstance(value, list):
        out.append((_line_of(value, key_line), "ports value is not a list, so it was not read", key_line))
        return out
    for item in value:
        reason = _port_problem(item)
        if reason:
            out.append((_line_of(item, key_line), reason, key_line))
    return out


def _silence(rule_id: str) -> re.Pattern[str]:
    return re.compile(rf"#\s*(?:nosemgrep|noqa):\s*{re.escape(rule_id)}(?![\w.-])")


def _silenced(lines: list[str], rule_id: str, *numbers: int) -> bool:
    rx = _silence(rule_id)
    return any(isinstance(n, int) and 1 <= n <= len(lines) and rx.search(lines[n - 1]) for n in numbers)


def _consider(rel: str, exclude: tuple[str, ...]) -> bool:
    parts = PurePosixPath(rel).parts
    if any(part in exclude or part == ".github" for part in parts):
        return False
    return _COMPOSE.search(PurePosixPath(rel).name) is not None


def _files(root: Path, paths: list[str], exclude: tuple[str, ...]) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    root_res = root.resolve()

    def add(path: Path) -> None:
        if path.is_symlink() or not path.is_file():
            return
        try:
            path.resolve().relative_to(root_res)
            rel = path.relative_to(root).as_posix()
        except (OSError, ValueError):
            return
        if rel not in seen and _consider(rel, exclude):
            seen.add(rel)
            found.append(path)

    starts = [root / p for p in paths] if paths else [root]
    for start in starts:
        if start.is_symlink():
            continue
        try:
            if not start.resolve().is_relative_to(root_res):
                continue
        except OSError:
            continue
        if start.is_file() or (not start.exists() and start.suffix):
            add(start)
            continue
        if not start.is_dir():
            continue
        for dirpath, dirs, files in os.walk(start):
            dirs[:] = [
                d for d in dirs
                if d not in exclude and d != ".github" and not (Path(dirpath) / d).is_symlink()
            ]
            for name in files:
                add(Path(dirpath) / name)
    return found


def _error_line(exc: object, nlines: int) -> int:
    mark = getattr(exc, "problem_mark", None)
    line = getattr(mark, "line", None)
    if not isinstance(line, int) or line < 0:
        return 1
    line += 1
    if nlines and line > nlines:
        return nlines
    return line


def scan(root: Path, paths: list[str], exclude: tuple[str, ...], rule_id: str) -> list[tuple[str, int, str]]:
    """Hits as ``(relative path, line, detail)`` for compose files under *root*."""
    _loader()  # raise before reading anything when PyYAML is not installed
    hits: list[tuple[str, int, str]] = []
    for path in _files(root, paths, exclude):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            hits.append((rel, 1, "cannot read compose file, so a published port would be missed"))
            continue
        lines = text.splitlines()
        try:
            doc = load_compose(text)
        except yaml.YAMLError as exc:
            hits.append((rel, _error_line(exc, len(lines)), "cannot read compose file, so a published port would be missed"))
            continue
        if not isinstance(doc, dict):
            continue
        services = _item(doc, "services")
        if services is None:
            continue
        skey, value = services
        if value is None:
            continue
        if not isinstance(value, dict):
            line = _line_of(value, _line_of(skey))
            if not _silenced(lines, rule_id, line):
                hits.append((rel, line, "services is not a mapping, so published ports were not read"))
            continue
        for name, body in value.items():
            svc_line = _line_of(name, _line_of(value))
            if not isinstance(body, dict):
                if not _silenced(lines, rule_id, svc_line):
                    hits.append((rel, svc_line, f"{name}: service is not a mapping"))
                continue
            for line, reason, ports_line in _problems(body):
                if _silenced(lines, rule_id, line, svc_line, ports_line):
                    continue
                hits.append((rel, line, f"{name}: {reason}"))
    return hits
