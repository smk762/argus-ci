"""The API reaches into storage. The contract forbids it."""
from widget.storage import load


def read() -> str:
    return load()
