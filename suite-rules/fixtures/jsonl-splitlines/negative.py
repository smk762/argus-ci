import json

from argus_cortex import jsonl_rows, read_jsonl


def through_cortex(path, text):
    return read_jsonl(path) + jsonl_rows(text)


def split_on_newline(text):
    return [json.loads(line) for line in text.split("\n") if line]


def file_lines(path):
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def as_bytes(path):  # bytes.splitlines() breaks at \n and \r alone
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def not_json(text):
    return [line.upper() for line in text.splitlines()]


def config_beside_lines(path, text):
    names = json.loads(path.read_text(encoding="utf-8"))
    return [line for line in text.splitlines() if line in names]


def kept(text):
    return [json.loads(line) for line in text.splitlines()]  # nosemgrep: jsonl-splitlines our own ASCII-only output
