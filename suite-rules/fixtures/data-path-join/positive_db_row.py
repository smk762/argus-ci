import sqlite3
from pathlib import Path


# Names stored in a database row decide where a file is moved.
def relocate(conn: sqlite3.Connection, images: Path) -> None:
    rows = conn.execute("SELECT category, subject, filename FROM photos").fetchall()
    for row in rows:
        old = images / row["subject"] / row["filename"]
        new = images / row["category"] / row["subject"] / row["filename"]
        if old.exists():
            old.replace(new)
