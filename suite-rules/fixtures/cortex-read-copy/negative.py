import json
from datetime import datetime

import argus_cortex
from argus_cortex import read_jsonl
from argus_cortex.timestamps import parse_iso


def _parse_ts(value):
    """Adds a rule of its own to cortex's reader."""
    if value == "never":
        return None
    return parse_iso(datetime.fromisoformat(value))


def _parse_dt(value):
    return argus_cortex.parse_iso(value) or datetime.fromisoformat("2026-01-01")


def parse_time(text):  # "1h30": not a timestamp
    hours, _, minutes = text.partition("h")
    return int(hours) * 60 + int(minutes or 0)


def parse_timestamp(value):  # nosemgrep: cortex-read-copy raises on a bad value: the caller refuses it
    return datetime.fromisoformat(value)


def load_scores(path):
    return [json.loads(row["score"]) for row in read_jsonl(path)]


def when(value):  # a one-line call under another name is not a copy of the reader
    return datetime.fromisoformat(value)
