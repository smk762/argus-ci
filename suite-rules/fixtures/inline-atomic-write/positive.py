import json
import os


def save(path, rows):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows), encoding="utf-8")
    os.replace(tmp, path)


def save_bytes(path, data):
    part = path.with_name(path.name + ".part")
    try:
        part.write_bytes(data)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


class Store:
    def flush(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("{}")
        tmp.chmod(0o600)
        tmp.rename(self.path)
