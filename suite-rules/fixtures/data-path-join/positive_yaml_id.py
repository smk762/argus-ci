from pathlib import Path

import yaml


# Ids from a run file name the packs to load.
def load_packs(run_file: Path, pack_dir: Path) -> list:
    run = yaml.safe_load(run_file.read_text(encoding="utf-8"))
    return [yaml.safe_load((pack_dir / f"{pid}.yaml").read_text(encoding="utf-8")) for pid in run["packs"]]
