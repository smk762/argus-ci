import csv
import tomllib
from pathlib import Path


def from_toml(root: Path, raw: bytes) -> bytes:
    lock = tomllib.loads(raw.decode())
    return root.joinpath(lock["package"]["file"]).read_bytes()


def from_csv(root: Path, fh) -> None:
    for row in csv.DictReader(fh):
        Path(root, row["path"]).unlink()


def from_lines(root: Path, listing: Path) -> None:
    with listing.open() as fh:
        for line in fh.readlines():
            (root / line.strip()).touch()
