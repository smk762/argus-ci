"""The reasoned waiver the stdlib rules share: `# nosemgrep: <rule-id> <reason>`, or `# noqa: <rule-id>`, on a line."""
from __future__ import annotations

import re


def silenced(lines: list[str], rule_id: str, *numbers: int) -> bool:
    """Whether any of the 1-based line *numbers* carries a waiver for *rule_id*. A longer id that starts with it is
    another rule's. The id may follow others in a comma-separated list: `# noqa: E501, <rule-id>`."""
    rx = re.compile(rf"#\s*(?:nosemgrep|noqa):\s*(?:[\w.-]+\s*,\s*)*{re.escape(rule_id)}(?![\w.-])")
    return any(isinstance(n, int) and 1 <= n <= len(lines) and rx.search(lines[n - 1]) for n in numbers)
