import json


def loop(path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def numbered(text):
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line:
            yield n, json.loads(line)


def listed(text):
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def generated(text):
    return sum(json.loads(line)["n"] for line in text.splitlines())
