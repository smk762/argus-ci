import re


def _final_stage_user(dockerfile: str):
    stages = re.split(r"^\s*FROM\s", dockerfile, flags=re.IGNORECASE | re.MULTILINE)
    users = re.findall(r"^\s*USER\s+(\S+)", stages[-1], re.IGNORECASE | re.MULTILINE)
    return users[-1] if users else None
