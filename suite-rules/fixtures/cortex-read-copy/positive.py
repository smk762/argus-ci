import datetime as dt
import json
from datetime import UTC, datetime


def _parse_iso(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parse_time(raw: str | None) -> datetime | None:
    return dt.datetime.fromisoformat(raw) if raw else None


def read_jsonl(path):
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def _jsonl_rows(text: str) -> list[dict]:
    return [json.loads(line) for line in text.split("\n") if line]
