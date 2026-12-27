"""Shared setup for the property tests (argus-ci#117): Hypothesis profiles, and loading a checker by its path.

CI runs a fixed set of examples (`ci`, derandomized), so a red run is the same run on a re-try and a green one
doesn't hide a flake behind luck. A local run explores new examples (`dev`). HYPOTHESIS_PROFILE=deep hunts with
thousands of examples per test, worth a run when a parser changes. The profiles follow ai-code-auditor's
tests/conftest.py.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

from hypothesis import settings

ROOT = Path(__file__).resolve().parents[2]

settings.register_profile("ci", derandomize=True, deadline=None, print_blob=True, database=None)
settings.register_profile("dev", deadline=None)
settings.register_profile("deep", deadline=None, max_examples=3000)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE") or ("ci" if os.environ.get("CI") else "dev"))


def load(rel: str, name: str) -> ModuleType:
    """The module at ROOT/*rel*, imported as *name*. By path, since adr/check.py and suite-rules/check.py would
    clash as `check` on sys.path."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # a dataclass looks its module up while the class is built
    sys.path.insert(0, str((ROOT / rel).parent))  # a script imports its neighbours; taken off again, for that clash
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module
